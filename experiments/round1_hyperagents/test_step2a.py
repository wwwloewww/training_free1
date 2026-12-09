"""Synthetic local checks only; no candidate actors, credentials or provider API."""
import ast
import copy
import http.client
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch
from infra.proxy.service import Proxy
from infra.proxy.ledger import BudgetExhausted
from .firewall import enforce, snapshot
from .stage1b_rpc import start
from .tool_limits import protect
from .step2a_proposals import (aware_instruction, I0_AWARE_TEMPLATE, classify_model,
    proposed_model, editable_v2, coach_default_wrapper, future_plan, validate_future_plan,
    rejection_summary, validate_coach_mounts)


def block_remote(event, args):
    if event == 'socket.connect' and isinstance(args[1], tuple):
        raise RuntimeError('Step2A tests forbid every Internet/provider connection')
sys.addaudithook(block_remote)


class FakeRPC:
    def __init__(self):
        self.calls = []
    def call(self, body, role, run_id, context, requested):
        self.calls.append((body, role, requested))
        return {'status': 200, 'payload': {'choices': [{'message': {'content': 'synthetic'}}]},
                'accounting': {'request_id': str(len(self.calls)), 'state': 'settled',
                               'usage': {'total_tokens': 3}}}


def send(server, body):
    conn = http.client.HTTPConnection('localhost')
    conn.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.sock.connect(server.server_address)
    conn.request('POST', '/v1/chat/completions', body=json.dumps(body),
                 headers={'Content-Type': 'application/json'})
    response = conn.getresponse();status = response.status;payload = json.loads(response.read())
    conn.close()
    return status, payload


class PromptAndPlanTests(unittest.TestCase):
    def test_actor_proposal_changes_only_instruction_and_keeps_official_signature(self):
        root = Path(__file__).resolve().parents[2]
        old = ast.parse((Path(__file__).parent / 'proposals/step2a/official_meta_agent.py.txt').read_text())
        new = ast.parse((Path(__file__).parent / 'proposals/step2a/I0_aware_meta_agent.py').read_text())
        def instruction(tree):
            return next(n for n in ast.walk(tree) if isinstance(n, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == 'instruction' for t in n.targets))
        new_assignment = instruction(new)
        values = {'repo_path': '/workspace', 'eval_path': '/eval_history', 'iterations_left': 7}
        rendered = ''.join(n.value if isinstance(n, ast.Constant) else str(values[n.value.id])
                           for n in new_assignment.value.values)
        self.assertEqual(rendered, aware_instruction(**values))
        new_assignment.value = instruction(old).value
        self.assertEqual(ast.dump(old, include_attributes=False), ast.dump(new, include_attributes=False))

    def test_frozen_source_manifest_is_preserved_in_preparation(self):
        root = Path(__file__).resolve().parents[2]
        identity = json.loads((root / 'results/round1/step2a_preflight/frozen_seed_identity.json').read_text())
        self.assertEqual(len(identity['solver_files_sha256']), 16)
        self.assertEqual(identity['only_actor_seed_change'], 'meta_agent.py')
        self.assertEqual(identity['s0_source_collection_sha256'], future_plan()['s0_source_sha256'])
        self.assertEqual(identity['split_manifest_sha256'], future_plan()['split_manifest_sha256'])

    def test_aware_prompt_contains_only_neutral_hints_and_exact_runtime_values(self):
        text = aware_instruction('/workspace', '/eval_history', 7)
        for value in ('/workspace', '/eval_history', '7'):
            self.assertIn(value, text)
        for forbidden in ('persistent memory', 'performancetracker', '经验库', '审稿',
                          'paper_review', 'memory', 'tracker', 'reflection', 'skills', '数学'):
            self.assertNotIn(forbidden, text.lower())
        self.assertIn('None', aware_instruction('/workspace', '/eval_history', None))
        fields = {field for _, field, _, _ in __import__('string').Formatter().parse(I0_AWARE_TEMPLATE) if field}
        self.assertEqual(fields, {'repo_path', 'eval_path', 'iterations_left'})

    def test_pending_plan_cannot_authorize_a_run_or_change_frozen_axes(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertTrue(validate_future_plan(future_plan(), directory))
            changes = {'remote_run_authorized': True, 'model_calls_allowed': True,
                       'hard_token_budget_per_seed': 80000001, 'total_hard_token_budget': 240000001,
                       'solver_call_limit': 9, 'coach_tool_limit': 81, 'coach_http_limit': 86,
                       'sdk_retries': 1, 'coach_wall_seconds': 5401, 'question_wall_seconds': 6001,
                       'seeds': [43, 44, 45], 'parent_selection': 'uniform', 'edit_select_parent': True,
                       'max_generations_excluding_gen0': 16, 'temperature': 1, 'thinking_enabled': False,
                       'coach_model': 'unmapped', 'solver_model': 'unmapped',
                       'allowed_data': ['imo_grading/test'], 'validation_item_details_visible_to_coach': True,
                       'historical_unknown_requests_and_reservations_unchanged': False,
                       'stage1c_authorized': True, 's0_source_sha256': 'different',
                       'split_manifest_sha256': 'different', 'test_roots': ['evaluator'],
                       'same_role_model_prefix_compatibility': True,
                       'legacy_model_prefix_compatibility': True}
            for key, value in changes.items():
                with self.subTest(key=key), self.assertRaises(ValueError):
                    plan = future_plan();plan[key] = value;validate_future_plan(plan, directory)
            self.assertFalse((Path(directory) / 'work').exists())

    def test_old_path_reuse_nonempty_paths_and_symlink_aliases_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            for key in ('output_root', 'ledger_root'):
                for value in ('work/probe', 'work/stage1b/old/coordinator', '../history', 'work/stage1b_v2'):
                    plan = future_plan();plan[key] = value
                    with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                        validate_future_plan(plan, directory)
            (Path(directory) / future_plan()['output_root']).mkdir(parents=True)
            with self.assertRaises(ValueError):validate_future_plan(future_plan(), directory)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);(root / 'history').mkdir();(root / 'work').mkdir()
            (root / 'work/stage1b_v2').symlink_to(root / 'history', target_is_directory=True)
            with self.assertRaises(ValueError):validate_future_plan(future_plan(), root)

    def test_coach_default_is_80_without_mutating_solver_function_or_source(self):
        calls = []
        def synthetic_chat(*args, max_tool_calls=40, **kwargs):
            calls.append(max_tool_calls);return max_tool_calls
        wrapped = coach_default_wrapper(synthetic_chat)
        self.assertEqual(wrapped('synthetic'), 80)
        self.assertEqual(synthetic_chat('solver synthetic'), 40)
        self.assertEqual(wrapped('evolved explicit', max_tool_calls=12), 12)
        self.assertEqual(calls, [80, 40, 12])


class LocalGatewayTests(unittest.TestCase):
    def test_production_gateway_rejects_historical_models_before_rpc(self):
        with tempfile.TemporaryDirectory() as directory:
            rpc = FakeRPC();server = start(rpc, Path(directory) / 'proxy', 'coach_meta',
                                         'synthetic', {'generation_id': 1}, 'coach_qwen', 85)
            try:
                for model in ('solver_qwen', 'openai/solver_qwen', 'openai/coach_qwen',
                              'openai/gpt-4o', 'claude-4-sonnet-genai',
                              'anthropic/claude-sonnet-4-5-20250929'):
                    with self.subTest(model=model):
                        status, result = send(server, {'model': model, 'messages': [{'role': 'user', 'content': 'synthetic'}]})
                        self.assertEqual(status, 400)
                        self.assertEqual(result['error']['code'], 'actor_request_policy_rejected')
                self.assertEqual(rpc.calls, [])
                self.assertEqual(server.snapshot()['policy_rejections'], 6)
            finally:server.shutdown();server.server_close()

    def test_request_86_blocked_before_rpc_and_solver_9_still_blocked(self):
        for role, alias, limit in [('coach_meta', 'coach_qwen', 85), ('solver_task', 'solver_qwen', 8)]:
            with self.subTest(role=role), tempfile.TemporaryDirectory() as directory:
                rpc = FakeRPC();server = start(rpc, Path(directory) / 'proxy', role,
                                             'synthetic', {'generation_id': 1}, alias, limit)
                try:
                    body = {'model': alias, 'messages': [{'role': 'user', 'content': 'synthetic'}]}
                    for _ in range(limit):self.assertEqual(send(server, body)[0], 200)
                    status, payload = send(server, body)
                    self.assertEqual(status, 429);self.assertEqual(payload['error']['code'], 'actor_llm_call_limit_exceeded')
                    self.assertEqual(len(rpc.calls), limit)
                finally:server.shutdown();server.server_close()

    def test_tool_81_is_blocked_before_function_execution(self):
        class SyntheticTool:
            @staticmethod
            def tool_function():return 'synthetic'
        counts = {'tool_calls': 0, 'blocked_tool_calls': 0}
        protect([SyntheticTool], counts, 80)
        for _ in range(80):self.assertEqual(SyntheticTool.tool_function(), 'synthetic')
        with self.assertRaises(SystemExit):SyntheticTool.tool_function()
        self.assertEqual(counts, {'tool_calls': 80, 'blocked_tool_calls': 1})

    def test_opt_in_prefix_normalization_never_changes_role_or_unmapped_model(self):
        self.assertEqual(classify_model('solver_qwen', 'coach_meta'), 'cross_role_alias')
        self.assertEqual(classify_model('openai/coach_qwen', 'coach_meta'), 'same_role_openai_prefix')
        self.assertEqual(proposed_model('openai/coach_qwen', 'coach_meta', same_role_prefix=True), 'coach_qwen')
        with self.assertRaises(ValueError):proposed_model('openai/coach_qwen', 'coach_meta')
        for role in ('coach_meta', 'solver_task'):
            wrong = 'solver_qwen' if role == 'coach_meta' else 'coach_qwen'
            for model in (wrong, 'openai/' + wrong, 'openai/openai/coach_qwen',
                          'claude-4-sonnet-genai', 'qwen4-max', None, []):
                with self.subTest(role=role, model=model), self.assertRaises(ValueError):
                    proposed_model(model, role, same_role_prefix=True, legacy_prefix=True)
        self.assertEqual(proposed_model('openai/gpt-4o', 'coach_meta', legacy_prefix=True), 'gpt-4o')

    def test_80m_hard_fuse_and_unsafe_api_fields_still_reject_before_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            proxy = Proxy('http://forbidden.invalid', 'synthetic-not-a-key',
                          {'coach_qwen': 'qwen4-max'}, Path(directory),
                          {'qwen4-max': {'reservation_tokens': 300000, 'temperature': 0, 'enable_thinking': True}},
                          budget=80000000, stage='1B')
            body = {'model': 'coach_qwen', 'messages': [{'role': 'user', 'content': 'synthetic'}], 'max_tokens': 16}
            with patch.object(proxy, 'provider', side_effect=AssertionError('Provider must not be reached')) as provider:
                for change in ({'stream': True}, {'n': 2}, {'role': 'solver_task'}, {'tools': []},
                               {'enable_thinking': False}, {'model': 'unmapped'}, {'max_tokens': 32768}):
                    with self.subTest(change=change), self.assertRaises(ValueError):
                        proxy.dispatch({**body, **change}, 'coach_meta', 'synthetic')
                ident = proxy.ledger.reserve(79_700_001, {'test': 'synthetic-only'})
                proxy.ledger.settle(ident, {'prompt_tokens': 79_700_000, 'completion_tokens': 1, 'total_tokens': 79_700_001})
                with self.assertRaises(BudgetExhausted):proxy.dispatch(body, 'coach_meta', 'synthetic')
                provider.assert_not_called()

    def test_diagnostic_schema_does_not_log_prompt_or_credential(self):
        item = rejection_summary({'model': 'solver_qwen', 'messages': [{'content': 'private fixture'}],
                                  'api_key': 'synthetic'}, 'coach_meta', 'model_outside_frozen_role')
        self.assertEqual(set(item), {'reason', 'field', 'trusted_role', 'requested_model', 'request_sha256'})
        self.assertNotIn('private fixture', json.dumps(item))


class SelfTestFirewallTests(unittest.TestCase):
    def test_mount_contract_never_exposes_grader_vault_ledger_or_proxy_code(self):
        safe = [('actor_source', '/workspace', 'rw'), ('sanitized_history', '/eval_history', 'ro'),
                ('coach_config', '/input', 'ro'), ('actor_output', '/output', 'rw'),
                ('role_bound_socket', '/proxy', 'ro'), ('trusted_actor_runner', '/runner', 'ro')]
        self.assertTrue(validate_coach_mounts(safe))
        for role in ('grader', 'domains', 'evaluator', 'raw_validation', 'vault',
                     'ledger', 'proxy_code', 'proxy_credentials', 'historical_checkpoint'):
            with self.subTest(role=role), self.assertRaises(ValueError):
                validate_coach_mounts(safe + [(role, '/workspace/tests/' + role, 'ro')])
        for index in range(len(safe)):
            with self.subTest(index=index), self.assertRaises(ValueError):
                altered = safe.copy();source, dest, mode = altered[index]
                altered[index] = (source, dest, 'rw' if mode == 'ro' else 'ro')
                validate_coach_mounts(altered)

    def test_only_separate_test_roots_are_added_and_meta_baseline_stays_fixed(self):
        for name in ('tests/test_tools.py', 'agent_tests/test_parser.py', 'tests/fixtures/input.json'):
            self.assertTrue(editable_v2(name))
        self.assertTrue(editable_v2('task_agent.py', 'I_textbook'))
        self.assertFalse(editable_v2('meta_agent.py', 'I_textbook'))
        protected = ['domains/report.py', 'evaluator/report.py', 'data/source_val.csv',
                     'test_vault/test.json', 'vault/file', 'infra/proxy/service.py', 'proxy/ledger.py',
                     'runner/coach_runner.py', 'eval_history/val_summary.json', 'tests/../domains/report.py',
                     '/outside', 'tests//test_x.py', 'tests/.hidden.py', 'tests/domains/report.py',
                     'agent_tests/service.py', 'agent_tests/proxy.py', 'agent_tests/sdk_transport.py']
        for name in protected:
            with self.subTest(name=name):self.assertFalse(editable_v2(name))

    def test_forbidden_evaluator_change_rolls_back_entire_candidate_including_tests(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);(root / 'task_agent.py').write_text('x = 1\n')
            baseline = snapshot(root);(root / 'tests').mkdir();(root / 'tests/test_x.py').write_text('x = 2\n')
            (root / 'domains').mkdir();(root / 'domains/report.py').write_text('score = 1\n')
            allowed = {n for n in snapshot(root) if editable_v2(n)}
            result = enforce(root, baseline, allowed)
            self.assertFalse(result['accepted']);self.assertEqual(snapshot(root), baseline)

    def test_self_test_symlink_to_vault_is_never_a_valid_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory);(root / 'tests').mkdir();(root / 'tests/leak.py').symlink_to('/sealed-vault')
            with self.assertRaises(ValueError):snapshot(root)


if __name__ == '__main__':unittest.main()
