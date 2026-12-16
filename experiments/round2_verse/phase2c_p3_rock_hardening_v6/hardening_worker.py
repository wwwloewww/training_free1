"""One Nebula job. A verified two-wave zero-token gate precedes any dispatch."""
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
    from .envelopes import receive
    from .policy import AUTH, BOUNDS_SHA, FROZEN, MODEL, STAGE, TOTAL, pinned, verify
    from .probe_ledger import ProbeLedger
    from .provider import NATIVE_LIMITS, ProbeBroker
    from .rock_api import RockAPI, valid_lifetime
    from .rock_session import ROCKContainerSession
else:
    from envelopes import receive
    from policy import AUTH, BOUNDS_SHA, FROZEN, MODEL, STAGE, TOTAL, pinned, verify
    from probe_ledger import ProbeLedger
    from provider import NATIVE_LIMITS, ProbeBroker
    from rock_api import RockAPI, valid_lifetime
    from rock_session import ROCKContainerSession

GATE = 'rock_two_wave_gate.json'
SOURCE = 'cell3a_swe_minimax_source3.json'
TELEMETRY = 'rock_startup_telemetry.json'


def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')


def validate_inputs(root, cfg):
    approval = verify(root / 'p0_acceptance.json', root / 'authorization.json')
    assert cfg['hard_token_budget'] == TOTAL and cfg['model_calls_allowed'] is True
    assert json.loads((root / 'frozen_hashes.json').read_bytes()) == FROZEN
    for name, digest in FROZEN.items():
        assert sha256((root / name).read_bytes()).hexdigest() == digest
    bounds = pinned(root / 'native_request_bounds.json', BOUNDS_SHA)['models'][MODEL]
    assert (bounds['input_ceiling'], bounds['extra_reasoning_reserve'], bounds['historical_floor']) == NATIVE_LIMITS[MODEL]
    plan = json.loads((root / 'swe_source_plan.json').read_bytes())
    gate, swe = cfg['gate12_cases'], cfg['swe_cases']
    assert gate == AUTH['gate_cases'] == plan['final_validation'] and len(gate) == 12
    assert swe == AUTH['micro_validation3_case_ids'] == json.loads((root / 'swe_slice_plan.json').read_bytes())['micro_validation3_case_ids']
    assert len(set(gate)) == 12 and len(swe) == len(set(swe)) == 3
    assert len(set(gate) & set(swe)) == 2 and len(set(gate + swe)) == 13 and swe == plan['micro_validation3_case_ids']
    assert set(gate + swe) == set(plan['cases']) == set(cfg['rock_images'])
    assert set(cfg['record_archives_get']) == {r['record_archive']['object_key'] for r in plan['cases'].values()}
    for case, row in plan['cases'].items():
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


def probe_slot(session, slot):
    session.step = 'verify_live'
    status = session.api.status(session.sid)
    session.verify_live(status)
    session.step = 'preflight'
    checks = session.preflight()
    session.step = 'readback'
    marker = f'# phase2c slot={slot:02d}'
    name = 'phase2c_native_probe.py'
    command = f"set -C; printf '%s\\n' '{marker}' > {name} && cat -- {name}"
    code, content, err = session._logged(command)
    expected = marker + '\n'
    if code or err or content != expected or session.receipts[-1]['stdout_sha256'] != sha256(expected.encode()).hexdigest():
        raise RuntimeError('Isolated readback mismatch')
    session.step = 'patch'
    patch = session.get_patch()
    added = [line for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++ ')]
    if (added != ['+' + marker] or patch.count('diff --git ') != 1
            or '+++ b/' + name + '\n' not in patch or 'No newline at end of file' in patch
            or session.receipts[-1]['stdout_sha256'] != sha256(patch.encode()).hexdigest()):
        raise RuntimeError('Isolated patch mismatch')
    return dict(slot=slot, preflight=checks, log_sha256_verified=True, isolated=True,
                state='running', isAlive=True, auto_clear_seconds=status['auto_clear_seconds'],
                image_match=True, scope_match=True, readback_sha256=sha256(expected.encode()).hexdigest(),
                patch_sha256=sha256(patch.encode()).hexdigest(), live=True)


def safe_error(error):
    for kind in (threading.BrokenBarrierError, PermissionError, TimeoutError,
                 RuntimeError, ValueError, AssertionError, KeyError, OSError):
        if isinstance(error, kind):
            return kind.__name__
    return 'Exception'


def run_wave(ctx, wave, cases):
    capacity = AUTH['rock_gate_capacity']
    assert wave in (0, 1) and len(cases) == capacity == 6
    assert cases == AUTH['gate_cases'][wave * capacity:(wave + 1) * capacity]
    slots = threading.BoundedSemaphore(capacity)
    ready, verified = threading.Barrier(capacity), threading.Barrier(capacity)

    def one(pair):
        slot, case = pair
        purpose = dict(stage='gate', wave=wave, slot=slot)
        session = None
        proof = {}
        try:
            job = ctx.output / f'gate-{slot:02d}'
            row = records(ctx, [case], job)[case]
            head = row.get('base_commit') or row['swe_instance']['base_commit']
            with ROCKContainerSession(ctx.rock, ctx.cfg['rock_images'][case], head, slots,
                                      auto_clear=4200, start_timeout=420, max_start_attempts=3,
                                      purpose=purpose) as session:
                session.start()
                session.step = 'ready_barrier'
                ready.wait(timeout=2400)
                proof = probe_slot(session, slot)
                proof.update(wave=wave, head_verified=True, ownership=True, git_baseline=True,
                             sid_sha256=sha256(session.sid.encode()).hexdigest())
                session.step = 'verified_barrier'
                verified.wait(timeout=300)
                session.step = 'final_liveness'
                session.verify_live(session.api.status(session.sid))
                proof.update(final_auto_clear_seconds=session.auto_clear_seconds,
                             disk_observed=session.disk_observed, disk_requested=AUTH['rock_spec']['disk'],
                             step='completed', error_type=None)
                session.step = 'release_barrier'
                verified.wait(timeout=300)
                session.step = 'cleanup'
            return proof
        except Exception as error:
            ready.abort()
            verified.abort()
            return dict(slot=slot, wave=wave, live=False, error_type=safe_error(error),
                        auto_clear_seconds=proof.get('auto_clear_seconds', session.auto_clear_seconds if session else None),
                        final_auto_clear_seconds=(session.auto_clear_seconds if session and session.step in
                                                  ('final_liveness', 'release_barrier', 'cleanup') else None),
                        disk_observed=session.disk_observed if session else None,
                        disk_requested=AUTH['rock_spec']['disk'],
                        step=session.step if session is not None else 'record')

    with ThreadPoolExecutor(max_workers=capacity) as pool:
        proofs = list(pool.map(one, enumerate(cases, wave * capacity)))
    # All context managers and threads have exited. Include every earlier retry.
    shutdown = check_shutdown(ctx.rock)
    with ctx.rock.lock:
        distinct = len(set(ctx.rock.created.values())) == len(ctx.rock.created)
    alive = sum(p['live'] for p in proofs)
    passed = (distinct and alive == capacity and shutdown['remaining_active_instances'] == 0
              and not ctx.ledger.export()['events'])
    return dict(wave=wave, status='passed' if passed else 'failed', simultaneous_verified=alive,
                distinct_ids=distinct, slots=proofs, model_calls=0, tokens=0, **shutdown)


def gate12(ctx, progress=None):
    capacity = AUTH['rock_gate_capacity']
    report = dict(status='failed', rock_capacity=capacity, waves=[], model_calls=0, tokens=0)
    cases = ctx.cfg['gate12_cases']
    assert cases == AUTH['gate_cases'] and not ctx.ledger.export()['events']
    for i in range(AUTH['rock_waves']):
        outcome = run_wave(ctx, i, cases[i * capacity:(i + 1) * capacity])
        report['waves'].append(outcome)
        if progress:
            progress(step=f"wave_{i}_" + outcome['status'], verified=outcome['simultaneous_verified'],
                     rock_attempts=outcome['experiments'], remaining=outcome['remaining_active_instances'])
        if not verified_waves(report['waves']):
            break
    report.update(check_shutdown(ctx.rock))
    assert not ctx.ledger.export()['events']
    if gate_passed(dict(report, status='passed')):
        report['status'] = 'passed'
    return report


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
                or not n <= wave['experiments'] - previous <= n * AUTH['rock_max_start_attempts']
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
        self.executor_tool = self.host.executor_tool
        self.close = self.host.close
        self.sessions = self.host.sessions
        self.rock_api, self.rock_slots = ctx.rock, slots
        self.episode_id = episode_id
        self.references = ctx.cfg['rock_images']
        self.ctx, self.job = ctx, job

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
                                    start_timeout=420, max_start_attempts=3,
                                    purpose=dict(stage='solver', slot=int(self.episode_id[2:])))

    def model_episode(self, co, image, head, problem, session_time=3300):
        key = uuid.uuid4().hex
        session = self.task_session(image, head)
        co.broker.bind_session(self.episode_id, session)
        self.sessions[key] = session
        try:
            result = co._actor('executor', {
                'domain': 'swe', '_host_episode_id': self.episode_id, 'task_session': key, 'wall_seconds': session_time,
                'public_instance': {'problem_statement': problem, 'bound_image': image},
            })
            if result['status'] != 'completed' or not isinstance(result['patch'], str):
                raise RuntimeError('SWE episode infrastructure failure')
            return result
        finally:
            try:
                session.close()
            finally:
                del self.sessions[key]

    def grader(self, image, instance, patch):
        from verse.runtime import swe_judge as judge
        nodes = instance['FAIL_TO_PASS'] + instance['PASS_TO_PASS']
        if not nodes:
            raise PermissionError('The official test denominator is empty')
        script = judge._build_eval_script(instance, nodes)
        with ROCKContainerSession(self.rock_api, image, instance['base_commit'], self.rock_slots,
                                  start_timeout=420, max_start_attempts=3, command_timeout=1800, scrub_git=False,
                                  purpose=dict(stage='grader', slot=int(self.episode_id[2:]))) as env:
            env.start()
            return env.official_grade(script, patch, instance['test_patch'])


def native_only(result):
    steps = result['steps']
    if not steps or steps[-1].get('kind') != 'submit' or result.get('turns', 0) >= 100:
        return False
    as_text = json.dumps(steps, ensure_ascii=False)
    return ('spam_abort' not in as_text and 'store_diff' not in as_text
            and any(step.get('commands') for step in steps))


def valid_grader_log(judge, instance, log):
    return ('>>>>> Start Test Output' in log and 'T2E_TEST_PATCH_FAILED' not in log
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
    row = dict(index=index, scored=False, normally_completed=False, passed=None)
    try:
        with ExitStack() as stack:
            row['step'] = 'workspace'
            routes, g, manifest = workspace(ctx.root, job)
            row['step'] = 'backend'
            backend = SWEProbeBackend(ctx, job, slots, episode_id)
            stack.callback(backend.close)
            co = Coordinator(job, broker, *routes['swe'], g, manifest, backend,
                             imo_s0=routes['imo_grading'], source_root=ctx.root,
                             native_actor=ctx.root / 'phase2b_rev8_resume/native_executor.py')
            stack.callback(co.close)
            # RoleRuntime names are global to the shared rootless engine.
            co.serial = index * 1000
            row['step'] = 'instance'
            instance = backend.instance(case)
            image = backend.task_image(case)
            if broker.halted():
                raise RuntimeError('Provider stopped')
            row['step'] = 'solver'
            answer = backend.model_episode(co, image, instance['base_commit'], instance['problem_statement'],
                                           session_time=3300)
            row['normally_completed'] = native_only(answer)
            if broker.halted():
                raise RuntimeError('Provider stopped before scoring')
            row['step'] = 'grader'
            log = backend.grader(image, instance, answer['patch'])
            path = job / f'grader-{index}.private.log'
            path.write_bytes(log.encode())
            row['grader_log_sha256'] = sha256(log.encode()).hexdigest()
            if (sha256(path.read_bytes()).hexdigest() != row['grader_log_sha256']
                    or not valid_grader_log(judge, instance, log)):
                raise RuntimeError('Invalid official log')
            row.update(passed=bool(judge._resolved_from_log(instance, log)), scored=True, step='completed')
    except Exception as error:
        row.update(error_type=safe_error(error), scored=False, passed=None)
    row['elapsed_seconds'] = round(time.monotonic() - started, 3)
    return row


def metrics(rows):
    complete = len(rows) == 3 and all(r['scored'] for r in rows)
    return {name: statistics.mean(row[key] for row in rows) if complete else None
            for name, key in [('pass_at_1', 'passed'), ('normal_completion_rate', 'normally_completed'),
                              ('mean_case_tokens', 'tokens'), ('mean_case_seconds', 'elapsed_seconds')]}


def source3(ctx):
    broker = ProbeBroker(ctx.ledger, stage=STAGE, model=MODEL, base_url=ctx.cfg['base_url'],
                         key=ctx.key, rawdir=ctx.output / 'provider-responses', approval=ctx.approval)
    capacity = AUTH['swe_source3_capacity']
    slots = threading.BoundedSemaphore(capacity)
    try:
        with ThreadPoolExecutor(max_workers=capacity) as pool:
            rows = list(pool.map(lambda pair: grade_one(ctx, broker, slots, pair), enumerate(ctx.cfg['swe_cases'])))
    finally:
        broker.finish()
    events = ctx.ledger.export()['events']
    for row in rows:
        episode = 's-' + str(row['index'])
        own = [e for e in events if e['episode_id'] == episode]
        row.update(calls=len(own), tokens=sum(e['used'] or 0 for e in own))
        row['confirmed_tokens'] = row['tokens']
        if not own or any(e['state'] != 'settled' for e in own):
            row.update(scored=False, passed=None)
    assert sum(r['calls'] for r in rows) == len(events)
    status = 'completed' if all(r['scored'] for r in rows) and not broker.halted() else 'incomplete'
    return dict(status=status, source_cases=rows, budget_stopped=broker.budget_stopped, **metrics(rows))


def execute_stages(ctx, progress):
    result = dict(status='not_run_gate12_failed', official_denominator=3, source_cases=[], **metrics([]))
    try:
        progress(step='rock_gate12')
        gate = gate12(ctx, progress)
        write(ctx.output / GATE, gate)
        if not gate_passed(gate) or ctx.ledger.export()['events']:
            raise RuntimeError('ROCK gate failed')
        result['status'] = 'incomplete'
        progress(step='swe_source3')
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
        write(ctx.output / SOURCE, dict(result, model=MODEL, backend='rock_sandbox', official_denominator=3,
                                        calls=len(events), tokens=summary['confirmed_tokens'],
                                        confirmed_tokens=summary['confirmed_tokens']))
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


def run(root, output, cfg, progress):
    from phase2b_rev8_resume.restore_imo_inputs import restore
    approval, plan = validate_inputs(root, cfg)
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
        secrets = receive(cfg, progress)
        ctx = SimpleNamespace(root=root, output=output, cfg=cfg, approval=approval, swe_plan=plan,
                              ledger=ledger, rock=RockAPI(secrets['rock'], cfg['rock_user_id'],
                                                           min_start_interval=AUTH['min_start_interval']),
                              key=secrets['bailian'])
        del secrets
        execute_stages(ctx, progress)
    finally:
        ledger.close_clean()
