"""Regression checks for fail-closed boundaries introduced by P0."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Barrier, BoundedSemaphore, Lock
import unittest
from pathlib import Path
import tempfile

from orchestrator import evaluate_cases, run_seed, stage_role_trees, transfer_candidate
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


class LifetimeTests(unittest.TestCase):
    def setUp(self):
        def role(name, kind, start, end, namespace, concurrent):
            return {'role': kind, 'run': name, 'started_monotonic_ns': start, 'exited_monotonic_ns': end,
                    'identity': {'pid_namespace': namespace, 'pid': 1, 'visible_pids': [1]},
                    'concurrent_runs': concurrent}
        self.rows = [role('inner', 'optimizer', 1, 16, 'pid:[2]', [str(i) for i in range(7)])]
        for i in range(12):
            self.rows.append(role(str(i), 'executor', 2*i+2, 2*i+3, 'pid:[3]' if i < 7 else 'pid:[2]',
                                  ['inner'] if i < 7 else []))
        self.rows.append(role('outer', 'outer_meta', 26, 27, 'pid:[2]', []))

    def test_serial_reuse_after_exit(self):
        from dry_run import verify_role_lifetimes
        self.assertEqual(verify_role_lifetimes(self.rows, 'pid:[1]'), 7)

    def test_concurrent_collision_not_masked_by_later_executors(self):
        from dry_run import verify_role_lifetimes
        self.rows[2]['identity']['pid_namespace'] = 'pid:[2]'
        with self.assertRaises(PermissionError):
            verify_role_lifetimes(self.rows, 'pid:[1]')

    def test_bad_intervals_and_host_namespace_rejected(self):
        from dry_run import verify_role_lifetimes
        with self.assertRaises(PermissionError):
            verify_role_lifetimes(self.rows, 'pid:[2]')
        self.rows[2]['concurrent_runs'] = []
        with self.assertRaises(PermissionError):
            verify_role_lifetimes(self.rows, 'pid:[1]')


class RoundTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.h, self.g = self.root / 'h', self.root / 'g'
        for tree in (self.h, self.g):
            tree.mkdir()
            (tree / 'state').write_text('0')

    def test_mount_scope_and_staging(self):
        from phase2b_rev8_resume.runtime import RoleRuntime
        project = stage_role_trees(self.root, 1, self.h, self.g)
        runtime = object.__new__(RoleRuntime)
        runtime.root = project
        for tree in (self.g, self.h):
            with self.assertRaises(PermissionError):
                runtime._local(tree)
            mount = runtime._local(project / tree.name)
            self.assertEqual(mount.parent, project)
            (mount / 'state').write_text('1')
            self.assertEqual((tree / 'state').read_text(), '0')
            transfer_candidate(mount, tree)
            self.assertEqual((tree / 'state').read_text(), '1')
        self.assertNotEqual(project, stage_role_trees(self.root, 1, self.h, self.g))

    def test_only_clean_harness_enters_round(self):
        from dry_run import clean_h0
        from isolation import tree_manifest
        from phase2b_rev8_resume.rev12_coordinator import audit_harness
        seed = self.root / 'seed'
        (seed / '.git').mkdir(parents=True)
        (seed / '.git/config').write_text('[core]\n')
        (seed / 'system_prompt.md').write_text('fixture')
        frozen = tree_manifest(seed)
        self.assertTrue(audit_harness(seed))
        with self.assertRaises(PermissionError):
            stage_role_trees(self.root, 1, seed, self.g)
        clean = clean_h0(seed, frozen, self.root / 'clean')
        self.assertTrue((seed / '.git').is_dir())
        self.assertEqual(tree_manifest(clean), frozen)
        project = stage_role_trees(self.root, 1, clean, self.g)
        self.assertFalse((project / 'h/.git').exists())
        self.assertEqual(audit_harness(project / 'h'), [])
        (project / 'h/.git').mkdir()
        with self.assertRaises(PermissionError):
            transfer_candidate(project / 'h', self.h)

    def test_symlink_not_promoted(self):
        project = stage_role_trees(self.root, 1, self.h, self.g)
        (project / 'g' / 'bad').symlink_to(self.h)
        with self.assertRaises(PermissionError):
            transfer_candidate(project / 'g', self.g)
        self.assertEqual((self.g / 'state').read_text(), '0')

    def test_restart_and_tied_rollback(self):
        calls = []
        class Runtime:
            def inner(self, h, g, train, val, number, *, timeout):
                calls.append(number)
                (h / 'state').write_text(str(number))
                if calls == [1, 2, 3]:
                    raise InterruptedError()
                return {}

            def validate(self, h, val, *, timeout):
                return 0.5

            def outer(self, g, number, score, *, timeout):
                (g / 'state').write_text(str(number))
                return {}

        root = self.root / 'checkpoints'
        args = dict(seed=42, split={'seeds': {'42': list(range(5))}, 'validation': list(range(5,10)),
                                    'final_validation': list(range(10,22))}, h0=self.h, g0=self.g,
                    baseline_score=0, runtime=Runtime(), audits=(lambda g: [], lambda g: {}))
        with self.assertRaises(InterruptedError):
            run_seed(root, **args)
        self.assertFalse((root / 'round-3').exists())
        rows = run_seed(root, **args)
        self.assertEqual(rows, run_seed(root, **args))
        self.assertEqual(calls, [1, 2, 3, 3, 4, 5, 6])
        self.assertEqual((root / 'round-6/h/state').read_text(), '1')
        self.assertEqual((root / 'round-6/g/state').read_text(), '6')
        (root / 'round-2/g/state').write_text('bad')
        with self.assertRaises(PermissionError):
            run_seed(root, **args)


if __name__ == '__main__':
    unittest.main()
