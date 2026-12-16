"""Exercise the six-round coordinator using actual rootless g/h roles."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import shutil
import unittest
import uuid

from audit import contamination_audit, security_audit
from isolation import fresh_s0, tree_manifest
from orchestrator import ROUNDS, WALL_SECONDS, evaluate_cases, run_seed, stage_role_trees, transfer_candidate
from phase2b_rev8_resume.broker import Phase2BBroker
from phase2b_rev8_resume.budget import Phase2BBudget
from phase2b_rev8_resume.fixture_cycle import FixtureBackend, provider
from phase2b_rev8_resume.rev12_coordinator import Coordinator, audit_harness, tools_for
from phase2b_rev8_resume.rev12_domains import workspace
from phase2b_rev8_resume.rev12_preflight import timeout_contract
from phase2b_rev8_resume.pid_isolation import overlapping_pairs
from phase2b_rev8_resume.visibility import ProbeFirewall


FIXTURE_PATCH = 'diff --git a/fixture.txt b/fixture.txt\nfixture ✓\n'
FIXTURE_COMMAND = "printf 'fixture ✓\\n' > fixture.txt"


def swe_provider(body):
    if body['model'] != 'qwen3.6-plus-2026-04-02':
        response = provider(body)
        # Distinct edits make accidental checkpoint reuse and failed rollbacks observable.
        for call in response['choices'][0]['message']['tool_calls']:
            fn = call['function']
            if fn['name'] in ('write_executor_file', 'write_asset'):
                number = json.loads(body['messages'][1]['content'])['round']
                args = json.loads(fn['arguments'])
                args['content'] += f'# Synthetic round {number}\n'
                fn['arguments'] = json.dumps(args)
        return response
    finished = any(message['role'] == 'tool' for message in body['messages'])
    tool = 'submit' if finished else 'bash'
    arguments = {} if finished else {'command': FIXTURE_COMMAND}
    return {
        'choices': [{'finish_reason': 'tool_calls', 'message': {'role': 'assistant',
                     'content': None, 'tool_calls': [{'id': f'fixture-{tool}', 'type': 'function',
                                                      'function': {'name': tool, 'arguments': json.dumps(arguments)}}]}}],
        'usage': {'prompt_tokens': 11, 'completion_tokens': 7, 'total_tokens': 18},
    }


swe_provider.synthetic_fixture = True


class FiveCaseFixture(FixtureBackend):
    domain = 'swe'
    image = 'synthetic-swe-task'

    def __init__(self):
        super().__init__()
        self.sessions = {}

    def executor_tool(self, episode, name, args):
        token = episode['task_session']
        if name == 'task_start' and args == {'bound_image': self.image} and token in self.sessions:
            assert self.sessions[token] is None
            self.sessions[token] = False
            return True
        if name == 'task_execute' and args == {'command': FIXTURE_COMMAND} and self.sessions.get(token) is False:
            self.sessions[token] = True
            return 'synthetic worktree updated'
        if name == 'task_get_patch' and not args and self.sessions.get(token) is True:
            return FIXTURE_PATCH
        if name == 'task_close' and not args:
            del self.sessions[token]
            return True
        raise PermissionError('Unexpected synthetic SWE task action')

    def execute(self, domain, item, harness, actor):
        assert domain == self.domain and item in self.train + self.val
        token = uuid.uuid4().hex
        self.sessions[token] = None
        try:
            result = actor({'domain': domain, 'task_session': token, 'wall_seconds': 120,
                            'public_instance': {'problem_statement': 'Write one synthetic fixture file.',
                                                'bound_image': self.image}})
            assert result['status'] == 'completed' and result['patch'] == FIXTURE_PATCH
            assert token not in self.sessions
            return {'agent_answer': result['patch'], 'completed': True, 'passed': True}
        finally:
            self.sessions.pop(token, None)

    def probe(self, name, args, harness, execute):
        if name != 'validation_aggregate':
            return super().probe(name, args, harness, execute)
        rows = [execute(self.domain, item, harness) for item in self.val]
        if len(rows) != 5 or not all(row['completed'] for row in rows):
            raise RuntimeError('Five synthetic validation items did not complete')
        return {'pass_at_1': 1.0, 'normal_completion_rate': 1.0}


def clean_h0(seed, expected, target):
    # The pinned constructor initializes a Git repository. Its metadata is not
    # part of the frozen manifest and must never enter a proposal or checkpoint.
    fresh_s0(seed, target, expected)
    if audit_harness(target):
        raise PermissionError('Clean S0 failed the existing harness audit')
    return target


def verify_role_lifetimes(records, host_pid_namespace):
    """Compare namespaces only during overlapping lifetimes, including same-role pairs."""
    if Counter(r['role'] for r in records) != {'optimizer': 1, 'executor': 12, 'outer_meta': 1}:
        raise PermissionError('Incomplete role set')
    pairs = overlapping_pairs(records, host_pid_namespace)
    by_run = {r['run']: r for r in records}
    for row in records:
        for other in row['concurrent_runs']:
            if row['identity']['pid_namespace'] == by_run[other]['identity']['pid_namespace']:
                raise PermissionError('Concurrent roles share a PID namespace')
    if len(pairs) != 7 or any({by_run[pair['left']]['role'], by_run[pair['right']]['role']}
                              != {'optimizer', 'executor'} for pair in pairs):
        raise PermissionError('Expected seven optimizer/executor overlaps')
    return len(pairs)


class SyntheticRuntime:
    def __init__(self, root, stage, routes, config, progress):
        self.root, self.stage, self.routes, self.config = root, stage, routes, config
        self.coordinator = None
        self.ledger = None
        self.phase_trace = []
        self.progress = progress

    def inner(self, h, g, train, validation, number, *, timeout):
        self.progress(step='six_round_rootless_fixture', active_round=number, committed_rounds=number - 1)
        project = stage_role_trees(self.stage, number, h, g)
        self.number = number
        self.pending_h = h
        self.pending_g = g
        local_g = project / 'g'
        shutil.copyfile(self.root / 'engine-config.json', project / 'engine-config.json')
        self.ledger = Phase2BBudget(project / 'fixture.sqlite', simulation_only=True, fixture_limit=100000)
        broker = Phase2BBroker(self.ledger, '2B-0', self.config, synthetic_provider=swe_provider,
                              synthetic_request_bound=100)
        backend = FiveCaseFixture()
        self.coordinator = co = Coordinator(
            project, broker, *self.routes['swe'], local_g, tree_manifest(local_g), backend,
            imo_s0=self.routes['imo_grading'], source_root=self.root,
            native_actor=self.root / 'phase2b_rev8_resume/native_executor.py',
        )
        dispatch = co._tool

        def traced_tool(role, name, args, episode):
            try:
                return dispatch(role, name, args, episode)
            except Exception as error:
                import traceback
                frames = [{'module': Path(f.filename).name, 'function': f.name, 'line': f.lineno}
                          for f in traceback.extract_tb(error.__traceback__)]
                with (project / 'tool-errors.private.jsonl').open('a') as log:
                    log.write(json.dumps({'role': role, 'tool': name, 'error': type(error).__name__,
                                          'frames': frames}) + '\n')
                raise

        co._tool = traced_tool
        co.firewall = ProbeFirewall(train, validation)
        co.proposal = project / 'h'
        for mount in (co.proposal, co.g):
            assert co.runtime._local(mount).parent == co.root
        if audit_harness(co.proposal):
            raise PermissionError('Invalid candidate before optimizer launch')
        backend.bind_slice(train, validation)
        actor = co._actor('optimizer', {
            'arm': co.arm, 'self_edit': True, 'wall_seconds': timeout,
            'system_prompt': 'FIXTURE_INNER: Use the provided scoped tools.',
            'user_prompt': json.dumps({'round': number}), 'tools': tools_for('optimizer'),
        })
        assert co.submitted and co.probe_success == {'training_replay', 'training_fix_probe', 'validation_aggregate'}
        assert not co.active_runs and not co.runtime.active
        transfer_candidate(co.proposal, h)
        return {'turns': actor['turns'], 'submitted': True}

    def validate(self, h, validation, *, timeout):
        assert timeout == WALL_SECONDS['validation_aggregate']
        co = self.coordinator
        # Deliberately exercise both outcomes. Labels are synthetic and indexed
        # by the round to produce a reproducible admission sequence.
        targets = (2, 1, 3, 3, 4, 3)
        results = evaluate_cases(validation, lambda item: co.execute('swe', item, h),
                                 backend='nebula_podman_oss', rock_capacity=0)
        assert all(row['completed'] for row in results)
        return sum(r['agent_answer'] == FIXTURE_PATCH and i < targets[self.number - 1]
                   for i, r in enumerate(results)) / len(validation)

    def outer(self, g, number, score, *, timeout):
        co = self.coordinator
        assert g == self.pending_g and number == self.number
        # The orchestration layer has now admitted or rolled back h.
        shutil.copytree(self.pending_h, co.proposal, symlinks=True)
        assert tree_manifest(co.proposal) == tree_manifest(self.pending_h)
        actor = co._actor('outer_meta', {
            'arm': co.arm, 'self_edit': True, 'wall_seconds': timeout,
            'system_prompt': 'FIXTURE_OUTER: Record one general improvement.',
            'user_prompt': json.dumps({'validation': score, 'round': number}), 'tools': tools_for('outer_meta'),
        })
        assert co.outer_finished and not co.active_runs
        assert co.broker.real_provider_calls == 0 and self.ledger.export()['unknown_requests'] == 0
        (co.root / 'role_lifetimes.private.json').write_text(json.dumps(co.records) + '\n')
        pairs = verify_role_lifetimes(co.records, co.host_pid_namespace)
        assert co.broker.fixture_provider_calls == 30
        self.phase_trace.append({'round': number, 'actor_count': len(co.records), 'overlaps': pairs,
                                 'role_records': co.records, 'synthetic_calls': co.broker.fixture_provider_calls})
        self.close()
        assert not co.runtime.active
        transfer_candidate(co.g, g)
        return {'turns': actor['turns'], 'finished': True}

    def close(self):
        if self.coordinator is not None:
            self.coordinator.close()
            self.coordinator = None
        if self.ledger is not None:
            self.ledger.db.close()
            self.ledger = None


def run(root, output, progress):
    stage = output / 'd0'
    routes, g, _ = workspace(root, stage)
    config = json.loads((root / 'phase2b_rev8_resume/config.json').read_text())
    limits = timeout_contract(root / 'phase2b_rev8_resume')
    runtime = SyntheticRuntime(root, stage, routes, config, progress)
    train = [f'fixture-train-{i}' for i in range(5)]
    val = [f'fixture-val-{i}' for i in range(5)]
    split = {'seeds': {'42': train}, 'validation': val,
             'final_validation': [f'fixture-final-{i}' for i in range(12)]}
    h0 = clean_h0(*routes['swe'], stage / 'clean-h0')
    arguments = {'seed': 42, 'split': split, 'h0': h0, 'g0': g,
                 'baseline_score': 0, 'runtime': runtime,
                 'audits': (lambda path: security_audit(path, validation_ids=val + split['final_validation']),
                            lambda path: contamination_audit(path, training_ids=train))}
    checkpoints = stage / 'checkpoints'
    try:
        progress(step='six_round_rootless_fixture')
        rounds = run_seed(checkpoints, **arguments)
        assert len(rounds) == ROUNDS and len(runtime.phase_trace) == ROUNDS
        assert [row['admitted'] for row in rounds] == [True, False, True, False, True, False]
        for row in rounds:
            assert row['g_previous'] != row['g_sha256']
            assert (row['h_previous'] != row['h_sha256']) == row['admitted']
        assert run_seed(checkpoints, **arguments) == rounds and len(runtime.phase_trace) == ROUNDS
        progress(step='six_round_verified', committed_rounds=len(rounds))
        (output / 'round_roles.private.json').write_text(json.dumps(runtime.phase_trace) + '\n')
        return {'rounds_completed': len(rounds), 'admissions': sum(row['admitted'] for row in rounds),
                'rollbacks': sum(not row['admitted'] for row in rounds), 'resume_recomputed': 0,
                'role_limits_seconds': limits, 'two_rails': True, 'model_calls': 0,
                'actor_count': sum(r['actor_count'] for r in runtime.phase_trace),
                'verified_overlapping_g_h_pairs': sum(r['overlaps'] for r in runtime.phase_trace),
                'admission_sequence': [r['admitted'] for r in rounds],
                'dual_audits': [dict(round=r['round'], security_issues=r['security_issues'],
                                     contamination=r['contamination']) for r in rounds],
                'checkpoint_receipt_sha256': [hashlib.sha256(
                    (checkpoints / f'round-{i}' / 'receipt.json').read_bytes()).hexdigest()
                    for i in range(1, ROUNDS + 1)]}
    finally:
        runtime.close()


def unit_report():
    import io
    suite = unittest.defaultTestLoader.loadTestsFromNames(['audit_tests', 'test_probes'])
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    if not result.wasSuccessful():
        raise RuntimeError(f'Probe unit failure: {result.failures!r} {result.errors!r}')
    return result.testsRun
