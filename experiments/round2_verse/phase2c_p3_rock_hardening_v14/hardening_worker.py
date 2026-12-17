"""Preflight precedes any ROCK work. Verify the sealed v6 gate before acquiring credentials."""
import io
import tarfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
import json
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import uuid

if __package__:
    from .preflight import run_preflight
    from .policy import PREFLIGHT
    from .envelopes import receive
    from .policy import AUTH, BOUNDS_SHA, FROZEN, MODEL, STAGE, TOTAL, pinned, verify, sealed_gate
    from .probe_ledger import ProbeLedger
    from .provider import NATIVE_LIMITS, ProbeBroker, diagnostic
    from .rock_api import RockAPI, valid_lifetime
    from .rock_session import ROCKContainerSession
else:
    from preflight import run_preflight
    from policy import PREFLIGHT
    from envelopes import receive
    from policy import AUTH, BOUNDS_SHA, FROZEN, MODEL, STAGE, TOTAL, pinned, verify, sealed_gate
    from probe_ledger import ProbeLedger
    from provider import NATIVE_LIMITS, ProbeBroker, diagnostic
    from rock_api import RockAPI, valid_lifetime
    from rock_session import ROCKContainerSession

GATE = 'rock_two_wave_gate.json'
SOURCE = 'cell3a_swe_kimi_source3.json'
TELEMETRY = 'rock_startup_telemetry.json'


def persist(path, data):
    """Commit once, before any teardown. Fail closed on collision or byte drift."""
    tmp = path.with_name('.' + uuid.uuid4().hex)
    try:
        with tmp.open('xb') as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        tmp.unlink(missing_ok=True)
    if path.is_symlink() or path.read_bytes() != data:
        raise IOError('Evidence readback mismatch')
    return sha256(data).hexdigest()


def upload_checkpoint(spec, payload):
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(spec['put'], payload, {
        'Content-Type': 'application/octet-stream', 'x-oss-forbid-overwrite': 'true'}, method='PUT')
    try:
        with opener.open(request, timeout=60) as reply:
            if reply.status not in (200, 201):
                raise IOError('Checkpoint rejected')
    except OSError:
        # Lost PUT acknowledgements are reconciled by readback, never a blind overwrite.
        pass
    with opener.open(spec['get'], timeout=60) as reply:
        if reply.read(len(payload) + 1) != payload:
            raise IOError('Checkpoint readback mismatch')
    return sha256(payload).hexdigest()


def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')


def validate_inputs(root, cfg):
    approval = verify(root / 'p0_acceptance.json', root / 'authorization.json')
    assert cfg['hard_token_budget'] == TOTAL and cfg['model_calls_allowed'] is True
    assert json.loads((root / 'frozen_hashes.json').read_bytes()) == FROZEN
    for name, digest in FROZEN.items():
        assert sha256((root / name).read_bytes()).hexdigest() == digest
    pinned(root / 'native_request_bounds.json', BOUNDS_SHA)
    bounds = pinned(root / 'kimi_request_bounds.json', AUTH['kimi_bounds_sha256'])
    assert (bounds['input_ceiling'], bounds['extra_reasoning_reserve'], bounds['historical_floor']) == NATIVE_LIMITS[MODEL]
    plan = json.loads((root / 'swe_source_plan.json').read_bytes())
    assert gate_passed(sealed_gate(root / 'prior' / GATE))
    assert 'gate12_cases' not in cfg and AUTH['steps'] == ['sealed_v13_preflight', 'regrade_2', 'solve_0']
    gate, swe = plan['final_validation'], cfg['swe_cases']
    assert gate == AUTH['gate_cases'] == plan['final_validation'] and len(gate) == 12
    assert swe == AUTH['micro_validation3_case_ids'] == json.loads((root / 'swe_slice_plan.json').read_bytes())['micro_validation3_case_ids']
    assert len(set(gate)) == 12 and len(swe) == len(set(swe)) == 3
    assert len(set(gate) & set(swe)) == 2 and len(set(gate + swe)) == 13 and swe == plan['micro_validation3_case_ids']
    assert set(gate + swe) == set(plan['cases'])
    assert set(cfg['rock_images']) == set(swe)
    assert set(cfg['record_archives_get']) == {r['record_archive']['object_key'] for r in (plan['cases'][case] for case in swe)}
    for case in swe:
        row = plan['cases'][case]
        assert row['role'] == 'val' and row['rock_image'] == cfg['rock_images'][case]
        assert re.fullmatch(r'[^\s@]+@sha256:[0-9a-f]{64}', row['rock_image'])
    return approval, plan


def records(ctx, cases, job):
    from phase2b_rev8_resume.task_cache import restore_records
    dest = job / 'private-records'
    rows = restore_records(ctx.cfg, ctx.swe_plan, cases, dest)
    for case in cases:
        (dest / (case + '.json')).chmod(0o400)
    return rows


def check_shutdown(api):
    with api.lock:
        experiments = list(api.all_experiments)
    counts = []
    for exp in experiments:
        try:
            counts.append(len(api.list_active(exp)))
        except Exception:
            counts.append(None)
    return dict(experiments=len(counts), active_counts=counts,
                remaining_active_instances=None if None in counts else sum(counts))


def gate_passed(row):
    n = AUTH['rock_gate_capacity']
    waves = row.get('waves', [])
    if (row['status'] != 'passed' or row.get('rock_capacity') != n or len(waves) != AUTH['rock_waves']
            or row['remaining_active_instances'] != 0 or row['model_calls'] != 0 or row['tokens'] != 0):
        return False
    return (verified_waves(waves) and waves[-1]['experiments'] == row['experiments']
            and row['active_counts'] == [0] * row['experiments'])


def verified_waves(waves):
    """Check the entire completed prefix before allocating another sandbox."""
    n = AUTH['rock_gate_capacity']
    identities = set()
    previous = 0
    for i, wave in enumerate(waves):
        if (wave['status'] != 'passed' or wave['wave'] != i or wave['simultaneous_verified'] != n
                or not wave['distinct_ids'] or wave['remaining_active_instances'] != 0
                or wave['model_calls'] or wave['tokens'] or len(wave['slots']) != n
                or not n <= wave['experiments'] - previous <= n * 3
                or wave['active_counts'] != [0] * wave['experiments']):
            return False
        previous = wave['experiments']
        for slot, p in enumerate(wave['slots'], i * n):
            marker = f'# phase2c slot={slot:02d}\n'.encode()
            if (not p['live'] or p['slot'] != slot or p['wave'] != i
                    or not all(p[k] is True for k in ('isAlive', 'image_match', 'scope_match', 'isolated',
                                                      'log_sha256_verified', 'head_verified', 'ownership', 'git_baseline'))
                    or p['state'] != 'running' or not valid_lifetime(p.get('auto_clear_seconds'))
                    or not valid_lifetime(p.get('final_auto_clear_seconds'))
                    or p['step'] != 'completed' or p['error_type'] is not None
                    or p['disk_requested'] != '20g' or p['disk_observed'] != '20g'
                    or p['preflight']['status'] != 'passed' or p['preflight']['model_calls'] != 0
                    or p['readback_sha256'] != sha256(marker).hexdigest()
                    or not re.fullmatch('[a-f0-9]{64}', p['sid_sha256'])
                    or not re.fullmatch('[a-f0-9]{64}', p['patch_sha256'])):
                return False
            identities.add(p['sid_sha256'])
    return bool(waves) and len(identities) == n * len(waves)


class SWEProbeBackend:
    def __init__(self, ctx, job, slots, episode_id):
        from phase2b_rev8_resume.experiment_backend import Backend
        self.host = Backend(ctx.root, job, ctx.cfg, ctx.swe_plan, ctx.ledger, enable_task_runtime=False)
        self.errors = []
        self.proofs = []
        self.closed = False
        self.close = self.host.close
        self.sessions = self.host.sessions
        self.rock_api, self.rock_slots = ctx.rock, slots
        self.episode_id = episode_id
        self.references = ctx.cfg['rock_images']
        self.ctx, self.job = ctx, job

    def verify_session(self, session):
        session.start()
        assert session.ready and session.step == 'ready' and session.model_calls == 0
        self.proofs.append(dict(stage=session.purpose['stage'], scrub_git=session.scrub_git,
                                head_verified=True, isolation_verified=True, disk=session.disk_observed,
                                sid_sha256=sha256(session.sid.encode()).hexdigest()))

    def executor_tool(self, episode, name, args):
        # The native loop always calls task_close in finally. Revoke access
        # here, but leave blocking teardown to the host after actor_result.
        session = self.sessions.get(episode.get('task_session'))
        if session is None or self.closed:
            raise PermissionError('No live task session')
        try:
            if name == 'task_close' and not args:
                with session.lock:
                    self.closed = True
                    session.ready = False
                return True
            return self.host.executor_tool(episode, name, args)
        except Exception as error:
            tool = name if name in ('task_start', 'task_execute', 'task_get_patch', 'task_close') else 'invalid'
            self.errors.append(dict(tool=tool, step=session.step, **diagnostic(error)))
            raise

    def instance(self, case):
        from verse.runtime import swe_judge as judge
        row = records(self.ctx, [case], self.job)[case]
        instance = judge._as_instance(row)
        if not instance or not instance.get('base_commit'):
            raise ValueError('Invalid frozen SWE source record')
        instance['problem_statement'] = instance.get('problem_statement') or row.get('problem_statement')
        if not instance['problem_statement']:
            raise ValueError('Missing public statement')
        return instance

    def task_image(self, case):
        return self.references[case]

    def task_session(self, image, head):
        return ROCKContainerSession(self.rock_api, image, head, self.rock_slots,
                                    start_timeout=420, max_start_attempts=5,
                                    purpose=dict(stage='solver', slot=int(self.episode_id[2:])))

    def model_episode(self, co, image, head, problem, session_time=3300):
        key = uuid.uuid4().hex
        session = self.task_session(image, head)
        co.broker.bind_session(self.episode_id, session)
        self.sessions[key] = session
        try:
            # Startup is checked on the trusted host. The scoped task_start
            # still checks the actor's binding and returns idempotently.
            self.verify_session(session)
            result = co._actor('executor', {
                'domain': 'swe', '_host_episode_id': self.episode_id, 'task_session': key, 'wall_seconds': session_time,
                'public_instance': {'problem_statement': problem, 'bound_image': image},
            })
            if result['status'] != 'completed' or not isinstance(result['patch'], str):
                raise RuntimeError('SWE episode infrastructure failure')
            return result
        except Exception as error:
            self.errors.append(dict(step=session.step, command_failure=session.command_failure, **diagnostic(error)))
            raise
        finally:
            try:
                session.close()
            except Exception as error:
                self.errors.append(dict(step='cleanup', **diagnostic(error)))
                raise
            finally:
                del self.sessions[key]

    def grader(self, image, instance, patch, row):
        from verse.runtime import swe_judge as judge
        nodes = instance['FAIL_TO_PASS'] + instance['PASS_TO_PASS']
        if not nodes:
            raise PermissionError('The official test denominator is empty')
        script = judge._build_eval_script(instance, nodes)
        index = int(self.episode_id[2:])
        env = ROCKContainerSession(self.rock_api, image, instance['base_commit'], self.rock_slots,
                                   start_timeout=420, max_start_attempts=5, command_timeout=1800, scrub_git=False,
                                   purpose=dict(stage='grader', slot=index))
        self.grade_and_close(env, judge, instance, script, patch, row)

    def grade_and_close(self, env, judge, instance, script, patch, row):
        prefix = f"grader-{row['index']}"
        try:
            self.verify_session(env)
            env.step = 'official_grade'
            log = env.official_grade(script, patch, instance['test_patch'])
            env.step = 'checkpoint'
            digest = persist(self.job / (prefix + '.private.log'), log.encode())
            row.update(grader_log_sha256=digest, patch_sha256=sha256(patch.encode()).hexdigest())
            if not valid_grader_log(judge, instance, log):
                raise RuntimeError('Invalid official log')
            passed = bool(judge._resolved_from_log(instance, log))
            proof = dict(index=row['index'], passed=passed, log_sha256=digest, patch_sha256=row['patch_sha256'],
                         base_commit=instance['base_commit'], streams=env.receipts[-1],
                         script_sha256=sha256(script.encode()).hexdigest())
            record = json.dumps(proof, sort_keys=True).encode()
            checkpoint = persist(self.job / (prefix + '.receipt.json'), record)
            row.update(passed=passed, scored=True, step='completed', checkpoint_sha256=checkpoint)
            if hasattr(self, 'ctx') and 'checkpoints' in self.ctx.cfg:
                env.step = 'oss_checkpoint'
                payload = record + b'\n' + log.encode()
                spec = self.ctx.cfg['checkpoints'][str(row['index'])]
                row['oss_checkpoint_sha256'] = upload_checkpoint(spec, payload)
        except Exception as error:
            self.errors.append(dict(step=env.step, command_failure=env.command_failure, **diagnostic(error)))
            raise
        finally:
            try:
                env.close()
                row['cleanup'] = 'verified'
            except Exception as error:
                row['cleanup'] = 'unverified'
                self.errors.append(dict(step='grader_cleanup', **diagnostic(error)))
            row['session_errors'] = list(self.errors)


def native_only(result):
    steps = result['steps']
    if not steps or steps[-1].get('kind') != 'submit' or result.get('turns', 0) >= 100:
        return False
    as_text = json.dumps(steps, ensure_ascii=False)
    return ('spam_abort' not in as_text and 'store_diff' not in as_text
            and any(step.get('commands') for step in steps))


def valid_grader_log(judge, instance, log):
    return ('>>>>> Start Test Output' in log and '>>>>> End Test Output' in log and 'T2E_TEST_PATCH_FAILED' not in log
            and bool(judge._parse_pytest_log(instance, log)
                     or judge._summary_counts(judge._between_sentinels(log))))


def grade_one(ctx, broker, slots, pair):
    from phase2b_rev8_resume.rev12_coordinator import Coordinator
    from phase2b_rev8_resume.rev12_domains import workspace
    from verse.runtime import swe_judge as judge

    index, case = pair
    started = time.monotonic()
    episode_id = f's-{index}'
    job = ctx.output / episode_id
    backend = None
    row = dict(index=index, scored=False, normally_completed=False, passed=None)
    try:
        with ExitStack() as stack:
            row['step'] = 'workspace'
            routes, g, manifest = workspace(ctx.root, job)
            row['step'] = 'backend'
            backend = SWEProbeBackend(ctx, job, slots, episode_id)
            stack.callback(backend.close)
            row['step'] = 'instance'
            instance = backend.instance(case)
            image = backend.task_image(case)
            if broker is None:
                assert index == 2 and case == AUTH['micro_validation3_case_ids'][2]
                record = job / 'private-records' / (case + '.json')
                pinned(record, AUTH['replay_sha256']['record'])
                answer = original_answer(ctx)
                row.update(normally_completed=True, origin='v13_regrade_only')
            else:
                co = Coordinator(job, broker, *routes['swe'], g, manifest, backend,
                                 imo_s0=routes['imo_grading'], source_root=ctx.root,
                                 native_actor=ctx.root / 'phase2b_rev8_resume/native_executor.py')
                stack.callback(co.close)
                # RoleRuntime names are global to the shared rootless engine.
                co.serial = index * 1000
                if broker.halted():
                    raise RuntimeError('Provider stopped')
                row['step'] = 'solver'
                answer = backend.model_episode(co, image, instance['base_commit'], instance['problem_statement'],
                                               session_time=3300)
                row['normally_completed'] = native_only(answer)
                if broker.halted():
                    raise RuntimeError('Provider stopped before scoring')
            row['step'] = 'grader'
            backend.grader(image, instance, answer['patch'], row)
    except Exception as error:
        row.update(**diagnostic(error))
        if row['scored']:
            row['cleanup'] = 'unverified'
        row['session_errors'] = backend.errors if backend is not None else []
        actor_path = job / f'actors/{1000*index+1:04d}-executor/output/actor_result.json'
        if actor_path.is_file() and not actor_path.is_symlink():
            actor = json.loads(actor_path.read_bytes())
            if actor.get('status') == 'stopped':
                kind = actor.get('error_type')
                row['actor_error'] = kind if kind in ('RuntimeError', 'TransportHardStop', 'PermissionError',
                                                       'TimeoutError', 'ValueError', 'KeyError') else 'other'
                code = actor.get('broker_HTTP_status')
                row['local_broker_http_status'] = code if type(code) is int else None
    row['sessions'] = backend.proofs if backend is not None else []
    row['elapsed_seconds'] = round(time.monotonic() - started, 3)
    return row


def metrics(rows):
    complete = len(rows) == 3 and all(r['scored'] for r in rows)
    return {name: statistics.mean(row[key] for row in rows) if complete else None
            for name, key in [('pass_at_1', 'passed'), ('normal_completion_rate', 'normally_completed'),
                              ('mean_case_tokens', 'tokens'), ('mean_case_seconds', 'elapsed_seconds')]}


def original_answer(ctx):
    from phase2b_rev8_resume.task_cache import restore_members
    name = 'worker/worker-evidence.tar.gz'
    expected = dict(sha256=AUTH['v13_delivery_sha256'], bytes=2542549)
    raw = restore_members(ctx.cfg['replay_get'], expected, {name: dict(
        sha256='be200a0a3cd83f995fbfb74f80a9c0bbdc781b8583999899bc4a4b3e9060cd3a')})[name]
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        data = t.extractfile('output/s-2/actors/2001-executor/output/actor_result.json').read()
    return verified_answer(data, AUTH['replay_sha256'])


def verified_answer(data, hashes):
    if sha256(data).hexdigest() != hashes['actor']:
        raise PermissionError('Actor evidence mismatch')
    answer = json.loads(data)
    if (answer['status'] != 'completed' or not native_only(answer)
            or sha256(answer['patch'].encode()).hexdigest() != hashes['patch_sha256']):
        raise PermissionError('Replay mismatch')
    return dict(patch=answer['patch'])


class SingleSolver(ProbeBroker):
    output_limit = AUTH['stage_b_max_tokens']

    def _reserve(self, capability, native, input_bytes, bound):
        if self.episodes.get(capability) != 's-0' or 's-0' not in self.sessions:
            raise PermissionError('Only the first case can use the provider')
        return super()._reserve(capability, native, input_bytes, bound)


def source3(ctx):
    assert ctx.cfg['base_url'] == 'https://offline.aliyuncs.com'
    broker = ProbeBroker(ctx.ledger, stage=STAGE, model=MODEL, base_url=ctx.cfg['base_url'],
                         api_concurrency_cap=AUTH['api_concurrency_cap'],
                         key=ctx.key, rawdir=ctx.output / 'provider-responses', approval=ctx.approval)
    assert broker.upstream_temperature == ctx.preflight['upstream_temperature']
    capacity = AUTH['swe_source3_capacity']
    slots = threading.BoundedSemaphore(capacity)
    try:
        with ThreadPoolExecutor(max_workers=capacity) as pool:
            rows = list(pool.map(lambda pair: grade_one(ctx, broker, slots, pair), enumerate(ctx.cfg['swe_cases'])))
    finally:
        broker.finish()
    events = [e for e in ctx.ledger.export()['events'] if e['episode_id'].startswith('s-')]
    for row in rows:
        row['upstream_temperature'] = broker.upstream_temperature
        episode = 's-' + str(row['index'])
        own = [e for e in events if e['episode_id'] == episode]
        row['broker_failures'] = [failure for failure in broker.failures if failure['episode_id'] == episode]
        row.update(calls=len(own), tokens=sum(e['used'] or 0 for e in own))
        row['confirmed_tokens'] = row['tokens']
        if not own or any(e['state'] != 'settled' for e in own):
            row.update(scored=False, passed=None)
    assert sum(r['calls'] for r in rows) == len(events)
    status = 'completed' if all(r['scored'] for r in rows) and not broker.halted() and not broker.failures else 'incomplete'
    return dict(status=status, source_cases=rows, broker_failures=broker.failures, budget_stopped=broker.budget_stopped, **metrics(rows))


def execute_stages(ctx, progress):
    assert ctx.cfg['base_url'] == 'https://offline.aliyuncs.com'
    receipt = ctx.root / 'prior' / GATE
    gate = sealed_gate(receipt)
    if not gate_passed(gate) or ctx.ledger.export()['events']:
        raise PermissionError('Sealed gate or initial ledger rejected')
    (ctx.output / GATE).write_bytes(receipt.read_bytes())
    rows = [dict(index=i, scored=False, passed=None, normally_completed=None, step='not_started',
                 calls=0, tokens=0, confirmed_tokens=0, elapsed_seconds=None, sessions=[], broker_failures=[])
            for i in range(3)]
    result = dict(status='not_started', source_cases=rows, wall_seconds=None, broker_failures=[], **metrics([]))
    try:
        progress(step='kimi_contract_preflight')
        ctx.preflight = run_preflight(ctx)
        write(ctx.output / PREFLIGHT, ctx.preflight)
        if (ctx.preflight['status'] != 'passed' or len(ctx.preflight['dialogs']) != 2
                or ctx.preflight['unknown_requests'] or ctx.preflight['bound_violations']
                or ctx.preflight['tokens'] > AUTH['preflight_cap']):
            raise RuntimeError('Stage A failed before ROCK')
        progress(step='swe_source3', model_api_calls=ctx.preflight['calls'], api_tokens=ctx.preflight['tokens'],
                 upstream_temperature=ctx.preflight['upstream_temperature'],
                 temperature_waiver_used=ctx.preflight['temperature_waiver_used'])
        started = time.monotonic()
        try:
            result = source3(ctx)
        finally:
            result['wall_seconds'] = round(time.monotonic() - started, 3)
        if result['status'] != 'completed':
            raise RuntimeError('Incomplete official grading')
    finally:
        evidence = ctx.ledger.export()
        events = evidence['events']
        summary = {k: v for k, v in evidence.items() if k != 'events'}
        summary['calls'] = len(events)
        swe = [e for e in events if e['episode_id'].startswith('s-')]
        used = sum(e['used'] or 0 for e in swe)
        write(ctx.output / SOURCE, dict(result, model=MODEL, backend='rock_sandbox', official_denominator=3,
                                        upstream_temperature=ctx.preflight['upstream_temperature'],
                                        calls=len(swe), tokens=used, confirmed_tokens=used))
        write(ctx.output / 'ledger_export.private.json', evidence)
        write(ctx.output / 'token_summary.json', summary)
        api = ctx.rock
        with api.lock:
            write(ctx.output / 'sandbox.private.json', dict(created=api.created, observations=api.observations,
                                                          all_experiments=api.all_experiments))
            write(ctx.output / TELEMETRY, dict(attempts=api.startup_attempts,
                                              total_attempts=len(api.all_experiments)))
        shutdown = check_shutdown(api)
        write(ctx.output / 'sandbox_shutdown.json', shutdown)
        progress(model_api_calls=len(events), api_tokens=summary['confirmed_tokens'],
                 unknown_requests=summary['unknown_requests'],
                 charged_tokens=summary['confirmed_plus_retained_reservations'])
        if shutdown['remaining_active_instances'] != 0 or summary['stopped'] or summary['unknown_requests']:
            raise RuntimeError('Incomplete shutdown or ledger quarantine')


def supplement_cases(ctx, result, progress):
    rows = result['source_cases']
    slots = threading.BoundedSemaphore(1)
    cases = ctx.cfg['swe_cases']
    assert cases == AUTH['micro_validation3_case_ids']
    rows[0] = grade_one(ctx, None, slots, (2, cases[2]))
    rows[0].update(calls=0, tokens=0, confirmed_tokens=0, broker_failures=[])
    result['status'] = 'incomplete'
    if (not rows[0]['scored'] or rows[0].get('cleanup') != 'verified'
            or not rows[0].get('oss_checkpoint_sha256')
            or ctx.ledger.export()['events'] or check_shutdown(ctx.rock)['remaining_active_instances'] != 0):
        return
    progress(step='solve_0', replay_scored=True, model_api_calls=0, api_tokens=0)
    broker = SingleSolver(ctx.ledger, stage=STAGE, model=MODEL, base_url=ctx.cfg['base_url'],
                          api_concurrency_cap=1, key=ctx.key, rawdir=ctx.output / 'provider-responses',
                          approval=ctx.approval)
    try:
        rows[1] = grade_one(ctx, broker, slots, (0, cases[0]))
    finally:
        broker.finish()
    events = ctx.ledger.export()['events']
    assert all(e['episode_id'] == 's-0' for e in events)
    total = sum(e['used'] or 0 for e in events)
    rows[1].update(calls=len(events), tokens=total, confirmed_tokens=total, broker_failures=broker.failures,
                   upstream_temperature=0, max_tokens=broker.output_limit)
    result.update(broker_failures=broker.failures, budget_stopped=broker.budget_stopped)
    if (events and all(e['state'] == 'settled' for e in events) and rows[1]['scored']
            and rows[1].get('cleanup') == 'verified' and rows[1].get('oss_checkpoint_sha256')
            and not broker.halted() and not broker.failures):
        result['status'] = 'completed'


def supplement(ctx, progress):
    receipt = ctx.root / 'prior' / GATE
    gate = sealed_gate(receipt)
    if not gate_passed(gate) or ctx.ledger.export()['events']:
        raise PermissionError('Sealed gate or initial ledger rejected')
    (ctx.output / GATE).write_bytes(receipt.read_bytes())
    rows = [dict(index=i, scored=False, passed=None, normally_completed=None, step='not_started',
                 calls=0, tokens=0, confirmed_tokens=0, elapsed_seconds=None, sessions=[], broker_failures=[])
            for i in (2, 0)]
    result = dict(status='not_started', source_cases=rows, wall_seconds=None, broker_failures=[], **metrics([]))
    try:
        ctx.preflight = pinned(ctx.root / 'sealed_preflight.json', AUTH['replay_sha256']['preflight'])
        assert ctx.preflight['status'] == 'passed' and ctx.preflight['upstream_temperature'] == 0
        persist(ctx.output / PREFLIGHT, (ctx.root / 'sealed_preflight.json').read_bytes())
        progress(step='regrade_2')
        started = time.monotonic()
        try:
            supplement_cases(ctx, result, progress)
        finally:
            result['wall_seconds'] = round(time.monotonic() - started, 3)
        if result['status'] != 'completed':
            raise RuntimeError('Incomplete supplement')
    finally:
        evidence = ctx.ledger.export()
        events = evidence['events']
        summary = {k: v for k, v in evidence.items() if k != 'events'}
        summary['calls'] = len(events)
        swe = [e for e in events if e['episode_id'].startswith('s-')]
        used = sum(e['used'] or 0 for e in swe)
        write(ctx.output / SOURCE, dict(result, model=MODEL, backend='rock_sandbox', official_denominator=None, supplemental_only=True,
                                        upstream_temperature=ctx.preflight['upstream_temperature'],
                                        calls=len(swe), tokens=used, confirmed_tokens=used))
        write(ctx.output / 'ledger_export.private.json', evidence)
        write(ctx.output / 'token_summary.json', summary)
        api = ctx.rock
        with api.lock:
            write(ctx.output / 'sandbox.private.json', dict(created=api.created, observations=api.observations,
                                                          all_experiments=api.all_experiments))
            write(ctx.output / TELEMETRY, dict(attempts=api.startup_attempts,
                                              total_attempts=len(api.all_experiments), stop_errors=api.stop_errors))
        shutdown = check_shutdown(api)
        write(ctx.output / 'sandbox_shutdown.json', shutdown)
        progress(model_api_calls=len(events), api_tokens=summary['confirmed_tokens'],
                 unknown_requests=summary['unknown_requests'],
                 charged_tokens=summary['confirmed_plus_retained_reservations'])
        if shutdown['remaining_active_instances'] != 0 or summary['stopped'] or summary['unknown_requests']:
            raise RuntimeError('Incomplete shutdown or ledger quarantine')


def run(root, output, cfg, progress):
    from phase2b_rev8_resume.restore_imo_inputs import restore
    approval, plan = validate_inputs(root, cfg)
    assert set(cfg['checkpoints']) == {'2','0'} and cfg['replay_get']
    progress(step='setup_rootless')
    with (output / 'setup.private.log').open('w') as log:
        subprocess.run([sys.executable, 'setup_rootless.py'], check=True, timeout=1500, stdout=log, stderr=log)
    # The frozen Backend requires the existing non-test IMO input layout.
    restore({**cfg, 'model_calls_allowed': False, 'hard_token_budget': 0},
            json.loads((root / 'imo_input_restore_plan.json').read_text()), output / 'imo-inputs')
    engine = json.loads((root / 'engine-config.json').read_text())
    for path in (output / 'imo-inputs', *(output / 'imo-inputs').rglob('*')):
        os.chown(path, engine['container_host_uid'], engine['container_host_gid'])
        path.chmod(0o700 if path.is_dir() else 0o400)

    ledger = ProbeLedger(output / AUTH['ledger'])
    try:
        # Exercise the real host-side schema validator before the handoff.
        from phase2b_rev8_resume.codec import encode, ALIASES
        from phase2b_rev8_resume.native_executor import _EXECUTOR_TOOLS
        encode('executor', ALIASES['executor'], dict(messages=[dict(role='user', content='preflight')],
                                                    tools=_EXECUTOR_TOOLS, max_tokens=4096))
        secrets = receive(cfg, progress)
        ctx = SimpleNamespace(root=root, output=output, cfg=cfg, approval=approval, swe_plan=plan,
                              ledger=ledger, rock=RockAPI(secrets['rock'], cfg['rock_user_id'],
                                                           min_start_interval=AUTH['min_start_interval']),
                              key=secrets['bailian'])
        del secrets
        supplement(ctx, progress)
    finally:
        ledger.close_clean()
