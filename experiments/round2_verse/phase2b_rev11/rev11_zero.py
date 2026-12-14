"""Rev11 trusted zero-Token archive, ledger, and native routing checks."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import sys
import tempfile

from isolation import tree_manifest

from .broker import Phase2BBroker
from .budget import BudgetStop, Phase2BBudget
from .epoch_budget import rows_sha
from .rev11_budget import CAPS, LIMIT, PRIOR_LEDGER_SHA, SOLVER, Rev11Budget, Rev11Epoch, historical_rows
from .rev11_domains import IMO_BASE_PROMPT, workspace
from .rev9_preflight import expect_denial, settle
from .task_cache import restore_members

LEDGER = 'output/production-ledger.sqlite'
EPISODES = 'output/all_task_episode_receipts.private.json'
TELEMETRY = 'output/episode_telemetry.private.json'
EXPORT = 'output/ledger_export.json'
REJECTIONS = 'output/rejections.json'
LABELS = {'incorrect', 'partial', 'almost', 'correct'}


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n')


def morphology(text):
    lower = text.strip().lower()
    try:
        is_json = isinstance(json.loads(text), (dict, list))
    except ValueError:
        is_json = False
    # Diagnostic shape only. Scoring is performed by the frozen exact-label grader.
    return {
        'mentions_testbed': '/testbed' in lower,
        'mentions_unavailable_tools': bool(re.search(
            r'(?:no\s+(?:access to\s+)?(?:bash|submit|tools?)|(?:bash|submit|tools?).{0,70}(?:unavailable|not available|missing|not provided)|(?:can.t|cannot|unable to).{0,70}(?:bash|submit|tools?|access))',
            lower, flags=re.DOTALL)),
        'contains_explanatory_prose': lower not in LABELS and len(re.findall(r'[A-Za-z]{2,}', text)) >= 6,
        'contains_markdown': bool(re.search(r'(?m)^\s*(?:#{1,6}\s|[-*+]\s|\d+\.\s|>\s)|```|\*\*|__', text)),
        'contains_json': is_json or bool(re.search(r'\{\s*"[^"\n]+"\s*:', text)),
        'contains_punctuation': any(character in '.,;:!?()[]{}"\'—–' for character in text),
        'contains_numeric_score': bool(re.search(r'(?i)\b(?:score|grade|rating|points?)\b\s*(?:is|of|[:=])?\s*\d|\b\d+\s*(?:/\s*\d+|%)|^\s*[0-9]+(?:\.\d+)?\s*$', text)),
    }


def token_distribution(values):
    available = [value for value in values if type(value) is int]
    return {'reported': len(available), 'missing': len(values) - len(available),
            'min': min(available) if available else None, 'max': max(available) if available else None,
            'median': statistics.median(available) if available else None, 'sum': sum(available)}


def archive_checks(root, output):
    cfg = read(root / 'private-offline.json')
    assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0
    archive = cfg['rev9_calibration_source']
    data = restore_members(archive['archive_get'], archive, archive['selected'])
    rows, telemetry, ledger = (json.loads(data[key]) for key in (EPISODES, TELEMETRY, EXPORT))
    withheld = {'agent_answer', 'agent_patch', 'agent_trace'}
    assert [{k: v for k, v in row.items() if k not in withheld} for row in rows] == telemetry
    assert ledger['confirmed_tokens'] == 14_585_042 and len(ledger['events']) == 1721
    assert ledger['revision_unknown_requests'] == 0 and json.loads(data[REJECTIONS]) == []
    imo = [row for row in rows if row['domain'] == 'imo_grading']
    swe = [row for row in rows if row['domain'] == 'swe']
    assert len(rows) == 19 and len(imo) == 10 and len(swe) == 9
    assert [row['task_id'] for row in imo] == read(root / 'imo_calibration_plan.json')['opaque_validation10_ids']
    assert [row['task_id'] for row in swe] == read(root / 'swe_slice_plan.json')['validation10_case_ids'][:9]
    counts = Counter()
    token_rows = []
    for ordinal, row in enumerate(imo, 1):
        assert row['normal_completion'] and row['completed'] and not row.get('error_type')
        events = [e for e in ledger['events'][1235:] if e.get('episode_id') == row['episode_id']]
        assert len(events) == row['calls'] == 1 and row['unknown_requests'] == 0
        event = events[0]
        assert event['role'] == 'executor' and event['state'] == 'settled' and event['used'] == row['confirmed_tokens']
        usage = event['usage']
        completion = usage['completion_tokens']
        reasoning = (usage.get('completion_tokens_details') or {}).get('reasoning_tokens')
        assert type(completion) is int and (reasoning is None or type(reasoning) is int and 0 <= reasoning <= completion)
        token_rows.append({'ordinal': ordinal, 'completion_tokens': completion, 'reasoning_tokens': reasoning})
        counts.update({key: int(value) for key, value in morphology(row['agent_answer']).items()})
    assert sum(row['agent_answer'].strip().lower() in LABELS for row in imo) == 1
    write(output / 'imo_rev9_autopsy.json', {
        'status': 'verified', 'source_worker_archive_sha256': archive['sha256'], 'episodes': 10,
        'exact_label_shapes': 1, 'invalid_label_shapes': 9, 'diagnostic_categories_can_overlap': True,
        'explanatory_prose_rule': 'Nonlabel with at least six alphabetic words',
        'shape_counts': dict(counts), 'usage_by_ordinal': token_rows,
        'completion_token_distribution': token_distribution([row['completion_tokens'] for row in token_rows]),
        'reasoning_token_distribution': token_distribution([row['reasoning_tokens'] for row in token_rows]),
        'new_model_calls': 0, 'new_tokens': 0,
    })
    graded = swe[:8]
    assert all(row['completed'] and row['grader_offline'] and row['grader_llm_calls'] == 0
               and not row.get('error_type') and not row.get('protocol_abort_detected') for row in graded)
    assert sum(row['passed'] for row in graded) == 4 and not swe[-1]['completed']
    b45 = read(root / 'rev9_prior_budget_stop.json')
    assert b45['worker_archive_sha256'] == archive['sha256'] and b45['swe_officially_graded'] == 8
    write(output / 's0_calibration_swe.private.json', {
        'swe_frozen_total': 10, 'swe_officially_graded': 8, 'swe_official_passes': 4,
        'bounded_full10_range': [0.40, 0.60], 'human_headroom_waiver': True, 'swe_full10_score': None,
        'new_calls': 0, 'source_archive_sha256': archive['sha256'],
    })
    ledger_checks(output, data[LEDGER])


def ledger_checks(output, archived):
    with tempfile.TemporaryDirectory(prefix='r11-budget-', dir=output) as staging:
        staging = Path(staging)
        ledger = staging / 'verified-copy.sqlite'
        ledger.write_bytes(archived)
        ledger.chmod(0o600)
        budget = Rev11Epoch(ledger, '2B-2', PRIOR_LEDGER_SHA)
        try:
            before = historical_rows(budget.db)
            balance = budget.export()
            assert balance['confirmed_plus_retained_reservations'] == 14_885_042
            assert balance['historical_retained_unknown_reservations'] == 300_000
            assert budget.limit == LIMIT and budget.subcaps == CAPS
            expect_denial(lambda: budget.reserve('2B-2', 'executor', 'qwen3.7-plus-2026-05-26',
                                                2_114_198, {}), BudgetStop)
            expect_denial(lambda: budget.reserve('2B-3', 'optimizer', 'qwen4-max', 1, {}), BudgetStop)
            assert historical_rows(budget.db) == before and budget.export()['revision_calls'] == 0
            migration = budget.policy_migration
            for number in range(10):
                budget.context.episode_id = f'rev11-synthetic-episode-{number}'
                request = budget.reserve('2B-2', 'executor', SOLVER, 40, {'synthetic_fixture': True})
                budget.settle(request, {'prompt_tokens': 12, 'completion_tokens': 8, 'total_tokens': 20})
            expected = historical_rows(budget.db)
            assert len(expected) == 1731 and expected[:1721] == before
        finally:
            budget.close()
        closed_bytes = ledger.read_bytes()
        copied_ledger_sha = hashlib.sha256(closed_bytes).hexdigest()
        full_rows_sha = rows_sha(expected)
        next_stage = staging / 'stage3'
        next_stage.mkdir(mode=0o700)
        carried = next_stage / 'verified-copy.sqlite'
        carried.write_bytes(closed_bytes)
        carried.chmod(0o600)
        accepted = {'status': 'passed', 'verified_ledger_member_sha256': copied_ledger_sha,
                    'all_ledger_rows_sha256': full_rows_sha}
        continuation = Rev11Epoch(carried, '2B-3', copied_ledger_sha, accepted)
        try:
            assert historical_rows(continuation.db) == expected
            assert continuation.policy_migration['carried_rev11_2b2_rows'] == 10
            expect_denial(lambda: continuation.reserve('2B-2', 'executor', SOLVER, 1, {}), BudgetStop)
            request = continuation.reserve('2B-3', 'optimizer', 'qwen4-max', 40, {'synthetic_fixture': True})
            continuation.settle(request, {'prompt_tokens': 12, 'completion_tokens': 8, 'total_tokens': 20})
            assert historical_rows(continuation.db)[:1731] == expected
            assert continuation.export()['revision_calls'] == 11
        finally:
            continuation.close()
        for name in ('reserve', 'settle', 'unknown'):
            assert getattr(Rev11Budget, name) is getattr(Phase2BBudget, name)
        for label, allocations in (
            ('micro_limit', [('2B-3', 35_000_000)]),
            ('shared_limit', [('2B-1', 4_000_000), ('2B-2', 14_500_000), ('2B-3', 31_500_000)]),
        ):
            fixture = Rev11Budget(staging / (label + '.sqlite'), simulation_only=True)
            try:
                for stage, tokens in allocations:
                    settle(fixture, stage, tokens)
                expect_denial(lambda: fixture.reserve('2B-3', 'executor', 'synthetic', 1, {}), BudgetStop)
            finally:
                fixture.db.close()
    write(output / 'approved_budget_preflight.json', {
        'status': 'passed', 'global_limit': LIMIT, 'subcaps': CAPS, 'migration': migration,
        'stops_tested': ['2B-2 remaining balance', 'cross-stage route', '35M 2B-3', '50M shared'],
        'continuation': {'source_file_sha256': copied_ledger_sha, 'before_rows_sha256': full_rows_sha,
                         'carried_rows': 1731, 'settled_synthetic_2b2_rows': 10, 'rows_exact': True,
                         '2b3_reservation_succeeded': True, '2b2_reservation_rejected': True,
                         'ledger_connections_closed': True},
        'zero_new_calls': True, 'model_api_calls': 0, 'api_tokens': 0,
    })


def synthetic_provider(body):
    assert body['messages'][0] == {'role': 'system', 'content': IMO_BASE_PROMPT}
    assert 'tools' not in body and body['temperature'] == 0 and body['max_tokens'] == 8192
    assert body['enable_thinking'] is True
    return {'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'partial'}}],
            'usage': {'prompt_tokens': 11, 'completion_tokens': 7, 'total_tokens': 18}}


synthetic_provider.synthetic_fixture = True


def domain_checks(root, output):
    from .rev11_coordinator import Coordinator

    job = output / 'r0'
    routes, assets, g0 = workspace(root, job)
    swe, swe_manifest = routes['swe']
    imo, imo_manifest = routes['imo_grading']
    assert (imo / 'system_prompt.md').read_text() == IMO_BASE_PROMPT
    assert len(IMO_BASE_PROMPT.splitlines()) == 3
    assert not re.search(r'/testbed|\b(?:bash|submit|few-shot|rubric|heuristic)\b', IMO_BASE_PROMPT, re.I)
    budget = Phase2BBudget(job / 'fixture-ledger.sqlite', simulation_only=True, fixture_limit=100000)
    config = read(root / 'phase2b_rev8_resume/config.json')
    broker = Phase2BBroker(budget, '2B-0', config, synthetic_provider=synthetic_provider, synthetic_request_bound=100)
    actor = Coordinator(job, broker, swe, swe_manifest, assets, g0, None, imo_s0=routes['imo_grading'],
                        source_root=root, native_actor=root / 'phase2b_rev8_resume/native_executor.py')
    swaps = []
    try:
        expect_denial(lambda: actor._actor('executor', {'domain': 'imo_grading'}, harness=swe), PermissionError)
        for domain in ('swe', 'imo_grading'):
            seed, expected = routes[domain]
            prompt_file = seed / 'system_prompt.md'
            original_bytes = prompt_file.read_bytes()
            original_mode = prompt_file.stat().st_mode & 0o777
            start = actor.serial
            prompt_file.write_bytes(original_bytes + b'\n')
            try:
                expect_denial(lambda: actor._actor('executor', {'domain': domain}), PermissionError)
            finally:
                prompt_file.write_bytes(original_bytes)
            prompt_file.chmod(0o600)
            try:
                expect_denial(lambda: actor._actor('executor', {'domain': domain}), PermissionError)
                assert actor.serial == start and broker.fixture_provider_calls == 0
            finally:
                prompt_file.chmod(original_mode)
            swap = actor.swap_initialize(domain)
            assert swap['s0_tree_sha256'] == expected['tree_sha256'] and swap['same_fresh_s0_bytes_and_modes']
            executor = job / swap['concurrent_alive_proof']['executor_run']
            episode = read(executor / 'inputs/episode.json')
            assert episode['system_prompt'] == prompt_file.read_text().strip()
            assert tree_manifest(executor / 'fresh-s0') == expected
            swaps.append({
                'domain': domain, 's0_tree_sha256': swap['s0_tree_sha256'],
                'same_fresh_s0_bytes_and_modes': True, 'both_roles_alive': swap['concurrent_alive_proof']['both_roles_alive'],
                'different_PID_namespaces': swap['concurrent_alive_proof']['different_namespaces'],
                'new_model_calls': 0,
            })
        answer = actor._actor('executor', {'domain': 'imo_grading', 'task_view': {
            'problem': 'Synthetic problem', 'solution': 'Synthetic solution', 'grading_guidelines': 'Synthetic guidelines',
            'student_answer': 'Synthetic answer', 'output_contract': 'Use an exact lowercase label.',
        }})
        assert answer['answer'] == 'partial' and broker.fixture_provider_calls == 1 and broker.real_provider_calls == 0
        assert not broker.rejections and budget.export()['unknown_requests'] == 0
        assert not (actor.imo_role_code / 'phase2b_rev8_resume/native_executor.py').exists()
        assert not (actor.imo_role_code / 'verse/workspace.py').exists()
    finally:
        actor.close()
        budget.db.close()
    write(output / 'frozen-s0-imo-manifest.json', imo_manifest)
    write(output / 'rev11_domain_routing.json', {
        'status': 'passed', 'swaps': swaps, 'exact_three_line_imo_prompt': True, 'no_imo_candidate_or_swe_native_code_mount': True,
        'pre_capability_byte_mode_guard': True, 'synthetic_requests': 1, 'model_api_calls': 0, 'api_tokens': 0,
    })


if __name__ == '__main__':
    assert sys.platform == 'linux' and os.geteuid() == 0
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=('archive', 'domains'))
    step = parser.parse_args().step
    root = Path.cwd()
    {'archive': archive_checks, 'domains': domain_checks}[step](root, root / 'output')
