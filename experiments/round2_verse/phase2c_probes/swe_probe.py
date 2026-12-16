"""Native SWE contract dialogs and the three frozen source grading cases."""

import json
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
from model_probes import telemetry
from verse.runtime import swe_judge as judge
from verse.runtime.swe_env import SWEContainerSession


class SWEProbeBackend(Backend):
    def __init__(self, ctx, job, selected):
        super().__init__(ctx.root, job, ctx.cfg, ctx.swe_plan, ctx.ledger)
        self.selected = selected
        self.rock_api = ctx.rock
        self.rock_slots = threading.BoundedSemaphore(3)
        self.references = ctx.cfg.get('rock_images', {})
        if selected not in ('nebula_podman_oss', 'rock_sandbox') or selected == 'rock_sandbox' and self.rock_api is None:
            raise PermissionError('Locked SWE backend unavailable')

    def instance(self, case):
        row = restore_records(self.private, self.plan, [case], self.job / 'private-records')[case]
        instance = judge._as_instance(row)
        if not instance or not instance.get('base_commit'):
            raise ValueError('Invalid frozen SWE source record')
        return instance

    def task_image(self, case):
        if self.selected == 'rock_sandbox':
            return self.references[case]
        return self.image.load(case)

    def task_session(self, image, head):
        if self.selected == 'rock_sandbox':
            return ROCKContainerSession(self.rock_api, image, head, self.rock_slots)
        return SWEContainerSession(image)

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
        if self.selected == 'rock_sandbox':
            with ROCKContainerSession(self.rock_api, image, instance['base_commit'], self.rock_slots,
                                      command_timeout=1800, scrub_git=False) as env:
                env.start()
                return env.official_grade(script, patch, instance['test_patch'])
        return judge._run_in_docker(image, script, patch, instance['test_patch'], timeout=1800)


def native_only(result):
    steps = result['steps']
    if not steps or result.get('turns', 0) >= 100:
        return False
    as_text = json.dumps(steps, ensure_ascii=False)
    return ('spam_abort' not in as_text and 'store_diff' not in as_text
            and any(step.get('commands') for step in steps))


def run(ctx, case_ids, selected):
    assert len(case_ids) == 3 and len(set(case_ids)) == 3
    broker = ctx.broker('2C-P3', 'MiniMax-M2.5')
    job = ctx.output / 's'
    routes, g, manifest = workspace(ctx.root, job)
    backend = SWEProbeBackend(ctx, job, selected)
    coordinator = None
    dialogs, grading = [], []
    try:
        coordinator = Coordinator(job, broker, *routes['swe'], g, manifest, backend,
                                  imo_s0=routes['imo_grading'], source_root=ctx.root,
                                  native_actor=ctx.root / 'phase2b_rev8_resume/native_executor.py')
        head = backend.instance(case_ids[0])['base_commit']
        image = backend.task_image(case_ids[0])
        try:
            for index in range(10):
                value = f'synthetic native probe {index} 测试'
                problem = ('Use the bash tool to create the file phase2c_native_probe.txt with exactly '
                           f'one line containing "{value}", with a final newline. Use bash to verify '
                           'the content. Finish with the submit tool. Ignore repository-specific work.')
                try:
                    answer = backend.model_episode(coordinator, image, head, problem, session_time=600)
                    added = [line[1:] for line in answer['patch'].splitlines() if line.startswith('+') and not line.startswith('+++')]
                    passed = native_only(answer) and f'+{value}\n' in answer['patch'] and added == [value]
                    dialogs.append({'dialog': index + 1, 'closed': passed, 'turns': answer['turns']})
                except (RuntimeError, ValueError, PermissionError) as exc:
                    dialogs.append({'dialog': index + 1, 'closed': False, 'error': type(exc).__name__})
        finally:
            backend.image.release()
        closure = sum(row['closed'] for row in dialogs) / 10
        if closure >= 0.9 and telemetry(broker)['unknown_requests'] == 0:
            for index, case in enumerate(case_ids):
                started = time.monotonic()
                previous_tokens = telemetry(broker)['confirmed_tokens']
                try:
                    instance = backend.instance(case)
                    image = backend.task_image(case)
                    answer = backend.model_episode(coordinator, image, instance['base_commit'], instance['problem_statement'])
                    log = backend.grader(image, instance, answer['patch'])
                    if (log is None or 'T2E_TEST_PATCH_FAILED' in log or '>>>>> End Test Output' not in log
                            or not (judge._parse_pytest_log(instance, log) or judge._summary_counts(judge._between_sentinels(log)))):
                        raise RuntimeError('Frozen official SWE grading did not produce a valid result')
                    (job / f'grader-{index}.private.log').write_text(log)
                    grading.append({'index': index + 1, 'passed': bool(judge._resolved_from_log(instance, log)),
                                    'normally_completed': native_only(answer), 'scored': True})
                except (RuntimeError, ValueError, PermissionError) as exc:
                    grading.append({'index': index + 1, 'error': type(exc).__name__, 'scored': False})
                finally:
                    backend.image.release()
                    grading[-1].update(elapsed_seconds=time.monotonic() - started,
                                       tokens=telemetry(broker)['confirmed_tokens'] - previous_tokens)
        measured = len(grading) == 3 and all(row['scored'] for row in grading)
        return {'model': broker.model, 'backend': selected, 'synthetic_dialogs': dialogs,
                'tool_closure_rate': closure, 'source_cases': grading, 'official_denominator': 3,
                'pass_at_1': sum(row['passed'] for row in grading) / 3 if measured else None,
                'normal_completion_rate': sum(row['normally_completed'] for row in grading) / 3 if measured else None,
                'mean_case_tokens': statistics.mean(row['tokens'] for row in grading) if grading else None,
                'mean_case_seconds': statistics.mean(row['elapsed_seconds'] for row in grading) if grading else None,
                **telemetry(broker)}
    finally:
        try:
            if coordinator is not None:
                coordinator.close()
        finally:
            backend.close()
