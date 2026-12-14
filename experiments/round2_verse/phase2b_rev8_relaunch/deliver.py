"""Construct the terminal report and archive before removing transient copies."""
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile

from infra.oss import PREFIX, bucket
from ..phase2b_rev8_resume import delivery_reports, history_layered
from ..phase2b_rev8_resume.approved_policy_candidate.gate_policy import SUBCAPS
from .control import TERMINAL, envelope_keys, poll
from .finalize import verified_run
from .prepare_gate import NAME, PUBLIC, ROOT, WORK, read, sha, write
from .projection import project

CREDENTIAL = re.compile(rb'(?<![A-Za-z])sk-[A-Za-z0-9_-]{16,}|LTAI[A-Za-z0-9]{16,}|'
                        rb'(?:OSSAccessKeyId|SecurityToken|x-oss-signature|Signature)=[A-Za-z0-9%+/]')


def load_runs(store):
    runs = []
    for run in sorted(WORK.glob('verse-phase2b-rev8-relaunch-*')):
        if not (run / 'submit.intent.json').exists():
            continue
        plan = read(run / 'plan.json')
        task = read(run / 'task.json')
        platform, state = poll(run, plan, show=False)
        assert platform in TERMINAL and state and state['terminal']
        if plan['stage'] in ('2B-2', '2B-3'):
            assert all(not store.object_exists(key) for key in envelope_keys(plan))
        _, proof, _ = verified_run(run)
        runs.append((plan['stage'], run, task, platform, state, proof))
    assert runs and len({row[0] for row in runs}) == len(runs)
    return sorted(runs)


def failure_evidence(runs, failed_stage):
    for stage, run, task, platform, state, proof in runs:
        if stage != failed_stage:
            continue
        index = read(run / 'verified_archive_member_sha256.json')
        evidence = []
        for name, entry in sorted(index.items()):
            launch_failure = name.endswith('/launch_failure_metadata.json')
            image_event = name.startswith('output/task-image-diagnostics/') and name.endswith('.json')
            if not (launch_failure or image_event):
                continue
            file = run / 'verified_metadata' / name.removeprefix('output/')
            if not file.exists():
                continue
            assert sha(file) == entry['sha256'] and file.stat().st_size == entry['bytes']
            row = read(file)
            if image_event and row.get('returncode') in (0, None) and not (row.get('error_type') or row.get('timed_out')):
                continue
            values = {key: row.get(key) for key in ('role', 'operation', 'subcommand', 'error_type',
                       'container_exit_code', 'returncode', 'timed_out', 'result_present') if key in row}
            if launch_failure and row.get('stderr_member') in index:
                member = row['stderr_member']
                values['worker_stderr'] = {'member': member, 'sha256': index[member]['sha256']}
            evidence.append({'member': name, 'sha256': entry['sha256'], 'diagnostic': values})
        ledger = delivery_reports.verified(run, 'ledger_export.json')
        unsettled = [] if ledger is None else [
            {key: event.get(key) for key in ('stage', 'role', 'model', 'state', 'error_type', 'reserved')}
            for event in ledger['events'][1235:] if event['state'] in ('pending', 'unknown', 'bound_violation')]
        return {'task_id': task['task_id'], 'platform_status': platform, 'worker_exit_code': state['exit_code'],
                'worker_error_type': state.get('error_type'), 'worker_archive_sha256': proof['sha256'],
                'worker_archive_object_suffix': proof['object_key'].removeprefix(PREFIX),
                'verified_diagnostics': evidence, 'new_unsettled_or_violated_requests': unsettled}
    return None


def calibration_evidence(run, proof, domain):
    """Summarize verified observations even when the host gate rejects a run."""
    if run is None:
        return {'status': 'not_run', 'planned_questions': 10, 'completed_questions': 0}
    metrics = delivery_reports.verified(run, f's0_calibration_{domain}.private.json')
    label = 'swe' if domain == 'swe' else 'imo_grading'
    episodes = delivery_reports.verified(run, 'episode_telemetry.private.json')
    if episodes is None:
        episodes = delivery_reports.verified(run, f'episode_telemetry-{domain}.private.json') or []
    rows = [row for row in episodes if row['domain'] == label]
    completed = (sum(row.get('grader_offline') is True for row in rows) if domain == 'swe' else
                 (metrics['n'] if metrics else 0))
    return {'status': 'worker_metrics_retained_after_gate_failure' if metrics else 'incomplete_failed_gate',
            'planned_questions': 10, 'completed_questions': completed,
            'agent_completed_questions': sum(bool(row.get('completed')) and not row.get('error_type') for row in rows),
            'attempted_questions': len(rows), 'metrics': metrics,
            'worker_archive_sha256': proof['sha256'], 'private_outputs_not_published': True}


def report(runs, acceptance):
    last_ledger = None
    for _, run, _, _, _, _ in runs:
        ledger = delivery_reports.verified(run, 'ledger_export.json')
        if ledger:
            last_ledger = ledger
    if last_ledger:
        events = last_ledger['events']
        new = delivery_reports.stats(events[1235:])
        total = delivery_reports.stats(events)
        old = delivery_reports.stats(events[:1235])
        assert old['confirmed_tokens'] == 5840709 and old['confirmed_plus_retained_reservations'] == 6140709
        dims = {'by_substage': 'stage', 'by_role': 'role', 'by_model': 'model'}
        groups = {key: {value: delivery_reports.stats([r for r in events if r[field] == value])
                        for value in sorted({r[field] for r in events})} for key, field in dims.items()}
    else:
        new = delivery_reports.stats([])
        prior = read(ROOT / 'results/round2_verse/phase2b_rev8/token_summary.json')
        total = {'calls': prior['model_api_calls'], 'confirmed_tokens': prior['confirmed_tokens'],
                 'confirmed_plus_retained_reservations': prior['confirmed_plus_retained_reservations'],
                 'unknown_requests': prior['real_unknown_requests']}
        groups = {key: prior[key] for key in ('by_substage', 'by_role', 'by_model')}
    write(PUBLIC / 'token_summary.json', {'hard_limit': 20000000, 'substage_caps': SUBCAPS,
          'historical_permanent_unknown_reserve': 300000, 'total': total, 'new': new, **groups})
    shutdown = [{'stage': s, 'task_id': t['task_id'], 'platform_status': p,
                 'worker_exit_code': state['exit_code'], 'verified_worker_archive_sha256': proof['sha256']}
                for s, _, t, p, state, proof in runs]
    write(PUBLIC / 'final_process_shutdown.json', {'status': 'verified_terminal', 'tasks': shutdown,
                                                   'temporary_credential_objects_remaining': 0})
    failure = acceptance.get('stop_loss')
    if failure:
        write(PUBLIC / 'failure_diagnostic.json', {'stop_loss': failure, 'tasks': shutdown,
              'evidence': failure_evidence(runs, failure['failed_gate'])})
    acceptance.update(cumulative_phase2b_confirmed_tokens=total['confirmed_tokens'],
                      cumulative_confirmed_plus_retained_reservations=total['confirmed_plus_retained_reservations'],
                      real_model_calls=new['calls'], api_tokens=new['confirmed_tokens'],
                      stop_after_main_push=True, further_experiment_requires_new_explicit_human_review=True)
    write(PUBLIC / 'phase2b_acceptance.json', acceptance)
    calibration = next(((run, proof) for stage, run, _, _, _, proof in runs if stage == '2B-2'), (None, None))
    for domain in ('swe', 'imo'):
        name = f's0_calibration_{domain}.json'
        if not (PUBLIC / name).exists():
            write(PUBLIC / name, calibration_evidence(*calibration, domain))
    for name in ('smoke_round_summary.json', 'smoke_abc_dryrun.json', 'smoke_dual_rail_swap_check.json'):
        if not (PUBLIC / name).exists():
            write(PUBLIC / name, {'status': 'not_run', 'model_api_calls': 0})
    if not any(s == '2B-3' for s, *_ in runs):
        (PUBLIC / 'smoke_g.diff').write_bytes(b'')
        write(PUBLIC / 'smoke_g_export.json', {'status': 'no_outer_attempt', 'empty_placeholder': True})
    project({stage: run for stage, run, *_ in runs if stage in ('2B-2', '2B-3')}, acceptance)
    carry = acceptance['substage_status']['2B-1'] == 'passed'
    for name in ('provider_probes.json', 'request_bound_recommendations.json'):
        path = ROOT / 'results/round2_verse/phase2b_rev8' / name
        row = read(path) if carry else {'status': 'not_run'}
        row.update(probe_carried=carry, new_model_calls=0, new_model_tokens=0)
        write(PUBLIC / name, row)
    units = read(PUBLIC / 'unit_tests_2b.json') if (PUBLIC / 'unit_tests_2b.json').exists() else {}
    statuses = '，'.join(f'{s} {v}' for s, v in acceptance['substage_status'].items())
    scores = {domain: read(PUBLIC / f's0_calibration_{domain}.json') for domain in ('swe', 'imo')}
    line = f"SWE 正式判分 {scores['swe']['completed_questions']}/10，IMO 正式判分 {scores['imo']['completed_questions']}/10。"
    swe_metrics = scores['swe'].get('metrics') or {}
    imo_metrics = scores['imo'].get('metrics') or {}
    if 'pass_at_1' in swe_metrics and 'exact_label_accuracy' in imo_metrics:
        line += (f" SWE 通过率 {swe_metrics['pass_at_1']:.0%}，IMO 精确标签准确率 "
                 f"{imo_metrics['exact_label_accuracy']:.0%}，合法标签率 {imo_metrics['valid_label_rate']:.0%}。")
    tested = units.get('legacy_51', {}).get('tests_run', 0) + units.get('new_99', {}).get('tests_run', 0)
    body = (f'# Phase 2B-Rev8 续跑验收\n\n阶段状态为 {statuses}。\n\n'
            f'正式零 Token 门控验收记录覆盖 {tested} 项回归。{line}\n\n'
            f'本轮新增 {new["calls"]:,} 次模型调用，确认 {new["confirmed_tokens"]:,} Token。'
            f'含历史预留累计 {total["confirmed_plus_retained_reservations"]:,}/20,000,000 Token。'
            f'本轮新增未知用量 {new["unknown_requests"]} 笔。\n\n')
    budget_stop_path = PUBLIC / 'calibration_budget_stop.json'
    if budget_stop_path.exists():
        budget_stop = read(budget_stop_path)
        body += (f'第 {budget_stop["swe_attempted"]} 道 SWE 在下一笔请求的本地预算准入处止损，角色代理返回 HTTP 402。'
                 f'2B-2 累计计费 {budget_stop["stage_2B2_charged"]:,} / {budget_stop["stage_2B2_cap"]:,} Token。'
                 f'已正式判分的 SWE 中有 {budget_stop["swe_official_passes"]} 道通过，'
                 f'完整 10 题分数缺失。IMO 完成 {budget_stop["imo_executed"]} 道执行，未生成正式分数。'
                 '见[预算止损证据](calibration_budget_stop.json)。\n\n')
    elif failure:
        body += f'止损原因是 `{failure["reason"]}`。\n\n'
    body += ('[总验收](phase2b_acceptance.json)、[预算账本](token_summary.json)、'
             '[历史核验](historical_integrity.json)、[归档回执](delivery_archive.json)、'
             '[SWE 标定](s0_calibration_swe.json)、[IMO 标定](s0_calibration_imo.json)、'
             '[微冒烟回执](smoke_round_summary.json)、[预算推算](phase2c_budget_projection.json)、'
             '[停机回执](final_process_shutdown.json)。\n')
    (PUBLIC / 'PHASE2B_REV8_REPORT.md').write_text(body)


def archive(runs, store):
    entries = {}
    sources = ROOT / 'experiments/round2_verse' / NAME
    for path in PUBLIC.iterdir():
        if path.is_file():
            entries['light_results/' + path.name] = path.read_bytes()
    for path in sources.glob('*.py'):
        entries['source/' + path.name] = path.read_bytes()
    for name in ('archive_receipts.json', 'historical_git_sha256.json', 'oss_metadata_baseline.json',
                 'gate0_local_prune.json'):
        if (WORK / name).is_file():
            entries['metadata/' + name] = (WORK / name).read_bytes()
    for file in (WORK / 'gates').glob('*.json'):
        entries['gates/' + file.name] = file.read_bytes()
    for _, run, _, _, _, _ in runs:
        for name in ('plan.json', 'task.json', 'latest-status.json', 'platform-check.json',
                     'cli_verified_receipt.json', 'actor_failure_metadata.json', 'verified_archive_member_sha256.json',
                     'resource-query.private.json', 'resource-queries.private.json', 'credential-handoff-receipt.json',
                     'startup-diagnostic-sanitized.json'):
            path = run / name
            if path.is_file():
                entries[f'runs/{run.name}/{name}'] = path.read_bytes()
    files = {name: {'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
             for name, raw in entries.items()}
    entries['MEMBER_SHA256.json'] = json.dumps(files, sort_keys=True).encode()
    compressed = io.BytesIO()
    with tarfile.open(fileobj=compressed, mode='w:gz') as tar:
        for name, data in sorted(entries.items()):
            if CREDENTIAL.search(data.replace(b'Signature=secret', b'[synthetic signature]')):
                raise ValueError(f'Credential pattern in archived member {name}')
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    payload = compressed.getvalue()
    suffix = f'round2_verse/{NAME}/delivery-20261214/evidence.tar.gz'
    key = PREFIX + suffix
    row = {'key': key, 'sha256': hashlib.sha256(payload).hexdigest(), 'bytes': len(payload),
           'members': len(files), 'kind': 'relaunch_delivery', 'layout': 'delivery'}
    assert not store.object_exists(key)
    write(WORK / 'delivery_intent.json', row)
    store.put_object(key, payload)
    digest, actual = history_layered.full_read(row, True)
    assert digest == row['sha256'] and actual == payload
    history_layered.members(actual, row)
    write(PUBLIC / 'delivery_archive.json', {'object_suffix': suffix, 'sha256': digest,
          'bytes': row['bytes'], 'members': row['members'], 'oss_cli_full_readback_verified': True,
          'all_member_sha256_verified': True, 'local_archive_bytes_retained': 0})
    return files


def cleanup(runs, delivery_members):
    removed = []
    for _, run, _, _, _, _ in runs:
        index = read(run / 'verified_archive_member_sha256.json')
        metadata = run / 'verified_metadata'
        for path in sorted(metadata.rglob('*')):
            if not path.is_file():
                continue
            part = path.relative_to(metadata).as_posix()
            assert sha(path) == index['output/' + part]['sha256']
            removed.append({'file': str(path.relative_to(WORK)), 'bytes': path.stat().st_size, 'sha256': sha(path)})
            path.unlink()
        for name in ('resource-query.private.json', 'resource-queries.private.json'):
            path = run / name
            if path.exists():
                assert sha(path) == delivery_members[f'runs/{run.name}/{name}']['sha256']
                path.unlink()
        for path in (run / 'bundle').glob('private-*.json'):
            path.unlink()
        (run / 'credential-locator.json').unlink(missing_ok=True)
        private_diff = run / 'smoke_g.private.diff'
        if private_diff.exists():
            digest = sha(private_diff)
            assert any(index.get(name, {}).get('sha256') == digest for name in
                       ('output/smoke_g.diff', 'output/real-job/smoke_g.diff'))
            removed.append({'file': str(private_diff.relative_to(WORK)),
                            'bytes': private_diff.stat().st_size, 'sha256': digest})
            private_diff.unlink()
    assert not list(WORK.rglob('readback.tar.gz'))
    earlier_prune = WORK / 'gate0_local_prune.json'
    earlier = read(earlier_prune) if earlier_prune.exists() else {}
    write(PUBLIC / 'local_storage_cleanup.json', {'status': 'completed', 'removed': removed,
          'formal_gate_cleanup': earlier,
          'verified_intermediate_copies_removed': len(removed) + earlier.get('intermediate_files_removed', 0),
          'raw_archive_local_copies': 0})


def main():
    acceptance = read(PUBLIC / 'phase2b_acceptance.json')
    assert acceptance['status'] in ('passed', 'failed') and not (PUBLIC / 'delivery_archive.json').exists()
    store = bucket()
    runs = load_runs(store)
    report(runs, acceptance)
    members = archive(runs, store)
    cleanup(runs, members)
    print(json.dumps({'terminal_phase2b': acceptance['status'], 'archived_workers': len(runs),
                      'delivery_archive': read(PUBLIC / 'delivery_archive.json')}))


if __name__ == '__main__':
    main()
