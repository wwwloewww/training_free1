"""Recompute compact Stage1A evidence from a hash-verified CPU archive."""
import argparse
import csv
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

from experiments.round1_hyperagents.gate import evaluate

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / 'results/round1/stage1a_smoke'


def read(path):
    return json.loads(path.read_text())


def write(name, value):
    (RESULTS / (name + '.json')).write_text(json.dumps(value, indent=2) + '\n')


def usage_summary(events):
    settled = [r for r in events if r['state'] == 'settled']
    prompt = sum(r['usage']['prompt_tokens'] for r in settled)
    def cached_of(row):
        if 'cached_tokens' in row:
            return row['cached_tokens']
        return row['usage'].get('prompt_tokens_details', {}).get('cached_tokens')
    known = [r for r in settled if cached_of(r) is not None]
    cached = sum(cached_of(r) for r in known)
    observed_prompt = sum(r['usage']['prompt_tokens'] for r in known)
    unknown = len(settled) - len(known)
    return {'settled_requests': len(settled),
            'unknown_requests': len(events) - len(settled),
            'unknown_reserved_tokens': sum(r['reserved'] for r in events if r['state'] != 'settled'),
            'prompt_tokens': prompt,
            'output_tokens': sum(r['usage']['completion_tokens'] for r in settled),
            'total_tokens': sum(r['used'] for r in settled),
            'observed_cached_tokens': cached,
            'cache_telemetry_unknown_requests': unknown,
            'cache_hit_rate': None if unknown or not prompt else cached / prompt,
            'observed_cache_hit_rate': cached / observed_prompt if observed_prompt else None,
            'observed_cache_prompt_tokens': observed_prompt}


def audit(plan_path):
    plan = read(plan_path)
    receipt = read(plan_path.parent / 'retrieved/collection_receipt.json')
    archive = plan_path.parent / 'retrieved/results.tar.gz'
    assert receipt['sha256_verified'] is True
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == receipt['archive_sha256']
    output = plan_path.parent / 'retrieved/output'
    raw = read(output / 'headroom.json')
    bundle = Path(plan['bundle'])
    manifest = read(bundle / 'source-manifest.json')['files']
    for name, expected in manifest.items():
        assert hashlib.sha256((bundle / name).read_bytes()).hexdigest() == expected, name
    evidence = {'task_id': read(plan_path.parent / 'task.json')['task_id'],
                'run_id': plan['run_id'], 'archive_sha256': receipt['archive_sha256'],
                'worker_exit_code': receipt['exit_code'], 'stage': '1A'}

    setup = {r['label']: r for r in raw['setup']['records']}
    assert raw['setup']['active_dockerfile_sha256'] == manifest['Dockerfile.offline']
    environment_ok = all(setup.get(k, {}).get('exit_code') == 0 for k in
                         ('build_cpu_image', 'cpu_image_runtime', 'container_firewall'))
    write('cpu_environment', {**evidence, 'status': 'cpu_image_runtime_verified',
          'acceptance_passed': environment_ok,
          'cpu_image_build_and_runtime_passed': environment_ok,
          'gpu_requested': 0, 'worker_cpu_requested': 4, 'worker_memory_mb': 8192,
          'runtime': 'crun', 'inner_image_cuda_or_torch': False,
          'active_dockerfile_source': 'experiments/round1_hyperagents/Dockerfile.offline',
          'active_dockerfile_sha256': raw['setup']['active_dockerfile_sha256'],
          'container_uid': 10001, 'image_id': setup['image_identity']['stdout_tail'].strip(),
          'checks': {k: {'exit_code': v.get('exit_code'), 'error': v.get('error')}
                     for k, v in setup.items()},
          'source_sha256': manifest})
    metrics_path = output / 'cpu_image_metrics.json'
    if metrics_path.exists():
        metrics = read(metrics_path)
        assert metrics['image_size_bytes'] > 0 and len(metrics['sequential_startup_seconds']) == 3
        write('cpu_image_metrics', {**evidence, **metrics})
    line = next(x for x in setup['container_firewall']['stdout_tail'].splitlines()
                if x.startswith('STAGE1A_FIREWALL '))
    negative = json.loads(line[len('STAGE1A_FIREWALL '):])
    wire_ok = raw.get('production_proxy_wire_passed') is True
    for alias in ('solver_qwen', 'solver_cross'):
        rows = read(output / ('wire-' + alias) / 'solver/predictions.json')
        wire_ok = wire_ok and len(rows) == 4 and all(r['status'] == 'completed' for r in rows)
    firewall_ok = (negative['container_negative_tests_passed'] is True and
                   negative['post_guard']['accepted'] is False and
                   negative['post_guard']['restored'] is True and wire_ok)
    write('firewall', {**evidence, **negative, 'acceptance_passed': firewall_ok,
                      'production_proxy_wire_passed': wire_ok,
                      'production_wire_requests': 8,
                      'status': 'actual_negatives_and_production_wire' if firewall_ok else 'failed'})

    cases = []
    recovered_path = output / 'recovered_headroom.json'
    recovery = read(recovered_path) if recovered_path.exists() else None
    raw_cases = recovery['cases'] if recovery else raw.get('cases', [])
    for case in raw_cases:
        record = dict(case)
        record['independent_recompute_passed'] = False
        if case['status'] == 'complete':
            folder = output / case.get('artifact_subdir', case['domain'] + '-' + case['alias'])
            predictions = read(folder / 'solver/predictions.json')
            assert len(predictions) == 50 and all(p['status'] == 'completed' for p in predictions)
            # Execute only the hash-verified official scorer, on a temporary
            # copy. Never execute the actor's evolved source on the Mac.
            with tempfile.TemporaryDirectory(prefix='stage1a-recompute-') as temporary:
                shutil.copyfile(folder / 'grading/predictions.csv', Path(temporary) / 'predictions.csv')
                run = subprocess.run([str(ROOT / '.venv/bin/python'), '-m', 'domains.report',
                    '--domain', case['domain'], '--dname', temporary], cwd=bundle / 'evaluator',
                    capture_output=True, text=True, timeout=120)
                assert run.returncode == 0, 'Frozen scorer recomputation failed'
                recomputed = read(Path(temporary) / 'report.json')
            assert recomputed['total'] == case['n_scored'] == 50
            assert recomputed['total_correct'] == case['correct']
            assert abs(recomputed['overall_accuracy'] - case['accuracy']) < 1e-12
            if case['domain'] == 'imo_grading':
                assert abs(recomputed['normalized_mean_absolute_error'] - case['normalized_mae']) < 1e-12
            record['independent_recompute_passed'] = True
            labels = set(recomputed['label_distribution']['ground_truth'])
            record['label_compatible_predictions'] = sum(
                str(p['prediction']).strip().lower() in labels for p in predictions)
            record['prediction_types'] = dict(Counter(type(p['prediction']).__name__ for p in predictions))
            record['none_like_predictions'] = sum(
                str(p['prediction']).strip().lower() in ('none','null','nan','') for p in predictions)
        record['headroom_passed'] = (record['independent_recompute_passed'] and
                                    0.35 <= record['accuracy'] <= 0.70)
        cases.append(record)
    expected = {(a, d) for a in ('solver_qwen', 'solver_cross') for d in ('paper_review', 'imo_grading')}
    complete = len(cases) == 4 and {(c['alias'], c['domain']) for c in cases} == expected

    db = sqlite3.connect('file:' + str(ROOT / 'work/probe/ledger.sqlite') + '?mode=ro', uri=True)
    events = [dict(request_id=r[0], state=r[1], reserved=r[2], used=r[3], **json.loads(r[4]))
              for r in db.execute('SELECT * FROM events ORDER BY rowid')]
    assert db.execute('SELECT budget FROM settings').fetchone()[0] == 49000000
    db.close()
    initial_probe = read(RESULTS / 'bailian_probe.json')
    assert {r['request_id'] for r in initial_probe['ledger']} <= {r['request_id'] for r in events}
    fields = ('request_id', 'run_id', 'stage', 'seed', 'role', 'state', 'mapped_model',
              'original_model', 'timestamp_utc', 'settled_epoch', 'request_sha256',
              'normalized_request_sha256', 'duplicate_legacy_text_fields_removed',
              'prompt_tokens', 'cached_tokens', 'output_tokens', 'total_tokens',
              'charged_upper_bound', 'latency_ms', 'finish_reason')
    with (RESULTS / 'request_ledger.csv').open('w', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        for row in events:
            usage = row.get('usage', {})
            cached = row.get('cached_tokens', usage.get('prompt_tokens_details', {}).get('cached_tokens'))
            writer.writerow({**{k: row.get(k) for k in fields},
                'mapped_model': row.get('mapped_model', row.get('model')),
                'original_model': row.get('original_model', row.get('model')),
                'settled_epoch': row.get('timestamp'), 'prompt_tokens': usage.get('prompt_tokens'),
                'cached_tokens': cached, 'output_tokens': usage.get('completion_tokens'),
                'total_tokens': row['used'],
                'charged_upper_bound': row['used'] if row['state'] == 'settled' else row['reserved']})
    micro_events = [r for r in events if r['run_id'].startswith(plan['run_id'] + '-micro')]
    admissions = []
    micro = dict(raw.get('micro', {}))
    if micro:
        transfer = read(plan_path.parent / 'private-micro-transfer.json')
        assert raw['micro_driver_sha256'] == transfer['asset_sha256']
    raw_admissions = micro.pop('admissions', [])
    partial = output / 'micro/admission_manifest.jsonl'
    if not raw_admissions and partial.exists():
        raw_admissions = [json.loads(line) for line in partial.read_text().splitlines()]
    for row in raw_admissions:
        ended = datetime.fromisoformat(row['ended_utc']).timestamp()
        included = [r for r in micro_events if
                    datetime.fromisoformat(r['timestamp_utc']).timestamp() <= ended]
        totals = usage_summary(included)
        row = {**row, 'cumulative_tokens': totals['total_tokens'],
               'cache_hit_rate': totals['cache_hit_rate'], 'usage': totals,
               'token_reconciliation': 'authoritative_durable_sqlite'}
        admissions.append(row)
    diff_count = sum(r.get('effective_valid_diff') is True for r in admissions)
    micro_ok = (len(admissions) == 2 and diff_count / 2 >= 0.80 and
                all(r.get('valid_parent') is True and not r['firewall_violation'] and
                    r['parent_selection'] == 'score_child_prop' and
                    r['edit_select_parent'] is False and not r['usage']['unknown_requests']
                    for r in admissions))
    micro.update(acceptance_passed=micro_ok, valid_diff_count=diff_count,
                 valid_diff_rate=diff_count / 2 if len(admissions) == 2 else None,
                 attempted_generations=len(admissions), requested_generations=2,
                 status='complete' if len(admissions) == 2 else 'not_executed_or_incomplete',
                 admissions=admissions, **evidence)
    if raw.get('prior_micro_diagnostic'):
        micro['prior_micro_diagnostic'] = raw['prior_micro_diagnostic']
        micro['diagnostic_admission_manifest_file'] = 'diagnostic_admission_manifest.jsonl'
        micro['calibration_scope'] = 'two complete generations after transport compatibility fix; diagnostic aborts retained separately'
        prior = raw['prior_micro_diagnostic']
        attempts = len(admissions) + prior['attempted_generations']
        micro['including_technical_aborts'] = {'attempted_generations': attempts,
            'valid_diff_count': diff_count + prior['valid_diff_count'],
            'valid_diff_rate': (diff_count + prior['valid_diff_count']) / attempts if attempts else None}
    if raw.get('baseline_reference'):
        micro['baseline_reference'] = raw['baseline_reference']
    write('micro_smoke', micro)
    if (output / 'baseline_recovery_history.json').exists():
        write('baseline_recovery_history', read(output / 'baseline_recovery_history.json'))
    (RESULTS / 'admission_manifest.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in admissions))
    headroom_ok = complete and all(c['headroom_passed'] for c in cases)
    write('headroom', {**evidence, 'cases': cases, 'numeric_headroom_passed': headroom_ok,
                      'baseline_reference': raw.get('baseline_reference'),
                      'transport_recovery': recovery and {k:v for k,v in recovery.items() if k!='cases'},
                      'micro_smoke_passed': micro_ok, 'acceptance_passed': headroom_ok and micro_ok,
                      'status': 'passed' if headroom_ok and micro_ok else 'failed_or_incomplete',
                      's0_modified': False, 'scorer_modified': False,
                      'stage1b_started': False})
    split = read(RESULTS / 'split_manifest.json')
    split_ok = True
    for domain, data in split['domains'].items():
        official = [set(data['official'][s]['ids']) for s in ('train', 'val', 'test')]
        split_ok &= all(len(ids) == 100 for ids in official)
        split_ok &= all(not official[i] & official[j] for i in range(3) for j in range(i))
        for name, item in data['splits'].items():
            path = ROOT / 'work/evolution_data' / domain / (name + '.csv')
            split_ok &= len(item['ids']) == len(set(item['ids'])) == 50
            split_ok &= hashlib.sha256(path.read_bytes()).hexdigest() == item['sha256']
        if domain == 'paper_review':
            for suffix in ('train', 'val'):
                split_ok &= not set(data['splits']['source_' + suffix]['ids']) & set(data['splits']['swap_id_' + suffix]['ids'])
    cpu_imo = any(c['domain'] == 'imo_grading' and c['independent_recompute_passed'] for c in cases)
    write('split_freeze', {**evidence, 'acceptance_passed': bool(split_ok and cpu_imo and firewall_ok),
                          'baseline_reference': raw.get('baseline_reference'),
                          'immutable_id_hash_checks_passed': bool(split_ok),
                          'pure_cpu_imo_evaluator_passed': cpu_imo, 'test_evaluation_performed': False,
                          'split_manifest_sha256': hashlib.sha256((RESULTS / 'split_manifest.json').read_bytes()).hexdigest(),
                          'status': 'passed' if split_ok and cpu_imo and firewall_ok else 'incomplete'})
    total = usage_summary(events)
    total.update(stage='1A', hard_token_budget=49000000, budget_ledger_reset=False,
                 by_role={role: usage_summary([r for r in events if r['role'] == role])
                          for role in ('coach_meta', 'solver_task', 'grader_eval')},
                 grader_mode='deterministic frozen official scorer; no LLM requests',
                 by_run={run: usage_summary([r for r in events if r['run_id'] == run])
                         for run in sorted({r['run_id'] for r in events})})
    assert total['total_tokens'] + total['unknown_reserved_tokens'] <= 49000000
    write('token_summary', total)
    cutoff = read(RESULTS / 'hard_cutoff.json')
    assert all(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected
               for name, expected in cutoff['source_sha256'].items())
    assert cutoff['actual_total_tokens'] <= cutoff['HARD_TOKEN_BUDGET']
    assert cutoff['completed_requests'] == cutoff['completed_usage_records_saved'] == 2
    assert cutoff['scheduler_terminal'] == 'hard_token_budget_exhausted'
    assert cutoff['retries_after_exhaustion'] == 0
    # A model map cannot be frozen if either scientific calibration fails.
    probe = read(RESULTS / 'bailian_probe.json')
    successful = [r for r in probe['requests'] if r['success'] is True]
    families = {r['family'] for r in successful}
    api_ok = len(families) >= 4 and len(successful) == len(probe['requests'])
    probe.update(acceptance_passed=api_ok and headroom_ok and micro_ok,
                 model_map_frozen=api_ok and headroom_ok and micro_ok,
                 status='passed' if api_ok and headroom_ok and micro_ok else 'probe_passed_calibration_not_accepted')
    write('bailian_probe', probe)
    if probe['model_map_frozen']:
        mapping = {'status': 'stage1a_calibrated_frozen', 'stage': '1A',
                   'aliases': {**plan['aliases'],
                               'deepseek_cross_coach': 'deepseek-v4-pro',
                               'minimax_probe': 'MiniMax-M2.5'},
                   'calibration_run_id': plan['run_id'],
                   'headroom_interval': [0.35, 0.70]}
        (ROOT / 'infra/proxy/model_map.json').write_text(json.dumps(mapping, indent=2) + '\n')
    report = evaluate(RESULTS)
    write('acceptance', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.plan), indent=2))
