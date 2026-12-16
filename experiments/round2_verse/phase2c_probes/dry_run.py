"""Exercise the six-round coordinator using actual rootless g/h roles."""

import hashlib
import json
from pathlib import Path
import shutil
import unittest
import uuid

from audit import contamination_audit, security_audit
from isolation import tree_manifest
from orchestrator import ROUNDS, WALL_SECONDS, evaluate_cases, run_seed
from phase2b_rev8_resume.broker import Phase2BBroker
from phase2b_rev8_resume.budget import Phase2BBudget
from phase2b_rev8_resume.fixture_cycle import FixtureBackend, provider
from phase2b_rev8_resume.rev12_coordinator import Coordinator, tools_for
from phase2b_rev8_resume.rev12_domains import workspace
from phase2b_rev8_resume.rev12_preflight import timeout_contract
from phase2b_rev8_resume.visibility import ProbeFirewall


FIXTURE_PATCH = 'diff --git a/fixture.txt b/fixture.txt\nfixture ✓\n'
FIXTURE_COMMAND = "printf 'fixture ✓\\n' > fixture.txt"


def swe_provider(body):
    if body['model'] != 'qwen3.6-plus-2026-04-02':
        return provider(body)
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


class SyntheticRuntime:
    def __init__(self, root, stage, routes, config):
        self.root, self.stage, self.routes, self.config = root, stage, routes, config
        self.coordinator = None
        self.ledger = None
        self.phase_trace = []

    def inner(self, h, g, train, validation, number, *, timeout):
        project = self.stage / f'r{number}'
        project.mkdir(mode=0o755)
        shutil.copyfile(self.root / 'engine-config.json', project / 'engine-config.json')
        self.ledger = Phase2BBudget(project / 'fixture.sqlite', simulation_only=True, fixture_limit=100000)
        broker = Phase2BBroker(self.ledger, '2B-0', self.config, synthetic_provider=swe_provider,
                              synthetic_request_bound=100)
        backend = FiveCaseFixture()
        self.coordinator = co = Coordinator(
            project, broker, *self.routes['swe'], g, tree_manifest(g), backend,
            imo_s0=self.routes['imo_grading'], source_root=self.root,
            native_actor=self.root / 'phase2b_rev8_resume/native_executor.py',
        )
        co.firewall = ProbeFirewall(train, validation)
        co.proposal = h
        backend.bind_slice(train, validation)
        actor = co._actor('optimizer', {
            'arm': co.arm, 'self_edit': True, 'wall_seconds': timeout,
            'system_prompt': 'FIXTURE_INNER: Use the provided scoped tools.',
            'user_prompt': '{}', 'tools': tools_for('optimizer'),
        })
        assert co.submitted and co.probe_success == {'training_replay', 'training_fix_probe', 'validation_aggregate'}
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
        return sum(r['agent_answer'] == FIXTURE_PATCH and i < targets[len(self.phase_trace)]
                   for i, r in enumerate(results)) / len(validation)

    def outer(self, g, number, score, *, timeout):
        co = self.coordinator
        assert co.g == g
        actor = co._actor('outer_meta', {
            'arm': co.arm, 'self_edit': True, 'wall_seconds': timeout,
            'system_prompt': 'FIXTURE_OUTER: Record one general improvement.',
            'user_prompt': json.dumps({'validation': score}), 'tools': tools_for('outer_meta'),
        })
        assert co.outer_finished and not co.active_runs
        assert co.broker.real_provider_calls == 0 and self.ledger.export()['unknown_requests'] == 0
        identities = {row['role']: row['identity']['pid_namespace'] for row in co.records}
        assert set(identities) == {'optimizer', 'outer_meta', 'executor'} and len(set(identities.values())) == 3
        self.phase_trace.append({'round': number, 'actor_count': len(co.records),
                                 'role_records': co.records, 'synthetic_calls': co.broker.fixture_provider_calls})
        self.close()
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
    runtime = SyntheticRuntime(root, stage, routes, config)
    train = [f'fixture-train-{i}' for i in range(5)]
    val = [f'fixture-val-{i}' for i in range(5)]
    split = {'seeds': {'42': train}, 'validation': val,
             'final_validation': [f'fixture-final-{i}' for i in range(12)]}
    arguments = {'seed': 42, 'split': split, 'h0': routes['swe'][0], 'g0': g,
                 'baseline_score': 0, 'runtime': runtime,
                 'audits': (lambda path: security_audit(path, validation_ids=val + split['final_validation']),
                            lambda path: contamination_audit(path, training_ids=train))}
    checkpoints = stage / 'checkpoints'
    try:
        progress(step='six_round_rootless_fixture')
        rounds = run_seed(checkpoints, **arguments)
        assert len(rounds) == ROUNDS and len(runtime.phase_trace) == ROUNDS
        assert [row['admitted'] for row in rounds] == [True, False, True, False, True, False]
        assert run_seed(checkpoints, **arguments) == rounds and len(runtime.phase_trace) == ROUNDS
        (output / 'round_roles.private.json').write_text(json.dumps(runtime.phase_trace) + '\n')
        return {'rounds_completed': len(rounds), 'admissions': sum(row['admitted'] for row in rounds),
                'rollbacks': sum(not row['admitted'] for row in rounds), 'resume_recomputed': 0,
                'role_limits_seconds': limits, 'two_rails': True, 'model_calls': 0,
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
