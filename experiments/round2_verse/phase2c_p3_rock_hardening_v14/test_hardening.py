"""Run from the source package or the exact submitted bundle. No live transports."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import socket
import subprocess
import ctypes
import os
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
BUNDLED = (HERE / 'swe_slice_plan.json').is_file()
SNAPSHOT = HERE if BUNDLED else HERE.parents[2] / 'work/round2_verse/phase2b_rev12/verse-rev12-zero-v1/bundle'
if not BUNDLED:
    sys.path.append(str(HERE.parents[2]))
sys.path.extend([str(SNAPSHOT), str(SNAPSHOT / 'patched')])
if __package__:
    from . import control as launcher
    from . import collect, deliver, envelopes, hardening_worker as worker, policy, provider, rock_api
    from .probe_ledger import ProbeLedger, BudgetStop
    from .rock_session import ROCKContainerSession
else:
    import control as launcher
    import collect
    import deliver
    import envelopes
    import hardening_worker as worker
    import policy
    import provider
    import rock_api
    from probe_ledger import ProbeLedger, BudgetStop
    from rock_session import ROCKContainerSession

from phase2b_rev8_resume.codec import encode, ALIASES
from phase2b_rev8_resume.native_executor import _EXECUTOR_TOOLS

IMAGE = 'image@sha256:' + 'a' * 64
HEAD = '1' * 40
MODEL, STAGE = policy.MODEL, policy.STAGE
ZERO_CAPS = ''.join(f'Cap{k}: 0000000000000000\n' for k in ('Inh', 'Prm', 'Eff', 'Bnd', 'Amb'))
APPROVAL = {**policy.AUTH, 'p0': 'passed'}


def read(path):
    return json.loads(path.read_bytes())


def usage(n):
    return dict(prompt_tokens=n-1, completion_tokens=1, total_tokens=n)


def body(text='test'):
    return encode('executor', ALIASES['executor'], dict(messages=[dict(role='user', content=text)],
                                                         tools=_EXECUTOR_TOOLS, max_tokens=4096))


def stream(n=3, model=MODEL):
    event = dict(model=model, choices=[dict(delta=dict(content='ok'), finish_reason='stop')], usage=usage(n))
    raw = io.BytesIO(b'data: ' + json.dumps(event).encode() + b'\n\ndata: [DONE]\n')
    raw.status = 200
    return raw


class Gateway(rock_api.RockAPI):
    """Mock the HTTP boundary, retaining real polling, session checks and log hashing."""
    def __init__(self, states=(), bad=None):
        super().__init__('dummy', 123)
        self.states, self.bad = iter(states), bad
        self.sandboxes, self.logs, self.markers = {}, {}, {}
        self.payloads = []
        self.peak, self.stopped, self.timeouts = 0, [], []

    def _request(self, endpoint, data=None, *, headers=None, query=None, **kwargs):
        with self.lock:
            if endpoint == 'actions/search':
                rows = [r for r in self.sandboxes.values() if r['experimentId'] == data['experimentId']
                        and r['state'] not in self.TERMINAL]
                return {'list': rows, 'total': len(rows)}
            if endpoint == 'start_async':
                self.payloads.append(data.copy())
                self.timeouts.append(data['startup_timeout'])
                sid = str(len(self.sandboxes))
                state = next(self.states, 'running')
                self.sandboxes[sid] = dict(sandboxId=sid, namespace='my_project', state=state,
                    isAlive=state == 'running', image=data['image'], experimentId=headers['X-Experiment-Id'],
                    auto_clear_seconds=4200 + int(sid) % 12, disk_limit_rootfs='20Gi', metadata={'stages': {'image_pull': {'status': 'waiting'}},
                                                       'detail': 'private rate limit'})
                self.peak = max(self.peak, sum(s['state'] == 'running' for s in self.sandboxes.values()))
                return {'sandboxId': sid}
            if endpoint == 'get_status':
                return dict(self.sandboxes[query['sandbox_id']])
            if endpoint == 'stop':
                sid = data['sandbox_id']
                self.stopped.append(sid)
                self.sandboxes[sid].update(state='stopped', isAlive=False)
                return {}
            if endpoint == 'execute':
                return self.shell(data['sandbox_id'], data['command'][-1])
            raise AssertionError(endpoint)

    def shell(self, sid, cmd):
        code, out = 0, ''
        if 'rev-parse HEAD' in cmd:
            out = 'bad' if self.bad == 'head' else HEAD
        elif 'chown -Rh' in cmd and self.bad == 'ownership':
            code = 1
        elif 'cat /proc/self/status' in cmd:
            out = ZERO_CAPS + ('NoNewPrivs: 0\nlo' if self.bad == 'isolation' else 'NoNewPrivs: 1\nlo')
        elif 'git init -q' in cmd and self.bad == 'git_baseline':
            code = 1
        elif cmd.startswith('sha256sum -- '):
            out = sha256(self.logs[cmd.split()[-1]].encode()).hexdigest()
        elif cmd.startswith('cat -- '):
            out = self.logs[cmd.split()[-1]]
        elif '>/opt/phase2c-logs/' in cmd:
            base = re.search(r'>(/opt/phase2c-logs/[0-9a-f]+)\.out', cmd)[1]
            if 'git check-ignore' in cmd:
                code = 0 if self.bad == 'ignore' else 1
            elif 'which python' in cmd:
                out = '/opt/conda/envs/testbed/bin/python\n/opt/conda/envs/testbed/bin/pytest\npytest 8.0\n'
            elif 'printf' in cmd:
                self.markers[sid] = re.search(r'# phase2c slot=\d+', cmd)[0]
                out = self.markers[sid] + '\n'
            elif 'git diff HEAD' in cmd:
                marker = 'wrong' if self.bad == 'patch' else self.markers[sid]
                out = 'diff --git a/x b/x\n+++ b/phase2c_native_probe.py\n+' + marker + '\n'
            self.logs[base + '.out'], self.logs[base + '.err'] = out, ''
            out = ''
        return dict(exit_code=code, stdout=out, stderr='')


def sqlite326_check(query):
    """Parse against the actual 3.26 amalgamation built in the local test cache."""
    lib = ctypes.CDLL(os.environ['V14_SQLITE326'])
    assert lib.sqlite3_libversion_number() == 3026000
    db = ctypes.c_void_p()
    assert lib.sqlite3_open(b':memory:', ctypes.byref(db)) == 0
    try:
        sql = b'CREATE TABLE events(state,used,bound);' + query.encode()
        lib.sqlite3_errmsg.restype = ctypes.c_char_p
        if lib.sqlite3_exec(db, sql, None, None, None):
            raise sqlite3.OperationalError(lib.sqlite3_errmsg(db).decode())
    finally:
        lib.sqlite3_close(db)


class Hardening(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=HERE if BUNDLED else os.environ['TMPDIR'])
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name)
        self.dbfile = self.path / policy.AUTH['ledger']
        self.now = 0.0
        self.sleeps = []
        def advance(seconds):
            self.sleeps.append(seconds)
            self.now += seconds
        self.ledger = ProbeLedger(self.dbfile, clock=lambda: self.now, sleep=advance)
        self.addCleanup(self.close_db)
        self.api = Gateway()
        self.rock = self.session(self.api)
        self.rock.ready = True
        connect = socket.socket.connect
        def local(sock, address):
            if sock.family != socket.AF_UNIX or address != 'role.sock':
                raise AssertionError('Offline only')
            return connect(sock, address)
        for blocker in (patch.object(socket.socket, 'connect', local),
                        patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('No HTTP')),
                        patch.object(rock_api.time, 'sleep', return_value=None)):
            blocker.start()
            self.addCleanup(blocker.stop)

    def close_db(self):
        if self.ledger is not None:
            self.ledger.close_clean()
            self.ledger = None

    def session(self, api):
        return ROCKContainerSession(api, IMAGE, HEAD, threading.BoundedSemaphore(1), start_timeout=0.05)

    def broker(self):
        return provider.ProbeBroker(self.ledger, stage=STAGE, model=MODEL, base_url='https://offline.aliyuncs.com',
                                    rawdir=self.path / 'provider-responses', key='dummy', approval=APPROVAL)

    def reserve(self, n=360000):
        return self.ledger.reserve(STAGE, 'executor', MODEL, n, {})

    def context(self):
        cases = list(policy.GATE_CASES)
        cfg = dict(swe_cases=['a', 'b', 'c'], rock_images={k: IMAGE for k in cases},
                   base_url='https://offline.aliyuncs.com')
        return SimpleNamespace(rock=self.api, output=self.path, root=SNAPSHOT, ledger=self.ledger,
                               preflight=dict(upstream_temperature=0),
                               cfg=cfg, key='dummy', approval=APPROVAL)

    def test_pending_reclaim_then_success(self):
        api = Gateway(['pending', 'running'])
        with self.session(api) as s:
            self.assertTrue(s.start())
            self.assertEqual(api.stopped, ['0'])
            self.assertEqual(len(set(api.all_experiments)), 2)
            self.assertTrue(s.startup_attempts[0]['reclaimed_verified_zero'])
            self.assertEqual(api.timeouts, [420, 420])
            self.assertEqual(s.startup_attempts, api.startup_attempts)
            self.assertTrue(s.startup_attempts[0]['pull_rate_limited'])
            self.assertNotIn('private', str(api.observations))
            self.assertTrue(s.start())
        self.assertEqual(api.stopped, ['0', '1'])
        with self.assertRaises(PermissionError):
            s.start()
        self.assertEqual(len(api.created), 2)

    def test_five_pending_stop(self):
        api = Gateway(['pending'] * 5)
        with self.assertRaises(TimeoutError):
            self.session(api).start()
        self.assertEqual(len(api.created), 5)
        self.assertEqual(api.stopped, ['0', '1', '2', '3', '4'])
        self.assertEqual(worker.check_shutdown(api)['active_counts'], [0] * 5)
        self.assertTrue(all(r['reclaimed_verified_zero'] for r in api.startup_attempts))

    def test_terminal_replacement(self):
        api = Gateway(['failed', 'running'])
        with self.session(api) as s:
            s.start()
        self.assertEqual([a['outcome'] for a in api.startup_attempts], ['terminal', 'running'])

    def test_reclaim_error_blocks_retry(self):
        api = Gateway(['pending'])
        api.close_experiment = Mock(side_effect=RuntimeError('cleanup'))
        with self.assertRaises(RuntimeError):
            self.session(api).start()
        self.assertEqual(len(api.created), 1)
        self.assertFalse(api.startup_attempts[0]['reclaimed_verified_zero'])

    def test_security_failure_no_retry(self):
        for bad in ('head', 'ownership', 'isolation', 'git_baseline'):
            api = Gateway(bad=bad)
            with self.assertRaises((PermissionError, RuntimeError)):
                self.session(api).start()
            self.assertEqual(api.stopped, ['0'])
            self.assertEqual(len(api.all_experiments), 1)

    def test_start_after_dispatch_forbidden(self):
        s = self.session(self.api)
        s.model_calls = 1
        with self.assertRaises(PermissionError):
            s.start()
        self.assertFalse(self.api.all_experiments)

    def test_timeout_clamp_and_scope(self):
        self.api.start('unique', IMAGE, 4200, start_timeout=900)
        self.assertEqual(self.api.timeouts, [720])
        with self.assertRaises(PermissionError):
            self.api.start('unique', IMAGE, 4200)
        self.api.close_experiment('unique')

    def test_identity_error_does_not_retry(self):
        api = Gateway()
        status = api.status
        api.status = lambda sid, **kw: dict(status(sid), image='unexpected')
        with self.assertRaises(PermissionError):
            self.session(api).start()
        self.assertEqual(len(api.created), 1)
        self.assertEqual(api.stopped, ['0'])

    def test_reject_nonempty_start_scope(self):
        self.api.list_active = Mock(return_value=[{'sandboxId': 'foreign'}])
        with self.assertRaisesRegex(PermissionError, 'New ROCK experiment is not empty'):
            self.session(self.api).start()
        self.assertFalse(self.api.stopped)
        self.assertFalse(self.api.created)

    def test_gate_predicate(self):
        ok = self.mock_gate()
        self.assertTrue(worker.gate_passed(ok))
        for k, v in dict(status='failed', waves=[], remaining_active_instances=1,
                         model_calls=1, tokens=1).items():
            self.assertFalse(worker.gate_passed({**ok, k: v}))
        ok['waves'][0]['slots'][1]['head_verified'] = False
        self.assertFalse(worker.gate_passed(ok))

    def test_paced_submissions(self):
        clock = [0.]
        def advance(delay):
            clock[0] += delay
        with (patch.object(rock_api.time, 'monotonic', side_effect=lambda: clock[0]),
              patch.object(rock_api.time, 'sleep', side_effect=advance),
              ThreadPoolExecutor(6) as pool):
            list(pool.map(lambda i: self.api.start(str(i), IMAGE, 4200), range(6)))
        self.assertEqual(list(self.api.start_times.values()), [0, 8, 16, 24, 32, 40])

    def test_lost_start_response_and_status_retry(self):
        request = self.api._request
        errors = ['start_async', 'get_status']
        def flaky(endpoint, *args, **kwargs):
            result = request(endpoint, *args, **kwargs)
            if errors and endpoint == errors[0] and (endpoint == 'start_async' or len(self.api.submitted) == 2):
                errors.pop(0)
                raise RuntimeError('private detail')
            return result
        self.api._request = flaky
        with self.session(self.api) as session:
            session.start()
            self.assertEqual(self.api.stopped, ['0', '1'])
            a, b, c = session.startup_attempts
            self.assertEqual([a['operation'], b['operation']], ['start_async', 'status'])
            self.assertTrue(a['reclaimed_verified_zero'] and b['reclaimed_verified_zero'])
            self.assertEqual([a['backoff_seconds'], b['backoff_seconds']], [10, 20])
            self.assertEqual(c['outcome'], 'running')
            self.assertNotIn('private detail', str(session.startup_attempts))

    def test_permission_and_post_dispatch_nonretry(self):
        for denied in (True, False):
            api = Gateway()
            session = self.session(api)
            request = api._request
            def fail(endpoint, *args, **kwargs):
                if endpoint == 'start_async':
                    if denied:
                        raise PermissionError('denied')
                    session.model_calls += 1
                    raise RuntimeError('already dispatched')
                return request(endpoint, *args, **kwargs)
            api._request = fail
            with self.assertRaises(PermissionError if denied else RuntimeError):
                session.start()
            self.assertEqual(len(api.all_experiments), 1)
            self.assertTrue(api.startup_attempts[0]['reclaimed_verified_zero'])

    def clock(self):
        now = [0.]
        def advance(delay):
            now[0] += delay
        self.enterContext(patch.object(rock_api.time, 'monotonic', side_effect=lambda: now[0]))
        self.enterContext(patch.object(rock_api.time, 'sleep', side_effect=advance))
        return now

    def missing_lifetime(self, populate_at, timeout=420):
        now = self.clock()
        times = []
        status = self.api.status
        def delayed(sid, **kwargs):
            row = status(sid, **kwargs)
            if row['state'] == 'running' and 'timeout' in kwargs:
                times.append(now[0])
                if now[0] < populate_at:
                    row['auto_clear_seconds'] = None
            return row
        self.api.status = delayed
        session = ROCKContainerSession(self.api, IMAGE, HEAD, threading.BoundedSemaphore(1), start_timeout=timeout)
        return session, times

    def test_cold_pull_completes_on_first_attempt(self):
        now = self.clock()
        original = self.api.status
        def cold(sid, **kwargs):
            row = original(sid, **kwargs)
            if now[0] < 390:
                row.update(state='pending', isAlive=False)
            return row
        self.api.status = cold
        with ROCKContainerSession(self.api, IMAGE, HEAD, threading.BoundedSemaphore(1)) as s:
            s.start()
            self.assertEqual((s.start_timeout, s.max_start_attempts), (420, 5))
            self.assertEqual(self.api.timeouts, [420])
            self.assertEqual(s.startup_attempts[0]['elapsed_seconds'], 392)
            self.assertEqual(s.startup_attempts[0]['outcome'], 'running')

    def test_calibration_receipt_and_v7_pin(self):
        directory = HERE if BUNDLED else HERE.parents[2] / 'results/round2_verse' / policy.NAME
        receipt = policy.pinned(directory / 'request_bound_calibration.json', policy.CALIBRATION)
        self.assertEqual(receipt['v7_delivery_sha256'],
                         '461fa347bbe9d434299ea017d069f1e918be349ee32076c6bd1bc440c313e00b')
        self.assertEqual(policy.V7_DELIVERY, receipt['v7_delivery_sha256'])
        self.assertEqual((receipt['count'], receipt['under_estimates'], receipt['bound_violations']), (86, 0, 0))
        self.assertGreater(receipt['safety_ratio']['min'], 1)
        self.assertEqual(policy.AUTH['wire_ceiling_policy'], 'ceil(ASCII_JSON_bytes/2)+2048+64*messages')
        self.assertEqual(provider.NATIVE_LIMITS[MODEL], (1048576, 204800, 360000))
        self.assertEqual(policy.TOTAL, 2637863)

    def test_request_bound_default_spacing_and_escaping(self):
        self.assertIs(collect.request_bound, provider.request_bound)
        req = dict(model=MODEL, max_tokens=4096, messages=[dict(content='short')])
        self.assertEqual(provider.request_bound(req), 360000)
        req['messages'].append(dict(content='汉' * 53000))
        for _ in range(2):
            raw = json.dumps(req, ensure_ascii=True).encode()
            upper = (len(raw) + 1) // 2 + 2048 + 128
            self.assertEqual(provider.request_bound(req), upper + 204800 + 4096 + 10)
            req['messages'][1]['content'] += 'a'

    def test_request_bound_ceiling(self):
        req = dict(model=MODEL, max_tokens=4096, messages=[dict(content='')])
        size = 2 * (1048576 - 2048 - 64)
        req['messages'][0]['content'] = 'x' * (size - len(json.dumps(req).encode()))
        self.assertEqual(provider.request_bound(req), 1048576 + 204800 + 4096 + 10)
        req['messages'][0]['content'] += 'x'
        with self.assertRaisesRegex(ValueError, 'Request exceeds the documented input ceiling'):
            provider.request_bound(req)

    def test_audit_rejects_altered_reservation_above_floor(self):
        broker = self.broker()
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = stream()
            broker.dispatch(broker.issue('executor'), body('x' * 320000))
        row, = self.ledger.export()['events']
        self.assertGreater(row['reserved'], 360000)
        get = lambda name: (self.path / name).read_bytes()
        collect.audit_wire(row, get)
        with self.assertRaises(AssertionError):
            collect.audit_wire(dict(row, reserved=row['reserved'] + 1), get)

    def test_violation_blocks_next_dispatch(self):
        broker = self.broker()
        cap = broker.issue('executor')
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = stream(360001)
            with self.assertRaises(BudgetStop):
                broker.dispatch(cap, body())
            with self.assertRaises(BudgetStop):
                broker.dispatch(cap, body())
            build.return_value.open.assert_called_once()
        evidence = self.ledger.export()
        self.assertTrue(evidence['stopped'])
        self.assertEqual([event['state'] for event in evidence['events']], ['bound_violation'])
        self.assertEqual(evidence['confirmed_tokens'], 360001)

    def launch_fixture(self):
        run = self.path / 'p3-hardening-v14'
        run.mkdir()
        return run, dict(project='nebula_trial', queue='nebula_dev', cpu=12, gpu=0, memory_mb=24576,
                         run_id=run.name, stage=STAGE, expected_gate_hashes={},
                         manifest_sha256='a' * 64, unit_sha256='b' * 64)

    def test_engine_config_permissions(self):
        config = self.path / 'containers-stage1a.conf'
        private = self.path / 'private-offline.json'
        config.touch(mode=0o600)
        private.touch(mode=0o600)
        with self.assertRaises(AssertionError):
            launcher.check_engine_config(self.path)
        config.chmod(0o644)
        launcher.check_engine_config(self.path)
        private.chmod(0o644)
        with self.assertRaises(AssertionError):
            launcher.check_engine_config(self.path)

    def test_engine_mode_under_restrictive_umask(self):
        bundle = self.path / 'bundle-check'
        def copy_fixture(directory, authorization):
            (directory / 'containers-stage1a.conf').write_text('fixture')
            return {}, {}
        original = os.umask(0o077)
        try:
            with patch.object(launcher, '_copy_sources', side_effect=copy_fixture):
                launcher.build_bundle(bundle, None)
            self.assertEqual(bundle.stat().st_mode & 0o777, 0o700)
            self.assertEqual((bundle / 'containers-stage1a.conf').stat().st_mode & 0o777, 0o644)
            self.assertEqual(os.umask(0o077), 0o077)
        finally:
            os.umask(original)

    def test_scheduler_bootstrap_flags(self):
        run, plan = self.launch_fixture()
        args = launcher.command(run, plan)
        self.assertEqual(args[:3], ['nebula-cli', 'run', 'mdl'])
        self.assertEqual(dict(zip(args[3::2], args[4::2], strict=True)), {
            '--nebula_project': 'nebula_trial', '--queue': 'nebula_dev', '--worker_count': '1',
            '--worker_cpu': '12', '--worker_gpu': '0', '--worker_memory': '24576',
            '--algo_name': 'pytorch260', '--max_failover_times': '0', '--entry': 'worker.py',
            '--nebula_work_dir': str((run / 'bundle').resolve()), '--job_name': 'trainingfree1-' + run.name,
            '--sys_env': 'PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/,'
                         'PIP_DEFAULT_TIMEOUT=90,PIP_RETRIES=10,PIP_DISABLE_PIP_VERSION_CHECK=1'})

    def test_submission_receipts_and_duplicate_lock(self):
        run, plan = self.launch_fixture()
        identifier = '1' * 32
        cli = Mock(side_effect=[subprocess.CompletedProcess([], 0, 'nebula_dev', '') for _ in range(3)] +
                   [subprocess.CompletedProcess([], 0, identifier, '')])
        with patch('builtins.print'):
            launcher.submit_once(run, plan, cli, worker.write)
        self.assertEqual(read(run / 'task.json')['task_id'], identifier)
        self.assertEqual(read(run / 'submit.intent.json')['sys_env'], launcher.PIP_ENV)
        self.assertEqual(read(run / 'submit.intent.json')['manifest_sha256'], plan['manifest_sha256'])
        self.assertEqual(read(run / 'submit.intent.json')['unit_sha256'], plan['unit_sha256'])
        self.assertIn(identifier, (run / 'submission.log').read_text())
        self.assertEqual(len(read(run / 'resource-query.private.json')), 3)
        with self.assertRaises(AssertionError):
            launcher.submit_once(run, plan, cli, worker.write)
        self.assertEqual(cli.call_count, 4)

    def test_uncertain_submission_blocks_repeat(self):
        run, plan = self.launch_fixture()
        cli = Mock(return_value=subprocess.CompletedProcess([], 0, 'nebula_dev', ''))
        with self.assertRaises(RuntimeError):
            launcher.submit_once(run, plan, cli, worker.write)
        with self.assertRaises(AssertionError):
            launcher.submit_once(run, plan, cli, worker.write)
        self.assertEqual(cli.call_count, 4)

    def test_resource_query_failure_blocks_submission(self):
        run, plan = self.launch_fixture()
        cli = Mock(return_value=subprocess.CompletedProcess([], 1, '', ''))
        with self.assertRaises(subprocess.CalledProcessError):
            launcher.submit_once(run, plan, cli, worker.write)
        self.assertFalse((run / 'submit.intent.json').exists())
        self.assertEqual(cli.call_count, 1)

    def test_preentry_limit_and_resources(self):
        run, plan = self.launch_fixture()
        self.assertEqual(policy.AUTH['max_preentry_submissions'], 2)
        for i in range(1, 4):
            retry = run.with_name(run.name + f'-retry{i}')
            if i == 1:
                self.assertIn('trainingfree1-' + retry.name, launcher.command(retry, dict(plan, run_id=retry.name)))
            else:
                with self.assertRaises(AssertionError):
                    launcher.command(retry, dict(plan, run_id=retry.name))
        for field in ('cpu', 'gpu', 'project', 'queue', 'memory_mb'):
            with self.assertRaises(AssertionError):
                launcher.command(run, {**plan, field: None})

    def test_sealed_v8_receipt(self):
        path = (HERE / 'prior/v8_delivery.json' if BUNDLED else
                HERE.parents[2] / 'results/round2_verse' / policy.V8_NAME / 'delivery_archive.json')
        receipt = policy.pinned(path, policy.V8_RECEIPT)
        self.assertEqual(receipt['sha256'], '16bd5629a38503a1a211af0b226e41ba6743af4f45df1573422ba8eff1fddb51')
        self.assertEqual(receipt['sha256'], policy.AUTH['v8_delivery_sha256'])
        self.assertTrue(receipt['nested_platform_members_verified'])
        self.assertEqual(policy.AUTH['steps'], ['sealed_v13_preflight', 'regrade_2', 'solve_0'])

    def test_sealed_v9_receipt(self):
        path = (HERE / 'prior/v9_delivery.json' if BUNDLED else
                HERE.parents[2] / 'results/round2_verse' / policy.V9_NAME / 'delivery_archive.json')
        receipt = policy.pinned(path, policy.V9_RECEIPT)
        self.assertEqual(receipt['sha256'], policy.AUTH['v9_delivery_sha256'])
        self.assertEqual(receipt['sha256'], 'dc0589c09a96f60e9c9af11d100b7a8f1a4d3d721447f026408c406c5b9a7ce1')
        self.assertTrue(receipt['nested_worker_members_verified'])
        self.assertEqual(receipt['postrun_offline_tests_passed'], 67)

    def test_v14_policy(self):
        self.assertEqual(MODEL, 'kimi-k3')
        self.assertEqual(policy.AUTH['min_request_interval'], 5.0)
        self.assertEqual(policy.AUTH['api_concurrency_cap'], 2)
        self.assertEqual(policy.AUTH['preflight_concurrency_cap'], 1)
        self.assertEqual(policy.AUTH['swe_source3_capacity'], 3)
        self.assertEqual(policy.AUTH['rock_start_timeout_seconds'], 420)
        self.assertEqual(policy.AUTH['rock_max_start_attempts'], 5)
        self.assertEqual(policy.AUTH['min_start_interval'], 8.0)
        self.assertEqual(policy.AUTH['cleanup_seconds'], 180)
        self.assertEqual(policy.AUTH['v5_delivery_sha256'], policy.V5_DELIVERY)
        self.assertEqual(policy.AUTH['v4_delivery_sha256'], policy.V4_DELIVERY)
        self.assertEqual(policy.AUTH['micro_validation3_case_ids'], list(policy.MICRO))

    def test_lifetime_repoll(self):
        session, times = self.missing_lifetime(6)
        with session:
            session.start()
            self.assertEqual(times, [0, 3, 6])
            self.assertEqual(session.auto_clear_seconds, 4200)
            self.assertEqual(session.startup_attempts[0]['lifetime_repolls'], 2)
        self.assertEqual(self.api.stopped, ['0'])

    def test_missing_lifetime_denied_after_grace(self):
        session, times = self.missing_lifetime(31)
        with self.assertRaises(PermissionError):
            session.start()
        self.assertEqual(times, list(range(0, 30, 3)))
        self.assertEqual(session.step, 'lifecycle')
        self.assertEqual(self.api.stopped, ['0'])
        self.assertEqual(len(self.api.submitted), 1)

    def test_lifetime_grace_clipped_to_deadline(self):
        session, times = self.missing_lifetime(6, 5)
        with self.assertRaises(PermissionError):
            session.start()
        self.assertEqual(times, [0, 3])
        self.assertEqual(self.api.stopped, ['0'])

    def test_cleanup_waits_for_two_empty_terminal_checks(self):
        now = self.clock()
        self.api.start('slow', IMAGE, 4200)
        request = self.api._request
        def slow(endpoint, *args, **kwargs):
            if endpoint == 'stop' and now[0] < 168:
                return {}
            return request(endpoint, *args, **kwargs)
        self.api._request = slow
        self.api.close_experiment('slow')
        self.assertEqual(now[0], 176)
        self.assertEqual(self.api.list_active('slow'), [])

    def test_cleanup_fails_at_180_if_status_still_live(self):
        now = self.clock()
        self.api.start('slow', IMAGE, 4200)
        self.api.list_active = Mock(return_value=[])
        status = self.api.status('0')
        self.api.status = Mock(return_value=status)
        with self.assertRaisesRegex(RuntimeError, 'verified zero'):
            self.api.close_experiment('slow')
        self.assertEqual(now[0], 180)

    def test_lifetime_range(self):
        s = self.session(self.api)
        s.sid = 'test'
        status = dict(sandboxId=s.sid, namespace='my_project', experimentId=s.experiment,
                      image=IMAGE, state='running', isAlive=True, disk='20g')
        for seconds in (3600, 4200, 4211, 4211.5, 4500, 4501, 4633, 5201, 86400):
            self.assertTrue(rock_api.valid_lifetime(seconds, requested=4200))
            s.verify_live(dict(status, auto_clear_seconds=seconds))
            self.assertEqual(s.auto_clear_seconds, seconds)
        for seconds in (None, -1, 3599, 86401, True, False, '4200', float('nan'), float('inf')):
            self.assertFalse(rock_api.valid_lifetime(seconds))
            with self.subTest(value=seconds), self.assertRaises(PermissionError):
                s.verify_live(dict(status, auto_clear_seconds=seconds))
        with self.assertRaises(PermissionError):
            s.verify_live(status)

    def test_lifetime_from_rock_timestamps(self):
        self.api._request = Mock(return_value=dict(start_time='2026-12-16T00:00:00Z',
                                                  auto_stop_time='2026-12-16T01:10:11Z',
                                                  disk_limit_rootfs='20.0 GiB'))
        status = self.api.status('fixture')
        self.assertEqual((status['auto_clear_seconds'], status['disk']), (4211, '20g'))

    def test_gate_rechecks_lifetime_and_identity(self):
        gate = self.mock_gate()
        slots = [p for wave in gate['waves'] for p in wave['slots']]
        self.assertEqual([p['slot'] for p in slots], list(range(12)))
        self.assertTrue(all(rock_api.valid_lifetime(p['auto_clear_seconds']) for p in slots))
        for change in (dict(auto_clear_seconds=3599), dict(final_auto_clear_seconds=True),
                       dict(sid_sha256=slots[1]['sid_sha256']), dict(disk_observed='50g'), dict(disk_observed=None)):
            with patch.dict(slots[0], change):
                self.assertFalse(worker.gate_passed(gate))

    def test_disk_and_resources(self):
        with self.session(self.api) as session:
            session.start()
            data, = self.api.payloads
            self.assertEqual((data['disk'], data['cpus'], data['memory']), ('20g', 2, '4g'))
            self.assertEqual((data['startup_timeout'], data['auto_clear_time_minutes']), (420, 70))
            self.assertEqual(self.api.headers['X-Cluster'], 'vpc-sg-a')
            self.assertEqual(session.disk_observed, '20g')
            status = self.api.status(session.sid)
            with self.assertRaises(PermissionError):
                session.verify_live(dict(status, disk='50g'))

    def test_history_and_selection(self):
        self.assertEqual(policy.BASELINE, 'a76bbd36de2f437c6e0b17e3cfc9afcc1c70239a')
        self.assertEqual(policy.V5_DELIVERY, 'bd7d8f90b384fcf7a88c483ba58083da080412c6c2d04ead160b56e30e4005f1')
        self.assertEqual(policy.V4_DELIVERY, '48f839a3a572047f715233b39e0e7c3caf1c9f752a8b5bb6e194dea9845605cb')
        self.assertEqual(policy.V3_DELIVERY, 'd703c05aeda52a630fd7f20af67c6110c245f7e684acb1b50f8f1aba9c43e833')
        self.assertEqual(policy.V2_DELIVERY, 'ee3a82aa3ba379b4ab6899fa064fadb9c26365f6529006ad015f3aeceb7832f5')
        self.assertEqual((policy.AUTH['rock_gate_capacity'], policy.AUTH['rock_waves']), (6, 2))
        self.assertEqual(policy.V1_DELIVERY, 'da0c0ed9ac5759542045443169ab7b32217a0e48de3743bcb309541fc7d8e9a6')
        self.assertNotIn(policy.EXCLUDED, policy.GATE_CASES)
        self.assertNotIn(policy.MICRO[0], policy.GATE_CASES)
        self.assertEqual(policy.GATE_CASES[11], policy.MICRO[2])
        self.assertEqual(len(set(policy.GATE_CASES + policy.MICRO)), 13)
        self.assertEqual(set(policy.GATE_CASES).intersection(policy.MICRO), set(policy.MICRO[1:]))
        self.assertEqual(len(policy.CLOSED), 4)
        self.assertTrue(all(v is False for v in policy.CLOSED.values()))

    def mock_gate(self):
        path = (HERE / 'prior' if BUNDLED else
                HERE.parents[2] / 'results/round2_verse' / policy.V6_NAME) / worker.GATE
        return policy.sealed_gate(path)

    def test_v6_gate_pin(self):
        gate = self.mock_gate()
        self.assertTrue(worker.gate_passed(gate))
        self.assertFalse(hasattr(worker, 'gate12'))
        self.assertFalse(hasattr(worker, 'run_wave'))
        self.assertEqual(policy.AUTH['steps'], ['sealed_v13_preflight', 'regrade_2', 'solve_0'])
        self.assertEqual(policy.V6_DELIVERY, '8ef5fa21e6969753c72856436488e63faeec9245cdc7c4d5c438a88e89bf7dda')
        gate['waves'][1]['simultaneous_verified'] = 5
        self.assertFalse(worker.gate_passed(gate))
        worker.write(self.path / worker.GATE, gate)
        with self.assertRaises(PermissionError):
            policy.sealed_gate(self.path / worker.GATE)

    def test_corrupt_receipt_blocks_source3(self):
        ctx = self.context()
        ctx.root = self.path
        (ctx.root / 'prior').mkdir()
        worker.write(ctx.root / 'prior' / worker.GATE, dict(status='passed'))
        with patch.object(worker, 'source3') as run, self.assertRaises(PermissionError):
            worker.execute_stages(ctx, Mock())
        run.assert_not_called()
        self.assertEqual(self.api.all_experiments, [])

    def synthetic(self, waived):
        import urllib.error
        responses = []
        if waived:
            message = 'Thinking mode requires temperature=1.0'
            responses.append(urllib.error.HTTPError('', 400, '', {},
                io.BytesIO(json.dumps(dict(error=dict(message=message))).encode())))
        responses.append(stream())
        for index in range(2):
            command, _ = collect.fixture(index)
            for name, args in [('bash', dict(command=command)), ('submit', {})]:
                call = dict(index=0, id=name, type='function',
                            function=dict(name=name, arguments=json.dumps(args)))
                delta = dict(reasoning_content='模拟\n', tool_calls=[call])
                event = dict(model=MODEL, choices=[dict(delta=delta, finish_reason='tool_calls')], usage=usage(4))
                raw = io.BytesIO(b'data: ' + json.dumps(event).encode() + b'\n\ndata: [DONE]\n')
                raw.status = 200
                responses.append(raw)
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = responses
            proof = worker.run_preflight(self.context())
            wires = [json.loads(args[0][0].data) for args in build.return_value.open.call_args_list]
        self.assertEqual(proof['status'], 'passed', proof)
        self.assertEqual(self.sleeps, [5.0] * (4 + int(waived)))
        self.assertEqual(proof['api_concurrency_cap'], 1)
        self.assertEqual(proof['temperature_waiver_used'], waived)
        self.assertEqual([r['temperature'] for r in wires], [0] + [int(waived)] * (4 + int(waived)))
        self.assertEqual(self.broker().upstream_temperature, int(waived))
        self.assertEqual(proof['tokens'], 19)
        self.assertEqual(proof['unknown_requests'], 0)
        self.assertEqual([p['trailing_lfs'] for p in proof['dialogs']], [1, 2])
        if waived:
            self.assertEqual(proof['events'][0]['outcome'], 'preflight_temp0_rejected_400')
            self.assertEqual(proof['events'][0]['diagnostic'], message)
        evidence = self.ledger.export()
        self.close_db()
        get = lambda name: (self.path / name).read_bytes()
        tokens = collect.audit_ledger(self.dbfile.read_bytes(), evidence, get)
        collect.verify_stages(proof, dict(upstream_temperature=int(waived)), evidence, get, tokens)
        self.assertEqual(tokens['settled_sse_verified'], 5)

    def test_preflight_zero(self):
        self.synthetic(False)

    def test_request_spacing_across_brokers_and_idle(self):
        starts = []
        def send(*args, **kwargs):
            starts.append(self.now)
            return stream()
        with patch('urllib.request.build_opener', return_value=Mock(open=send)):
            first = self.broker()
            cap = first.issue('executor')
            first.tag_capability(cap, 'a-check')
            first.dispatch(cap, body())
            first.finish()
            self.now += 2.5
            second = self.broker()
            cap = second.issue('executor')
            second.tag_capability(cap, 's-0')
            second.dispatch(cap, body())
            self.now += 8.0
            second.dispatch(cap, body())
            second.dispatch(cap, body())
        self.assertEqual(starts, [0, 5, 13, 18])
        self.assertEqual(self.sleeps, [2.5, 5])

    def test_pacing_early_wakeup_and_rolling_minute(self):
        normal = self.ledger.sleep
        self.ledger.sleep = lambda seconds: normal(min(3, seconds))
        broker = self.broker()
        starts = []
        def send(*args, **kwargs):
            starts.append(self.now)
            return stream()
        with patch('urllib.request.build_opener', return_value=Mock(open=send)):
            for _ in range(13):
                broker.dispatch(broker.issue('executor'), body())
        self.assertEqual(starts, list(range(0, 61, 5)))
        self.assertEqual(self.sleeps, [3, 2] * 12)

    def test_audit_rejects_short_gap(self):
        broker = self.broker()
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = [stream(), stream()]
            for _ in range(2):
                broker.dispatch(broker.issue('executor'), body())
        evidence = self.ledger.export()
        self.close_db()
        def tamper(name):
            raw = (self.path / name).read_bytes()
            if name.endswith('.json'):
                event = json.loads(raw)
                event['start_monotonic'] *= 0.99
                return json.dumps(event).encode()
            return raw
        with self.assertRaises(AssertionError):
            collect.audit_ledger(self.dbfile.read_bytes(), evidence, tamper)

    def test_dialog_429_never_retries_or_starts_rock(self):
        import urllib.error
        ctx = self.context()
        ctx.root = self.path
        (ctx.root / 'prior').mkdir()
        source = HERE / 'prior' if BUNDLED else HERE.parents[2] / 'results/round2_verse' / policy.V6_NAME
        (ctx.root / 'prior' / worker.GATE).write_bytes((source / worker.GATE).read_bytes())
        error = urllib.error.HTTPError('', 429, '', {}, io.BytesIO(b'{"message":"Too many requests"}'))
        with patch.object(worker, 'source3') as run, patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = [stream(), error]
            with self.assertRaises(RuntimeError):
                worker.execute_stages(ctx, Mock())
            run.assert_not_called()
            self.assertEqual(build.return_value.open.call_count, 2)
        self.assertEqual(self.sleeps, [5.0])
        self.assertFalse(self.api.all_experiments)
        proof = read(ctx.output / policy.PREFLIGHT)
        self.assertEqual((proof['status'], proof['unknown_requests']), ('failed', 1))
        self.assertFalse(proof['temperature_waiver_used'])

    def test_stage_b_denies_third_api_slot(self):
        with self.assertRaises(ValueError):
            provider.ProbeBroker(self.ledger, stage=STAGE, model=MODEL, base_url='https://offline.aliyuncs.com',
                                 rawdir=self.path, key='dummy', approval=APPROVAL, api_concurrency_cap=3)

    def test_v12_chain(self):
        path = (HERE / 'prior/v12_delivery.json' if BUNDLED else
                HERE.parents[2] / 'results/round2_verse' / policy.V12_NAME / 'delivery_archive.json')
        receipt = policy.pinned(path, policy.V12_RECEIPT)
        self.assertEqual(receipt['sha256'], policy.AUTH['v12_delivery_sha256'])
        self.assertEqual((receipt['members'], receipt['worker_members']), (353, 20))

    def test_v11_chain(self):
        path = (HERE / 'prior/v11_delivery.json' if BUNDLED else
                HERE.parents[2] / 'results/round2_verse' / policy.V11_NAME / 'delivery_archive.json')
        receipt = policy.pinned(path, policy.V11_RECEIPT)
        self.assertEqual(receipt['sha256'], policy.AUTH['v11_delivery_sha256'])
        self.assertEqual((receipt['members'], receipt['worker_members']), (352, 22))

    def test_preflight_audited_waiver(self):
        self.synthetic(True)

    def test_product_inactive_stops_without_waiver(self):
        import urllib.error
        msg = 'The product is not activated, please confirm that you have activated products and try again after activation.'
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = urllib.error.HTTPError('', 400, '', {},
                io.BytesIO(json.dumps({'error':{'message':msg}}).encode()))
            result = worker.run_preflight(self.context())
            build.return_value.open.assert_called_once()
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['unknown_requests'], 1)
        self.assertFalse(result['temperature_waiver_used'])
        self.assertFalse(provider.temperature_constraint(msg + ' Thinking mode requires temperature=1.0'))

    def test_preflight_unrelated_400(self):
        import urllib.error
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = urllib.error.HTTPError('', 400, '', {},
                io.BytesIO(b'{"error":{"message":"Unsupported enable_thinking"}}'))
            result = worker.run_preflight(self.context())
            build.return_value.open.assert_called_once()
        self.assertFalse(result['temperature_waiver_used'])
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['failure'], 'Unsupported enable_thinking')

    def test_preflight_truncated_no_rock(self):
        ctx = self.context()
        ctx.root = self.path
        (ctx.root / 'prior').mkdir()
        path = (HERE / 'prior' if BUNDLED else
                HERE.parents[2] / 'results/round2_verse' / policy.V6_NAME) / worker.GATE
        (ctx.root / 'prior' / worker.GATE).write_bytes(path.read_bytes())
        raw = io.BytesIO(stream().getvalue().replace(b'"stop"', b'"length"'))
        raw.status = 200
        with patch.object(worker, 'source3') as run, patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = raw
            with self.assertRaisesRegex(RuntimeError, 'Stage A failed'):
                worker.execute_stages(ctx, Mock())
            run.assert_not_called()
            build.return_value.open.assert_called_once()
        self.assertEqual(self.api.all_experiments, [])
        self.assertIn('length', read(ctx.output / policy.PREFLIGHT)['failure'])
        self.assertEqual(read(ctx.output / worker.SOURCE)['status'], 'not_started')

    def test_preflight_subcap(self):
        with self.assertRaises(BudgetStop):
            self.ledger.reserve(STAGE, 'executor', MODEL, 360000, dict(episode_id='a-check',preflight_bound=100001))

    def test_preflight_missing_usage(self):
        stream_data = io.BytesIO(b'data: {"choices":[{"finish_reason":"stop"}]}\n\ndata: [DONE]\n')
        stream_data.status = 200
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = stream_data
            result = worker.run_preflight(self.context())
            build.return_value.open.assert_called_once()
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['unknown_requests'], 1)
        self.assertIn('usage', result['failure'])

    def test_preflight_wrong_model(self):
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = stream(model='kimi/kimi-k3')
            result = worker.run_preflight(self.context())
            build.return_value.open.assert_called_once()
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['failure'], 'response model mismatch')
        self.assertEqual(result['tokens'], 3)

    def test_fifth_attempt_recovers_before_dispatch(self):
        self.clock()
        with self.session(Gateway(['pending'] * 4 + ['running'])) as session:
            session.start()
            self.assertEqual([a['attempt'] for a in session.startup_attempts], list(range(1, 6)))
            self.assertTrue(all(a['reclaimed_verified_zero'] for a in session.startup_attempts[:-1]))
            self.assertEqual(session.model_calls, 0)

    def test_v6_broker_uds_sqlite326(self):
        from contextlib import chdir
        from phase2b_rev8_resume.rpc import start_role_server
        from frontend_bridge import UnixHTTPConnection
        from phase2b_rev8_resume.rev12_coordinator import Coordinator
        from jsonschema import Draft202012Validator
        self.assertEqual(Draft202012Validator.__module__, 'jsonschema.validators')
        broker = self.broker()
        cap = broker.issue('executor')
        broker.tag_capability(cap, 's-2')
        broker.bind_session('s-2', self.rock)
        conn = self.ledger.db
        legacy = """SELECT COUNT(*) FILTER (WHERE state='pending'),
                    COUNT(*) FILTER (WHERE state='unknown'),
                    COALESCE(SUM(CASE WHEN state IN ('settled', 'bound_violation')
                    THEN used ELSE bound END), 0) FROM events"""
        # Route both statements through the historical parser while the
        # transaction and real SQLite triggers stay on the test ledger.
        old = True
        def check(query, *args):
            if query.startswith('SELECT COUNT('):
                sqlite326_check(legacy if old else query)
            return conn.execute(query, *args)
        checked = Mock(wraps=conn)
        checked.execute.side_effect = check
        co = Coordinator.__new__(Coordinator)
        co.backend = Mock()
        co.backend.executor_tool.return_value = True
        def tool(role, name, args):
            return co._tool(role, name, args, {'domain': 'swe'})
        with chdir(self.path), patch.object(self.ledger, 'db', checked):
            server, thread = start_role_server('role.sock', broker, cap, tool)
            try:
                def post(endpoint, value):
                    client = UnixHTTPConnection('role.sock')
                    try:
                        client.request('POST', '/v1/' + endpoint, json.dumps(value).encode(),
                                       {'Authorization': 'Bearer ' + cap})
                        resp = client.getresponse()
                        return resp.status, json.loads(resp.read())
                    finally:
                        client.close()
                self.assertEqual(post('tools', dict(tool='task_start', arguments={})), (200, {'result': True}))
                status, error = post('chat/completions', body())
                self.assertEqual((status, error['error_type']), (503, 'OperationalError'))
                self.assertEqual(broker.failures[0]['sqlite_error'], 'near ",": syntax error')
                self.assertEqual(self.ledger.export()['events'], [])
                self.assertEqual(self.rock.model_calls, 0)
                old = False
                with patch('urllib.request.build_opener') as opener:
                    opener.return_value.open.return_value = stream()
                    self.assertEqual(post('chat/completions', body())[0], 200)
                self.assertEqual(self.ledger.export()['events'][0]['state'], 'settled')
                self.assertEqual(self.rock.model_calls, 1)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()

    def test_v6_finally_masks_transport(self):
        from phase2b_rev8_resume import native_executor as executor
        from phase2b_rev8_resume.codec_core import TransportHardStop
        session = Mock()
        session.close.side_effect = RuntimeError('Scoped tool request refused: 503')
        with patch.object(executor, 'make_session', return_value=session), patch.object(
                executor, 'request_messages', side_effect=TransportHardStop('NO_AUTOMATIC_RETRY:HTTPError')):
            with self.assertRaises(RuntimeError) as failure:
                executor.run_task({'bound_image': IMAGE}, 'fixture', 'metered-messages', ALIASES['executor'])
        self.assertIsInstance(failure.exception.__context__, TransportHardStop)
        self.assertIsNone(failure.exception.__cause__)
        session.close.assert_called_once()

    def test_slot_zero_cleanup_preserves_primary(self):
        backend = worker.SWEProbeBackend.__new__(worker.SWEProbeBackend)
        backend.errors, backend.sessions, backend.closed = [], {}, False
        backend.proofs = []
        backend.episode_id = 's-0'
        self.rock.ready = False
        self.rock.purpose = dict(stage='solver', slot=0)
        backend.task_session = Mock(return_value=self.rock)
        self.rock.close = Mock(side_effect=RuntimeError('private cleanup data'))
        def actor(role, episode):
            self.assertTrue(backend.executor_tool(episode, 'task_close', {}))
            self.rock.close.assert_not_called()
            self.assertFalse(self.rock.ready)
            with self.assertRaises(PermissionError):
                backend.executor_tool(episode, 'task_execute', {'command': 'true'})
            raise RuntimeError('Role stopped; preserve private actor result')
        with self.assertRaises(RuntimeError):
            backend.model_episode(Mock(_actor=actor), IMAGE, HEAD, 'fixture')
        self.assertEqual([error['step'] for error in backend.errors], ['ready', 'cleanup'])
        self.assertNotIn('private cleanup data', str(backend.errors))
        self.assertFalse(backend.sessions)

    def test_atomic_pending_limit(self):
        barrier = threading.Barrier(4)
        def reserve(_):
            barrier.wait(5)
            try:
                return self.reserve()
            except BudgetStop:
                return None
        with ThreadPoolExecutor(4) as pool:
            result = list(pool.map(reserve, range(4)))
        self.assertEqual(result.count(None), 2)
        self.assertEqual(self.ledger.export()['confirmed_plus_retained_reservations'], 720000)
        self.ledger.settle(next(r for r in result if r), usage(1))
        self.assertTrue(self.reserve())

    def test_unknown_quarantine(self):
        first, second = self.reserve(), self.reserve()
        self.ledger.unknown(first, 'TimeoutError')
        self.ledger.settle(second, usage(2))
        with self.assertRaises(BudgetStop):
            self.reserve()
        self.assertEqual(self.ledger.export()['confirmed_plus_retained_reservations'], 360002)

    def test_limits(self):
        for n in (0, 359999, 3000001):
            with self.assertRaises(BudgetStop):
                self.reserve(n)
        self.ledger.settle(self.reserve(2277863), usage(2277863))
        self.reserve()
        with self.assertRaises(BudgetStop):
            self.reserve()
        self.assertEqual(self.ledger.export()['confirmed_plus_retained_reservations'], 2637863)

    def test_violation_stops(self):
        with self.assertRaises(BudgetStop):
            self.ledger.settle(self.reserve(), usage(360001))
        self.assertTrue(self.ledger.export()['stopped'])
        with self.assertRaises(BudgetStop):
            self.reserve()

    def test_parallel_sse_and_audit(self):
        broker = self.broker()
        barrier = threading.Barrier(2)
        def send(request, timeout):
            if self.now < 10:
                barrier.wait(5)
            return stream(int(json.loads(request.data)['messages'][-1]['content']))
        opener = Mock(open=send)
        def dispatch(i):
            cap = broker.issue('executor')
            broker.tag_capability(cap, f's-{i}')
            return broker.dispatch(cap, body(str(i + 3)))
        with patch('urllib.request.build_opener', return_value=opener), ThreadPoolExecutor(3) as pool:
            replies = list(pool.map(dispatch, range(3)))
        self.assertEqual([v['usage']['total_tokens'] for v in replies], [3, 4, 5])
        evidence = self.ledger.export()
        self.close_db()
        self.assertFalse(Path(str(self.dbfile) + '-wal').exists())
        get = lambda name: (self.path / name).read_bytes()
        summary = collect.audit_ledger(self.dbfile.read_bytes(), evidence, get)
        self.assertEqual(summary['max_in_flight_reservations'], 2)
        self.assertEqual(summary['observed_min_interval'], 5)
        self.assertEqual(summary['verified_intervals'], 2)
        self.assertEqual(summary['confirmed_tokens'], 12)
        stem = self.path / 'provider-responses' / evidence['events'][0]['request_id']
        entry = read(stem.with_suffix('.json'))
        entry['response']['choices'][0]['message']['content'] = 'tamper'
        worker.write(stem.with_suffix('.json'), entry)
        with self.assertRaises(AssertionError):
            collect.audit_ledger(self.dbfile.read_bytes(), evidence, get)

    def test_native_rejections(self):
        broker = self.broker()
        for params in (dict(max_tokens=4097), dict(temperature=1), dict(enable_thinking=False),
                       dict(tools=[]), dict(model='other'), dict(stream=True)):
            with self.assertRaises((ValueError, PermissionError)):
                broker.dispatch(broker.issue('executor'), dict(body(), **params))
        self.assertEqual(broker.real_provider_calls, 0)

    def test_identity_mismatch(self):
        broker = self.broker()
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = stream(model='other')
            with self.assertRaises(PermissionError):
                broker.dispatch(broker.issue('executor'), body())
        self.assertTrue(broker.halted())
        self.assertEqual(self.ledger.export()['confirmed_tokens'], 3)

    def test_incomplete_sse(self):
        broker = self.broker()
        raw = io.BytesIO(b'data: [DONE]\n')
        raw.status = 200
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = raw
            with self.assertRaises(RuntimeError):
                broker.dispatch(broker.issue('executor'), body())
            with self.assertRaises(BudgetStop):
                broker.dispatch(broker.issue('executor'), body())
            self.assertEqual(build.return_value.open.call_count, 1)
        self.assertEqual(self.ledger.export()['unknown_requests'], 1)

    def test_timeout_wrapping(self):
        self.rock._exec=Mock(side_effect=[dict(exit_code=124)]+[dict(stdout=sha256(b'').hexdigest()),dict(stdout='')]*2)
        self.assertIn('timed out', self.rock.execute('sleep 300'))
        cmd=self.rock._exec.call_args_list[0].args[0]
        for word in ('timeout -k 5 120','unshare --net','--reuid=65534','--bounding-set=-all','--no-new-privs',
                     'env -i','/opt/conda/envs/testbed/bin','/opt/miniconda3/envs/testbed/bin'):
            self.assertIn(word,cmd)
        api=rock_api.RockAPI('dummy',123)
        api._request=Mock()
        api.execute('dummy','cmd',timeout=120)
        self.assertEqual(api._request.call_args.kwargs['timeout'],150)

    def test_patch_filters(self):
        self.rock._logged=Mock(return_value=(0,'abc',''))
        self.assertEqual(self.rock.get_patch(),'abc')
        cmd=self.rock._logged.call_args.args[0]
        for glob in ('*.pyc','**/__pycache__/**','.git/**','*.egg-info/**','**/*.so','.pytest_cache/**','build/**','dist/**'):
            self.assertIn("':(exclude)"+glob+"'",cmd)
        self.assertEqual(cmd.count(':(exclude)'),8)

    def test_official_stderr_timeout(self):
        self.rock.scrub_git=False
        self.rock.api = Mock()
        self.rock._exec=Mock(return_value={'stdout':sha256(b'x').hexdigest()})
        self.rock._logged=Mock(return_value=(0,'out','err'))
        self.assertEqual(self.rock.official_grade('x','x','x'),'out\nerr')
        failed = '>>>>> Start Test Output\nFAILED test_a.py::test_a\n1 failed in 0.1s'
        self.rock._logged.return_value = (1, failed, 'err')
        self.assertEqual(self.rock.official_grade('x', 'x', 'x'), failed + '\nerr')
        self.rock._logged.return_value=(124,'out','err')
        with self.assertRaisesRegex(RuntimeError, 'Official grading timed out'):
            self.rock.official_grade('x','x','x')

    def test_preflight(self):
        for code,interpreter in [(0,'testbed'),(128,'testbed'),(1,'base'),(1,'testbed')]:
            prefix='/opt/conda/envs/'+interpreter+'/bin/'
            self.rock._logged=Mock(side_effect=[(code,'',''),(0,prefix+'python\n'+prefix+'pytest\npytest 8.0','')])
            if code==1 and interpreter=='testbed':
                self.assertEqual(self.rock.preflight()['model_calls'],0)
            else:
                with self.assertRaises((PermissionError,RuntimeError)):
                    self.rock.preflight()

    def test_double_envelope(self):
        from cryptography.hazmat.primitives import serialization
        nonces = dict(bailian='a'*32, rock='b'*32)
        pairs, pub = envelopes.identities(nonces)
        codec = envelopes.transport()
        for name, key in pairs.items():
            self.assertEqual(serialization.load_pem_public_key(key[1]).key_size, 3072)
            nonce = pub[name]['nonce']
            value = codec.envelope('dummy', key[1], 'run', nonce)
            self.assertEqual(codec.open_envelope(value, *key, 'run', nonce), 'dummy')
            other = next(k for k in pairs if k != name)
            with self.assertRaises(PermissionError):
                codec.open_envelope(value, *pairs[other], 'run', nonce)
            with self.assertRaises(PermissionError):
                codec.open_envelope(value, *key, 'run', pub[other]['nonce'])
        with self.assertRaises(AssertionError):
            envelopes.identities(dict.fromkeys(nonces, 'duplicate'))
        from urllib.error import HTTPError
        cfg = dict(run_id='run', nonces=nonces, envelope_get={n: n for n in nonces})
        messages = [io.BytesIO(json.dumps(codec.envelope('dummy', pairs[n][1], 'run', nonces[n])).encode())
                    for n in nonces]
        missing = [HTTPError(n, 404, 'deleted', {}, None) for n in nonces]
        progress = Mock()
        with patch.object(envelopes, 'identities', return_value=(pairs.copy(), pub)), patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = messages + missing
            self.assertEqual(envelopes.receive(cfg, progress), dict.fromkeys(nonces, 'dummy'))
            self.assertEqual(build.return_value.open.call_count, 4)
        self.assertEqual(progress.call_args.kwargs['step'], 'both_received')

    def test_public_check(self):
        path = self.path / 'public.json'
        worker.write(path, policy.AUTH)
        deliver.public_check(path)
        for bad in ({'request': 1}, 'https://offline', 'x'*181, 'a\nb', {'nested': [{'instance_id': 'x'}]}):
            worker.write(path, bad)
            with self.assertRaises(AssertionError):
                deliver.public_check(path)

    def test_frozen(self):
        if not BUNDLED:
            for file in HERE.glob('*.py'):
                compile(file.read_bytes(), str(file), 'exec')
        core = [k for k in policy.FROZEN if k.startswith('phase2b_rev8_resume/')]
        self.assertEqual(len(core), 5)
        self.assertEqual(len(policy.FROZEN), 8)
        for name, digest in policy.FROZEN.items():
            self.assertEqual(sha256((SNAPSHOT / name).read_bytes()).hexdigest(), digest)
            if not BUNDLED and name in core:
                self.assertEqual(sha256((HERE.parent / name).read_bytes()).hexdigest(), digest)

    def test_scope_and_bundle(self):
        if BUNDLED:
            root = HERE
        else:
            from experiments.round2_verse.phase2c_p3_rock_hardening_v14 import control, history
            names = list(history.MEMOS)
            listed = '\0'.join(names).encode() + b'\0'
            with patch.object(history, 'ROOT', self.path), patch.object(history, 'sha') as digest:
                for name in names:
                    (self.path / name).touch()
                digest.side_effect = lambda p: history.MEMOS[p.name]
                history.check_scope(Mock(side_effect=[listed, b'', b'']))
                for unexpected, staged in ((b'other.txt', b''), (b'', names[0].encode())):
                    with self.assertRaises(PermissionError):
                        history.check_scope(Mock(side_effect=[listed + unexpected, b'', staged]))
                digest.side_effect = None
                digest.return_value = 'changed'
                with self.assertRaises(PermissionError):
                    history.check_scope(Mock(side_effect=[listed, b'', b'']))
            root = self.path / 'bundle'
            authorization = self.path / 'authorization.json'
            worker.write(authorization, policy.AUTH)
            template, plan = control.build_bundle(root, authorization)
        plan = read(root / 'swe_source_plan.json')
        cfg = dict(hard_token_budget=2637863, model_calls_allowed=True,
                   swe_cases=plan['micro_validation3_case_ids'],
                   record_archives_get={r['record_archive']['object_key']: 'fixture' for r in (plan['cases'][case] for case in policy.MICRO)},
                   rock_images={case: r['rock_image'] for case, r in plan['cases'].items() if case in policy.MICRO})
        if (root / 'private-offline.json').is_file():
            cfg = read(root / 'private-offline.json')
        self.assertEqual(worker.validate_inputs(root, cfg), (APPROVAL, plan))
        self.assertEqual(len(plan['cases']), 13)
        self.assertEqual(set(cfg['rock_images']), set(policy.MICRO))
        self.assertIn("'--isolation=oci','--network=none','--pull=never'", (root / 'setup_rootless.py').read_text())
        launcher.check_engine_config(root)
        setup = (root / 'setup_rootless.py').read_text()
        compile(setup, 'setup_rootless.py', 'exec')
        self.assertLess(setup.index("call('engine_config_readable'"), setup.index("pod('nonroot_engine_info'"))
        compile((root / 'worker.py').read_text(), 'worker.py', 'exec')
        if not BUNDLED:
            from contextlib import redirect_stdout
            store = Mock()
            store.object_exists.return_value = False
            store.sign_url.side_effect = lambda method, key, *args, **kw: 'fixture/' + key
            route = dict(base_url='https://offline.aliyuncs.com', credential={'type': 'fixture'})
            prefix = control.PREFIX + f'round2_verse/{policy.NAME}/{self.path.name}/'
            with (patch.multiple(control, RUN=self.path, BUNDLE=root, AUTH_PATH=authorization,
                                 PREFIX_RUN=prefix, WORK=history.WORK),
                  patch.object(control, 'direct_store', return_value=store),
                  patch.object(control, 'sign_transfer', return_value={}),
                  redirect_stdout(io.StringIO()) as log):
                control.configure(template, plan, route, '123')
                try:
                    control.tests()
                except AssertionError as error:
                    self.fail(log.getvalue() or str(error))
                proof = read(self.path / 'unit.json')
                self.assertEqual(proof['tests'], unittest.defaultTestLoader.loadTestsFromTestCase(Hardening).countTestCases())
                control.gate(self.path, read(self.path / 'plan.json'))
                store.object_exists.side_effect = [True, False, True, False]
                control.cleanup(read(self.path / 'plan.json'))
                self.assertEqual(store.delete_object.call_count, 2)
                self.assertEqual(read(self.path / 'credential_cleanup.json')['encrypted_objects_remaining'], 0)
                worker.write(root / 'private-offline.json', dict(cfg, nonces={}))
                with self.assertRaises((KeyError, AssertionError)):
                    control.gate(self.path, read(self.path / 'plan.json'))

    def test_receipts_and_authorization_lock(self):
        p0 = HERE / 'p0_acceptance.json' if BUNDLED else (
            HERE.parents[2] / 'results/round2_verse/phase2c_probes/p0_acceptance.json')
        auth = self.path / 'authorization.json'
        worker.write(auth, policy.AUTH)
        self.assertEqual(policy.verify(p0, auth), APPROVAL)
        for bad in (dict(api_concurrency_cap=3), dict(min_request_interval=4.99),
                    dict(automatic_retries=1), dict(reservation_floor=359999),
                    dict(paid_p3_completion_authorized=False), dict(authorizations={})):
            worker.write(auth, {**policy.AUTH, **bad})
            with self.assertRaises(PermissionError):
                policy.verify(p0, auth)
        with self.assertRaises(PermissionError):
            policy.verify(auth, auth)

    def test_sse_raw_corruption_and_wire_tampering(self):
        broker = self.broker()
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = stream()
            broker.dispatch(broker.issue('executor'), body())
        evidence = self.ledger.export()
        self.close_db()
        db = self.dbfile.read_bytes()
        def altered(name):
            raw = (self.path / name).read_bytes()
            return raw.replace(b'"ok"', b'"edited"') if name.endswith('.sse') else raw
        with self.assertRaises(AssertionError):
            collect.audit_ledger(db, evidence, altered)
        def changed(name):
            raw = (self.path / name).read_bytes()
            return raw.replace(b'"test"', b'"modified"') if name.endswith('.json') else raw
        with self.assertRaises(AssertionError):
            collect.audit_ledger(db, evidence, changed)

    def test_capability_exhaustion(self):
        broker = self.broker()
        cap = broker.issue('executor', 1)
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = stream()
            broker.dispatch(cap, body())
            with self.assertRaises(PermissionError):
                broker.dispatch(cap, body())
            build.return_value.open.assert_called_once()
        self.assertEqual(len(self.ledger.export()['events']), 1)

    def test_complete_only_metrics(self):
        rows = [dict(scored=True, passed=i != 1, normally_completed=True, elapsed_seconds=i, tokens=i*100)
                for i in range(3)]
        self.assertAlmostEqual(worker.metrics(rows)['pass_at_1'], 2/3)
        self.assertEqual(worker.metrics(rows)['mean_case_tokens'], 100)
        rows[0]['scored'] = False
        self.assertTrue(all(v is None for v in worker.metrics(rows).values()))

    def test_episode_attribution(self):
        ctx = self.context()
        barrier = threading.Barrier(3)
        def one(ctx, broker, slots, pair):
            index, _ = pair
            cap = broker.issue('executor')
            broker.tag_capability(cap, f's-{index}')
            barrier.wait(5)
            for _ in range(index + 1):
                broker.dispatch(cap, body())
            return dict(index=index, normally_completed=True, elapsed_seconds=1, passed=True, scored=True)
        with patch.object(worker, 'grade_one', one), patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = lambda *a, **kw: stream()
            result = worker.source3(ctx)
        self.assertEqual([r['calls'] for r in result['source_cases']], [1, 2, 3])
        self.assertEqual([r['tokens'] for r in result['source_cases']], [3, 6, 9])

    def test_three_isolated_episodes_and_real_log_parser(self):
        from phase2b_rev8_resume import rev12_coordinator, rev12_domains, experiment_backend

        ctx = self.context()
        gate = self.mock_gate()
        self.api = ctx.rock = Gateway()
        ctx.swe_plan = {}
        ctx.cfg['rock_images'].update(dict.fromkeys(ctx.cfg['swe_cases'], IMAGE))
        snapshots = []
        actors = threading.Barrier(3)
        root = self.path
        rows = {case: dict(base_commit=HEAD, instance_id=case, repo='fixture', test_patch='test',
                           problem_statement='fixture', FAIL_TO_PASS=['test_a.py::test_a'], PASS_TO_PASS=[])
                for case in ctx.cfg['swe_cases']}

        def workspace(_, path):
            path.mkdir()
            return {'swe': (None, None), 'imo_grading': None}, None, None

        class Actor:
            def __init__(self, job, broker, seed, expected, g, manifest, backend, **kw):
                self.job, self.broker, self.backend = job, broker, backend

            def _actor(self, role, episode):
                session = self.backend.sessions[episode['task_session']]
                session.start()
                cap = self.broker.issue(role)
                self.broker.tag_capability(cap, episode['_host_episode_id'])
                snapshots.append((self.job, self.serial, self.backend, self.broker, session))
                actors.wait(5)
                self.broker.dispatch(cap, body())
                return dict(status='completed', patch='pass' if self.job.name == 's-0' else 'diff', turns=2,
                            steps=[{'commands': ['true']}, {'kind': 'submit'}])

            def close(self):
                pass

        def grade(session, script, model_patch, test_patch):
            self.assertFalse(session.scrub_git)
            self.assertEqual(session.timeout, 1800)
            self.assertEqual((session.start_timeout, session.max_start_attempts), (420, 5))
            self.assertTrue(session.ready)
            session.receipts.append(dict(exit_code=0))
            if model_patch == 'pass':
                return '>>>>> Start Test Output\nPASSED test_a.py::test_a\n1 passed in 0.1s\n>>>>> End Test Output\n'
            return '>>>>> Start Test Output\nFAILED test_a.py::test_a\n1 failed in 0.1s\n>>>>> End Test Output\n'

        with (patch.object(rev12_domains, 'workspace', workspace),
              patch.object(rev12_coordinator, 'Coordinator', Actor),
              patch.object(experiment_backend, 'Backend', side_effect=lambda *a, **kw: Mock(sessions={})),
              patch.object(worker, 'records', return_value=rows),
              patch.object(ROCKContainerSession, 'official_grade', grade),
              patch('urllib.request.build_opener') as build):
            build.return_value.open.side_effect = lambda *a, **kw: stream()
            result = worker.source3(ctx)
        self.assertEqual(result['status'], 'completed', result)
        self.assertEqual(result['pass_at_1'], 1 / 3)
        self.assertEqual(result['normal_completion_rate'], 1)
        self.assertEqual(result['broker_failures'], [])
        self.assertTrue(all(r['scored'] for r in result['source_cases']))
        self.assertEqual([r['passed'] for r in result['source_cases']], [True, False, False])
        self.assertEqual(len(self.api.all_experiments), 6)
        self.assertEqual(len(self.api.stopped), 6)
        self.assertEqual([p['disk'] for p in self.api.payloads], ['20g'] * 6)
        self.assertEqual([len(set(column)) for column in zip(*snapshots)], [3, 3, 3, 1, 3])
        self.assertTrue(all(s[-1].model_calls == 1 for s in snapshots))
        for row in result['source_cases']:
            i = row['index']
            log = root / f's-{i}/grader-{i}.private.log'
            case = ctx.cfg['swe_cases'][i]
            (log.parent / 'private-records').mkdir()
            worker.write(log.parent / 'private-records' / (case + '.json'), rows[case])
            self.assertEqual(sha256(log.read_bytes()).hexdigest(), row['grader_log_sha256'])
        result.update(calls=3, tokens=9, confirmed_tokens=9, model=MODEL, backend='rock_sandbox')
        collect.reconcile(gate, result, self.ledger.export(), lambda name: (root / name).read_bytes(),
                          ctx.cfg['swe_cases'])
        self.assertEqual([r['pytest_counts'] for r in result['source_cases']],
                         [{'passed': 1}, {'failed': 1}, {'failed': 1}])
        with self.assertRaises(AssertionError):
            collect.reconcile(gate, result, self.ledger.export(), lambda name: b'tampered')

    def checkpoint_fixture(self):
        env = Mock(receipts=[dict(exit_code=0)], command_failure=None, step='ready')
        env.official_grade.return_value = '>>>>> Start Test Output\n1 passed\n>>>>> End Test Output'
        backend = worker.SWEProbeBackend.__new__(worker.SWEProbeBackend)
        backend.job, backend.errors, backend.verify_session = self.path, [], Mock()
        row = dict(index=2, scored=False, passed=None)
        return env, backend, row

    def test_checkpoint_precedes_failed_stop(self):
        env, backend, row = self.checkpoint_fixture()
        def fail():
            self.assertEqual(read(self.path/'grader-2.receipt.json')['log_sha256'],
                             sha256((self.path/'grader-2.private.log').read_bytes()).hexdigest())
            raise RuntimeError('stop rejected')
        env.close.side_effect = fail
        backend.grade_and_close(env, Mock(), dict(test_patch='test', base_commit=HEAD), 'script', 'diff', row)
        self.assertTrue(row['scored'] and row['passed'])
        self.assertEqual(row['cleanup'], 'unverified')
        self.assertEqual(backend.errors[-1]['error_type'], 'RuntimeError')
        env.official_grade.assert_called_once()
        env.close.assert_called_once()

    def test_primary_grader_failure_preserved(self):
        env, backend, row = self.checkpoint_fixture()
        env.official_grade.side_effect = ValueError('bad input')
        env.close.side_effect = RuntimeError('stop')
        with self.assertRaisesRegex(ValueError, 'bad input'):
            backend.grade_and_close(env, Mock(), dict(test_patch='test'), 'script', 'diff', row)
        self.assertFalse(row['scored'])
        self.assertEqual([e['step'] for e in backend.errors], ['official_grade', 'grader_cleanup'])

    def test_truncated_log_retained_unscored(self):
        env, backend, row = self.checkpoint_fixture()
        env.official_grade.return_value = '>>>>> Start Test Output\n1 passed'
        with self.assertRaisesRegex(RuntimeError, 'Invalid official'):
            backend.grade_and_close(env, Mock(), dict(test_patch='test'), 'script', 'diff', row)
        env.close.assert_called_once()
        self.assertFalse(row['scored'])
        path = self.path/'grader-2.private.log'
        with self.assertRaises(FileExistsError):
            worker.persist(path, b'overwrite')
        self.assertEqual(path.read_text(), env.official_grade.return_value)

    def test_remote_checkpoint_put_lost_ack_recovers_by_readback(self):
        with patch('urllib.request.build_opener') as build:
            spec = dict(put='https://offline.invalid/put', get='https://offline.invalid/get')
            build.return_value.open.side_effect = [IOError('lost ack'), io.BytesIO(b'log')]
            self.assertEqual(worker.upload_checkpoint(spec, b'log'), sha256(b'log').hexdigest())
            self.assertEqual(build.return_value.open.call_count, 2)
            build.return_value.open.side_effect = [IOError('lost ack'), io.BytesIO(b'tampered')]
            with self.assertRaises(IOError):
                worker.upload_checkpoint(spec, b'log')

    def test_remote_failure_never_overwrites_local_score(self):
        env, backend, row = self.checkpoint_fixture()
        backend.ctx = SimpleNamespace(cfg=dict(checkpoints={'2':{}}))
        with patch.object(worker, 'upload_checkpoint', side_effect=IOError('offline')), self.assertRaises(IOError):
            backend.grade_and_close(env, Mock(), dict(test_patch='test', base_commit=HEAD), 'script', 'diff', row)
        self.assertTrue(row['scored'] and row['passed'])
        self.assertTrue((self.path/'grader-2.receipt.json').exists())
        env.close.assert_called_once()

    def test_lost_stop_ack(self):
        self.clock()
        self.api.start('lost', IMAGE, 4200)
        request = self.api._request
        def lost(endpoint, *args, **kwargs):
            result = request(endpoint, *args, **kwargs)
            if endpoint == 'stop':
                raise RuntimeError('stop application error')
            return result
        self.api._request = lost
        self.api.close_experiment('lost')
        self.assertEqual(self.api.stopped, ['0'])
        self.assertEqual(self.api.stop_errors, ['RuntimeError'])
        self.assertFalse(self.api.list_active('lost'))

    def test_only_first_case_allowed_16384(self):
        broker = worker.SingleSolver(self.ledger, stage=STAGE, model=MODEL, base_url='https://offline.aliyuncs.com',
                                     rawdir=self.path / 'provider-responses', key='dummy', approval=APPROVAL)
        self.addCleanup(broker.finish)
        cap = broker.issue('executor')
        broker.tag_capability(cap, 's-0')
        broker.bind_session('s-0', self.rock)
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = stream()
            broker.dispatch(cap, dict(body(), max_tokens=16384))
            wire = json.loads(build.return_value.open.call_args.args[0].data)
            self.assertEqual(wire['max_tokens'], 16384)
            self.assertEqual(self.ledger.export()['events'][0]['reserved'], provider.request_bound(wire))
            with self.assertRaises(ValueError):
                provider.validate_native(wire)
            for i in (1, 2):
                other = broker.issue('executor')
                broker.tag_capability(other, f's-{i}')
                with self.assertRaises(PermissionError):
                    broker._reserve(other, wire, b'', 360000)
            build.return_value.open.assert_called_once()

    def test_missing_replay_or_cleanup_blocks_solver(self):
        ctx = self.context()
        ctx.cfg['swe_cases'] = list(policy.MICRO)
        for scored, cleanup in [(False, 'verified'), (True, 'unverified')]:
            with patch.object(worker, 'grade_one', return_value=dict(scored=scored, cleanup=cleanup)) as grade,                     patch.object(worker, 'SingleSolver') as broker:
                worker.supplement_cases(ctx, dict(source_cases=[{}, {}]), Mock())
                grade.assert_called_once()
                self.assertIsNone(grade.call_args.args[1])
                self.assertEqual(grade.call_args.args[-1], (2, policy.MICRO[2]))
                broker.assert_not_called()
        self.assertEqual(self.ledger.export()['events'], [])

    def test_replay_integrity(self):
        data = json.dumps(dict(status='completed', steps=[dict(commands=['true']), dict(kind='submit')],
                               patch='diff')).encode()
        hashes = dict(actor=sha256(data).hexdigest(), patch_sha256=sha256(b'diff').hexdigest())
        self.assertEqual(worker.verified_answer(data, hashes), dict(patch='diff'))
        for field in hashes:
            with self.assertRaises(PermissionError):
                worker.verified_answer(data, dict(hashes, **{field:'bad'}))

    def test_replay_rejects_three_pending(self):
        rows = [dict(request_id=i, reserved=360000, state='settled', used=1) for i in range(3)]
        transitions = [(i, state) for state in ('pending', 'settled') for i in range(3)]
        with self.assertRaises(AssertionError):
            collect.replay(rows, transitions)


if __name__ == '__main__':
    unittest.main()
