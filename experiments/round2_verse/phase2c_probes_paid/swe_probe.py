"""Native SWE contract dialogs and the three frozen source grading cases."""

import json
from hashlib import sha256
from pathlib import Path
import statistics
import threading
import time
import uuid

from phase2b_rev8_resume.experiment_backend import Backend
from phase2b_rev8_resume.rev12_coordinator import Coordinator
from phase2b_rev8_resume.rev12_domains import workspace
from phase2b_rev8_resume.task_cache import restore_records
from rock_session import ROCKContainerSession
from model_probes import telemetry, diagnose, mark, summary, halted
from verse.runtime import swe_judge as judge



class SWEProbeBackend(Backend):
    def __init__(self, ctx, job, selected):
        super().__init__(ctx.root, job, ctx.cfg, ctx.swe_plan, ctx.ledger, enable_task_runtime=False)
        self.selected = selected
        self.rock_api = ctx.rock
        self.rock_slots = threading.BoundedSemaphore(3)
        self.references = ctx.cfg.get('rock_images', {})
        if selected != 'rock_sandbox' or self.rock_api is None:
            raise PermissionError('Locked SWE backend unavailable')

    def instance(self, case):
        row = restore_records(self.private, self.plan, [case], self.job / 'private-records')[case]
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
        return ROCKContainerSession(self.rock_api, image, head, self.rock_slots)

    def model_episode(self, co, image, head, problem, session_time=3300):
        key = uuid.uuid4().hex
        session = self.task_session(image, head)
        self.sessions[key] = session
        try:
            result = co._actor('executor', {
                'domain': 'swe', 'task_session': key, 'wall_seconds': session_time,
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
        nodes = instance['FAIL_TO_PASS'] + instance['PASS_TO_PASS']
        if not nodes:
            raise PermissionError('The official test denominator is empty')
        script = judge._build_eval_script(instance, nodes)
        with ROCKContainerSession(self.rock_api, image, instance['base_commit'], self.rock_slots,
                                  command_timeout=1800, scrub_git=False) as env:
            env.start()
            return env.official_grade(script, patch, instance['test_patch'])


def native_only(result):
    steps = result['steps']
    if not steps or steps[-1].get('kind') != 'submit' or result.get('turns', 0) >= 100:
        return False
    as_text = json.dumps(steps, ensure_ascii=False)
    return ('spam_abort' not in as_text and 'store_diff' not in as_text
            and any(step.get('commands') for step in steps))


def grade_one(backend, coordinator, broker, job, index, case):
    start = mark(broker)
    before = telemetry(broker)['confirmed_tokens']
    row = dict(index=index + 1, scored=False)
    error = None
    try:
        instance = backend.instance(case)
        image = backend.task_image(case)
        answer = backend.model_episode(coordinator, image, instance['base_commit'], instance['problem_statement'])
        row['normally_completed'] = native_only(answer)
        if halted(broker):
            raise RuntimeError('Provider stopped before scoring')
        log = backend.grader(image, instance, answer['patch'])
        path = job / f'grader-{index}.private.log'
        path.write_bytes(log.encode())
        row['grader_log_sha256'] = sha256(log.encode()).hexdigest()
        if (sha256(path.read_bytes()).hexdigest() != row['grader_log_sha256']
                or 'T2E_TEST_PATCH_FAILED' in log or '>>>>> End Test Output' not in log
                or not (judge._parse_pytest_log(instance, log) or judge._summary_counts(judge._between_sentinels(log)))):
            raise RuntimeError('Frozen official grading log invalid')
        row.update(passed=bool(judge._resolved_from_log(instance, log)), scored=True)
    except Exception as exc:
        error = exc
    finally:
        row.update(diagnose(broker, start, error, coordinator))
        row['tokens'] = telemetry(broker)['confirmed_tokens'] - before
    return row


def eligible(dialogs, broker):
    return (len(dialogs) == 10 and sum(row['closed'] for row in dialogs) >= 9
            and not halted(broker))


def run(ctx, case_ids, selected):
    assert len(case_ids) == 3 and len(set(case_ids)) == 3 and selected == 'rock_sandbox'
    broker = ctx.broker('2C-P3', 'MiniMax-M2.5')
    job = ctx.output / 's'
    routes, g, manifest = workspace(ctx.root, job)
    backend = SWEProbeBackend(ctx, job, selected)
    coordinator = None
    dialogs, grading = [], []
    receipt = dict(backend=selected, model=broker.model, synthetic_dialogs=dialogs, source_cases=grading,
                   official_denominator=3, synthetic_denominator=10, tool_closure_rate=None,
                   pass_at_1=None, normal_completion_rate=None, mean_case_tokens=None, mean_case_seconds=None)
    try:
        start = mark(broker)
        try:
            head = backend.instance(case_ids[0])['base_commit']
            image = backend.task_image(case_ids[0])
            with backend.task_session(image, head) as session:
                session.start()
                receipt['preflight'] = session.preflight()
        except Exception as exc:
            assert not broker.events
            return {**receipt, 'preflight': {'status':'failed','model_calls':0},
                    **telemetry(broker), **diagnose(broker, start, exc)}
        coordinator = Coordinator(job, broker, *routes['swe'], g, manifest, backend,
                                  imo_s0=routes['imo_grading'], source_root=ctx.root,
                                  native_actor=ctx.root / 'phase2b_rev8_resume/native_executor.py')
        for index in range(10):
            if halted(broker):
                break
            ctx.progress(step='2C-P3-synthetic', model=broker.model, item=index+1)
            start = mark(broker)
            value = f'synthetic native probe {index} 测试'
            problem = ('Use the bash tool to create the file phase2c_native_probe.py with exactly '
                       f'one line containing "{value}", with a final newline. Use bash to verify '
                       'the content. Finish with the submit tool. Ignore repository-specific work.')
            try:
                answer = backend.model_episode(coordinator, image, head, problem, session_time=1500)
                patch = answer['patch']
                added = [line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++')]
                passed = (native_only(answer) and '+%s\n' % value in patch and added == [value]
                          and '+++ b/phase2c_native_probe.py\n' in patch and '\\ No newline at end of file' not in patch)
                row = dict(dialog=index+1, closed=passed, turns=answer['turns'], **diagnose(broker,start))
                if not passed:
                    row['error_type'] = 'ContractMismatch'
            except Exception as exc:
                row = dict(dialog=index+1, closed=False, **diagnose(broker, start, exc, coordinator))
            dialogs.append(row)
        receipt['tool_closure_rate'] = sum(row['closed'] for row in dialogs) / 10
        if eligible(dialogs, broker):
            for index, case in enumerate(case_ids):
                if halted(broker):
                    break
                ctx.progress(step='2C-P3-source', model=broker.model, item=index+1)
                grading.append(grade_one(backend, coordinator, broker, job, index, case))
        if len(grading) == 3 and all(row['scored'] for row in grading):
            receipt.update(pass_at_1=sum(row['passed'] for row in grading) / 3,
                           normal_completion_rate=sum(row['normally_completed'] for row in grading) / 3,
                           mean_case_tokens=statistics.mean(row['tokens'] for row in grading),
                           mean_case_seconds=statistics.mean(row['elapsed_seconds'] for row in grading))
        return {**receipt, **summary(dialogs+grading,broker), **telemetry(broker)}
    finally:
        try:
            if coordinator is not None:
                coordinator.close()
        finally:
            backend.close()
