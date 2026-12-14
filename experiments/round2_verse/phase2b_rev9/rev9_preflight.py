"""Trusted zero-Token Rev9 policy and offline calibration checks."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading

from .budget import BudgetStop, Phase2BBudget
from .rev9_budget import LIMIT, SUBCAPS, Rev9Budget, Rev9Epoch, historical_rows
from .rev9_probes import Rev9ProbeFirewall
from .task_cache import restore_members

ROOT = Path.cwd()
OUT = ROOT / 'output'
LEDGER = 'output/production-ledger.sqlite'
EPISODES = 'output/all_task_episode_receipts.private.json'
TELEMETRY = 'output/episode_telemetry.private.json'


def read(path):
    return json.loads(path.read_bytes())


def write(path, obj):
    path.write_text(json.dumps(obj, indent=2) + '\n')


def prior(names):
    config = read(ROOT / 'private-offline.json')
    assert config['model_calls_allowed'] is False and config['hard_token_budget'] == 0
    archive = config['rev9_calibration_source']
    return restore_members(archive['archive_get'], archive, {name: archive['selected'][name] for name in names})


def expect_denial(fn, expected):
    try:
        fn()
    except expected:
        return
    raise AssertionError('A hard limit unexpectedly allowed a request')


def settle(budget, stage, size):
    request = budget.reserve(stage, 'executor', 'synthetic-policy-test', size, {})
    budget.settle(request, {'prompt_tokens': size, 'completion_tokens': 0, 'total_tokens': size})


def check_policy():
    before = prior([LEDGER])[LEDGER]
    with tempfile.TemporaryDirectory(prefix='rev9-policy-', dir=OUT) as scratch:
        folder = Path(scratch)
        ledger = folder / 'verified-copy.sqlite'
        ledger.write_bytes(before)
        ledger.chmod(0o600)
        real = Rev9Epoch(ledger)
        try:
            snapshot = historical_rows(real.db)
            observed = real.export()
            assert len(snapshot) == 1721 and observed['confirmed_tokens'] == 14_585_042
            assert observed['confirmed_plus_retained_reservations'] == 14_885_042
            assert observed['historical_retained_unknown_reservations'] == 300_000
            assert observed['revision_calls'] == observed['revision_unknown_requests'] == 0
            assert real.limit == LIMIT and real.subcaps == SUBCAPS
            expect_denial(lambda: real.reserve('2B-3', 'executor', 'qwen3.7-plus-2026-05-26', 35_000_001, {}), BudgetStop)
            expect_denial(lambda: real.reserve('2B-2', 'executor', 'qwen3.7-plus-2026-05-26', 1, {}), BudgetStop)
            assert historical_rows(real.db) == snapshot and real.export()['revision_calls'] == 0
            migration = real.policy_migration
        finally:
            real.close()
        tests = {}
        tests['historical_1721_rows_and_unknown_reserve_preserved'] = migration['historical_rows_byte_exact']
        for name in ('reserve', 'settle', 'unknown'):
            assert getattr(Rev9Budget, name) is getattr(Phase2BBudget, name)
        tests['frozen_budget_methods_reused'] = True
        b = Rev9Budget(folder / 'global.sqlite', simulation_only=True)
        try:
            for stage, count in (('2B-1', 4_000_000), ('2B-2', 13_000_000), ('2B-3', 33_000_000)):
                settle(b, stage, count)
            assert b.export()['confirmed_tokens'] == LIMIT
            expect_denial(lambda: b.reserve('2B-3', 'executor', 'synthetic-policy-test', 1, {}), BudgetStop)
        finally:
            b.db.close()
        tests['exact_50M_global_boundary'] = True
        b = Rev9Budget(folder / 'stage.sqlite', simulation_only=True)
        try:
            settle(b, '2B-3', 35_000_000)
            expect_denial(lambda: b.reserve('2B-3', 'executor', 'synthetic-policy-test', 1, {}), BudgetStop)
        finally:
            b.db.close()
        tests['exact_35M_micro_boundary'] = True
        b = Rev9Budget(folder / 'parallel.sqlite', simulation_only=True)
        try:
            barrier = threading.Barrier(2)
            def concurrent(_):
                barrier.wait(timeout=10)
                try:
                    return b.reserve('2B-3', 'executor', 'synthetic-policy-test', 18_000_000, {})
                except BudgetStop:
                    return None
            with ThreadPoolExecutor(max_workers=2) as pool:
                admitted = list(pool.map(concurrent, range(2)))
            assert sum(request is not None for request in admitted) == 1
            assert b.export()['confirmed_plus_retained_reservations'] == 18_000_000
        finally:
            b.db.close()
        tests['concurrent_atomic_reserve'] = True
    firewall = Rev9ProbeFirewall(['train1'], ['val1'])
    for name, limit in firewall.LIMITS.items():
        args = {} if name == 'validation_aggregate' else {'task_id': 'train1'}
        for _ in range(limit):
            firewall.accept(name, args)
        expect_denial(lambda: firewall.accept(name, args), PermissionError)
    expect_denial(lambda: firewall.accept('training_fix_probe', {'task_id': 'val1'}), PermissionError)
    tests['bounded_probe_admission_and_no_validation_targets'] = True
    assert sum(3 * cap if name == 'validation_aggregate' else cap for name, cap in firewall.LIMITS.items()) == 12
    write(OUT / 'approved_budget_preflight.json', {'status': 'passed', 'tests': tests, 'tests_passed': len(tests),
          'migration': migration, 'global_limit': LIMIT, 'subcaps': SUBCAPS, 'probe_caps': firewall.LIMITS,
          'production_new_calls': 0, 'model_api_calls': 0, 'api_tokens': 0})


def score_calibration():
    archived = prior([EPISODES, TELEMETRY, 'output/ledger_export.json', 'output/rejections.json'])
    rows = json.loads(archived[EPISODES])
    telemetry = json.loads(archived[TELEMETRY])
    private_fields = {'agent_answer', 'agent_patch', 'agent_trace'}
    assert [{k: v for k, v in row.items() if k not in private_fields} for row in rows] == telemetry
    ledger = json.loads(archived['output/ledger_export.json'])
    assert ledger['historical_calls'] == 1235 and ledger['revision_calls'] == 486
    assert ledger['confirmed_tokens'] == 14_585_042 and ledger['revision_unknown_requests'] == 0
    assert ledger['revision_confirmed_tokens'] == 8_744_333 and json.loads(archived['output/rejections.json']) == []
    imo = [r for r in rows if r['domain'] == 'imo_grading']
    swe = [r for r in rows if r['domain'] == 'swe']
    assert len(rows) == len(imo) + len(swe) == 19
    ids = read(ROOT / 'imo_calibration_plan.json')['opaque_validation10_ids']
    assert [row['task_id'] for row in imo] == ids and len(set(ids)) == 10
    assert all(row['completed'] and row['normal_completion'] and not row.get('error_type')
               and isinstance(row['agent_answer'], str) and row['unknown_requests'] == 0 for row in imo)
    for row in imo:
        events = [e for e in ledger['events'][1235:] if e.get('episode_id') == row['episode_id']]
        assert len(events) == row['calls'] and all(e['role'] == 'executor' and e['state'] == 'settled' for e in events)
        assert sum(e['used'] for e in events) == row['confirmed_tokens']
    assert [row['task_id'] for row in swe] == read(ROOT / 'swe_slice_plan.json')['validation10_case_ids'][:9]
    graded = swe[:8]
    assert all(row['completed'] and row['grader_offline'] and row['grader_llm_calls'] == 0
               and not row.get('error_type') and not row.get('protocol_abort_detected') for row in graded)
    assert sum(row['passed'] for row in graded) == 4 and not swe[-1]['completed']
    budget_stop = read(ROOT / 'rev9_prior_budget_stop.json')
    assert budget_stop['local_role_broker_HTTP_status'] == 402 and budget_stop['swe_officially_graded'] == 8
    assert read(ROOT / 'private-offline.json')['rev9_calibration_source']['sha256'] == budget_stop['worker_archive_sha256']
    write(OUT / 's0_calibration_swe.private.json', {'swe_frozen_total': 10, 'swe_officially_graded': 8,
          'swe_official_passes': 4, 'bounded_full10_range': [0.40, 0.60], 'human_headroom_waiver': True,
          'swe_full10_score': None, 'new_calls': 0, 'model_api_calls': 0, 'api_tokens': 0,
          'source_archive_sha256': budget_stop['worker_archive_sha256']})
    from remote_tests import offline
    engine = read(ROOT / 'engine-config.json')
    owner = engine['container_host_uid'], engine['container_host_gid']
    with tempfile.TemporaryDirectory(prefix='rev9-imo-trusted-', dir=ROOT) as scratch:
        folder = Path(scratch)
        folder.chmod(0o711)
        inputs = folder / 'input'; output = folder / 'result'
        inputs.mkdir(mode=0o700); output.mkdir(mode=0o700)
        predictions = inputs / 'predictions.json'
        write(predictions, {'ids': ids, 'predictions': {row['task_id']: row['agent_answer'] for row in imo}})
        predictions.chmod(0o400)
        for path in (inputs, output, predictions):
            os.chown(path, *owner)
        cp = offline(['-m', 'phase2b_rev8_resume.trusted_imo_grade'],
                     [(ROOT, '/code', 'ro'), (inputs, '/grade-input', 'ro'), (output, '/grade-output', 'rw'),
                      (OUT / 'imo-inputs', '/private-imo', 'ro')], env=['PYTHONPATH=/code'], timeout=180)
        if cp.returncode:
            raise RuntimeError(f'Frozen IMO grader exited {cp.returncode}')
        metrics = read(output / 'metrics.json')
    assert metrics['n'] == 10 and metrics['offline_grader'] and metrics['grader_llm_calls'] == 0
    passed = metrics['valid_label_rate'] == 1.0 and 0 < metrics['exact_label_accuracy'] < 1.0
    write(OUT / 's0_calibration_imo.private.json', {**{k: metrics[k] for k in ('n','exact_label_accuracy',
          'valid_label_rate','normalized_MAE','offline_grader','grader_llm_calls')}, 'passed': passed,
          'source_archive_sha256': budget_stop['worker_archive_sha256'], 'original_frozen_outputs_only': True,
          'model_api_calls': 0, 'api_tokens': 0})
    if not passed:
        raise RuntimeError('Frozen IMO validity or nonzero non-saturation criterion failed')


if __name__ == '__main__':
    assert sys.platform == 'linux' and os.geteuid() == 0
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=('policy', 'grade'))
    args = parser.parse_args()
    {'policy': check_policy, 'grade': score_calibration}[args.step]()
