"""Regression checks for fail-closed boundaries introduced by P0."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Barrier, BoundedSemaphore, Lock
import unittest

from orchestrator import evaluate_cases
from rock_session import ROCKContainerSession


class FixtureAPI:
    def __init__(self, *, broken_head=False, broken_hash=False):
        self.active = {}
        self.lock = Lock()
        self.broken_head = broken_head
        self.broken_hash = broken_hash

    def start(self, experiment, image, lifetime):
        with self.lock:
            self.active[experiment] = experiment
        return {'sandboxId': experiment, 'experimentId': experiment, 'namespace': 'my_project',
                'image': image, 'state': 'running', 'isAlive': True, 'auto_clear_seconds': lifetime}

    def execute(self, sid, command, *, timeout):
        assert sid in self.active
        out = ''
        if 'rev-parse HEAD' in command:
            out = ('b' if self.broken_head else 'a') * 40 + '\n'
        elif '/proc/self/status' in command:
            out = ''.join(f'{name}:\t0000000000000000\n'
                          for name in ('CapEff', 'CapPrm', 'CapInh', 'CapBnd', 'CapAmb'))
            out += 'NoNewPrivs:\t1\nlo\n'
        elif command.startswith('sha256sum --'):
            out = sha256(('bad' if self.broken_hash else 'fixture\n').encode()).hexdigest() + '  path\n'
        elif command.startswith('cat --'):
            out = 'fixture\n'
        return {'stdout': out, 'stderr': '', 'exit_code': 0}

    def close_experiment(self, experiment, sid):
        with self.lock:
            assert sid == experiment
            del self.active[experiment]


class ROCKSessionTests(unittest.TestCase):
    def session(self, api, semaphore):
        return ROCKContainerSession(api, 'registry.example/repo@sha256:' + '0' * 64, 'a' * 40, semaphore)

    def test_cleanup_after_failed_identity(self):
        api = FixtureAPI(broken_head=True)
        slots = BoundedSemaphore(1)
        with self.assertRaises(PermissionError):
            self.session(api, slots).start()
        self.assertEqual(len(api.active), 0)
        self.assertTrue(slots.acquire(blocking=False))

    def test_hash_failure_releases_sandbox_on_exception(self):
        api = FixtureAPI(broken_hash=True)
        with self.assertRaises(RuntimeError):
            with self.session(api, BoundedSemaphore(1)) as session:
                session.start()
                session.get_patch()
        self.assertEqual(len(api.active), 0)

    def test_three_overlapping_experiments_closed_after_error(self):
        api = FixtureAPI()
        slots = BoundedSemaphore(3)
        barrier = Barrier(3)

        def execute(index):
            with self.session(api, slots) as session:
                session.start()
                barrier.wait(3)
                count = len(api.active)
                barrier.wait(3)
                if index == 1:
                    raise RuntimeError('synthetic task failure')
                return count, session.get_patch()

        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = [pool.submit(execute, i) for i in range(3)]
            self.assertEqual(futures[0].result(), (3, 'fixture\n'))
            with self.assertRaises(RuntimeError):
                futures[1].result()
            self.assertEqual(futures[2].result(), (3, 'fixture\n'))
        self.assertFalse(api.active)

    def test_parallel_validation_preserves_order(self):
        barrier = Barrier(3)

        def evaluate(value):
            barrier.wait(3)
            return value

        self.assertEqual(evaluate_cases([2, 1, 3], evaluate, backend='rock_sandbox', rock_capacity=3),
                         [2, 1, 3])

    def test_rejects_tagged_image(self):
        with self.assertRaises(ValueError):
            ROCKContainerSession(FixtureAPI(), 'repo:latest', 'a' * 40, BoundedSemaphore(1))


if __name__ == '__main__':
    unittest.main()
