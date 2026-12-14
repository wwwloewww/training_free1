"""Archive the Rev11 terminal evidence and remove verified temporary local copies."""
from datetime import datetime
import hashlib
import json
import subprocess
from zoneinfo import ZoneInfo

from infra.oss import bucket
from ..phase2b_rev8_relaunch import deliver as archive_helpers
from ..phase2b_rev8_relaunch import control
from ..phase2b_rev8_resume.delivery_reports import stats, verified
from .common import BASELINE, CALIBRATION, CAPS, LIMIT, MICRO, NAME, PUBLIC, REV10_PUBLIC, ROOT, WORK, ZERO, read, write
from .history import verify as verify_history
from .projection import project


def run_receipts(store):
    runs = []
    for stage, run in (('2B-0', ZERO), ('2B-2', CALIBRATION), ('2B-3', MICRO)):
        if not (run / 'task.json').exists():
            continue
        plan, task = read(run / 'plan.json'), read(run / 'task.json')
        terminal, state = control.poll(run, plan, show=False)
        proof = read(run / 'cli_verified_receipt.json')
        assert terminal in control.TERMINAL and state and state['terminal']
        assert proof['sha256'] == state['artifact']['sha256']
        assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
        if stage != '2B-0':
            assert all(not store.object_exists(key) for key in control.envelope_keys(plan))
        runs.append((stage, run, task, terminal, state, proof))
    assert runs
    return runs


def report(acceptance, runs):
    old = read(REV10_PUBLIC / 'token_summary.json')
    total, new = old['total'], stats([])
    by = {key: old[key] for key in ('by_model', 'by_role', 'by_substage')}
    ledgers = [verified(run, 'ledger_export.json') for _, run, *_ in runs]
    events = next((data['events'] for data in reversed(ledgers) if data), None)
    if events:
        assert stats(events[:1721])['confirmed_plus_retained_reservations'] == 14_885_042
        total, new = stats(events), stats(events[1721:])
        by = {key: {value: stats([event for event in events if event[field] == value])
                    for value in sorted({event[field] for event in events})}
              for key, field in (('by_substage', 'stage'), ('by_model', 'model'), ('by_role', 'role'))}
    write(PUBLIC / 'token_summary.json', {
        'hard_limit': LIMIT, 'substage_caps': CAPS, 'historical_calls': 1721, 'historical_confirmed_tokens': 14_585_042,
        'historical_permanent_unknown_reserve': 300_000, 'total': total, 'new': new, **by,
    })
    tasks = [
        {'stage': stage, 'task_id': task['task_id'], 'platform_status': platform,
         'worker_exit_code': state['exit_code'], 'verified_worker_archive_sha256': proof['sha256']}
        for stage, _, task, platform, state, proof in runs
    ]
    write(PUBLIC / 'final_process_shutdown.json', {
        'status': 'verified_terminal', 'tasks': tasks, 'temporary_credential_objects_remaining': 0,
        'stage1c_launched': False, 'phase2c_launched': False,
    })
    for name in ('imo_rev9_autopsy', 's0_calibration_imo', 's0_calibration_swe', 'smoke_round_summary',
                 'smoke_abc_dryrun', 'smoke_dual_rail_swap_check'):
        path = PUBLIC / f'{name}.json'
        if not path.exists():
            write(path, {'status': 'not_run', 'model_api_calls': 0})
    if not (PUBLIC / 'smoke_g.diff').exists():
        (PUBLIC / 'smoke_g.diff').write_bytes(b'')
        write(PUBLIC / 'smoke_g_export.json', {'observed': False, 'status': 'no_outer_attempt'})
    project()
    acceptance.update(new_model_calls=new['calls'], new_confirmed_tokens=new['confirmed_tokens'],
                      stop_after_main_push=True)
    write(PUBLIC / 'phase2b_acceptance.json', acceptance)
    stages = '，'.join(f'{key} {value}' for key, value in acceptance['substage_status'].items())
    lines = ['# Phase 2B-Rev11 验收', '', f'阶段状态为 {stages}。', '']
    imo = read(PUBLIC / 's0_calibration_imo.json')
    swe = read(PUBLIC / 's0_calibration_swe.json')
    if 'n' in imo:
        lines += [f'冻结 IMO 验证集正式离线判分 {imo["n"]}/10，合法标签率 {imo["valid_label_rate"]:.0%}，'
                  f'精确标签准确率 {imo["exact_label_accuracy"]:.0%}，标准化 MAE {imo["normalized_MAE"]:.3f}。', '']
    if swe.get('human_headroom_waiver'):
        lines += ['SWE 结转 8/10 道正式判分，其中 4 道通过。人工净空豁免给出的完整 10 题通过率边界为 40%–60%。', '']
    lines += [f'本轮新增 {new["calls"]:,} 次模型调用，确认 {new["confirmed_tokens"]:,} Token。'
              f'计入历史永久预留的累计用量为 {total["confirmed_plus_retained_reservations"]:,} / 50,000,000 Token。', '']
    if acceptance.get('stop_loss'):
        lines += [f'止损停在 {acceptance["stop_loss"]["failed_gate"]}。具体证据见总验收。', '']
    diagnostic_path = PUBLIC / 'failure_diagnostic.json'
    if diagnostic_path.exists():
        diagnostic = read(diagnostic_path)
        lines += [f'内层优化器达到 {diagnostic["configured_wall_limit_seconds"]:,} 秒墙钟上限，未交付角色结果。'
                  '外层自更新未启动，归档保留 0 字节的 smoke_g.diff。'
                  f'止损前共完成 {diagnostic["completed_swe_episodes"]} 局 SWE 执行和正式判分。'
                  ' [超时诊断](failure_diagnostic.json)', '']
    lines += ['[总验收](phase2b_acceptance.json) · [历史完整性](historical_integrity.json) · '
              '[归档](delivery_archive.json) · [停机](final_process_shutdown.json)', '']
    (PUBLIC / 'PHASE2B_REV11_REPORT.md').write_text('\n'.join(lines))


def append_log():
    log = ROOT / 'LOG.md'
    original = subprocess.check_output(['git', 'show', f'{BASELINE}:LOG.md'], cwd=ROOT)
    assert original.endswith(b'\n') and log.read_bytes() == original
    acceptance = read(PUBLIC / 'phase2b_acceptance.json')
    archive = read(PUBLIC / 'delivery_archive.json')
    shutdown = read(PUBLIC / 'final_process_shutdown.json')
    cleanup = read(PUBLIC / 'local_storage_cleanup.json')
    assert archive['oss_cli_full_readback_verified'] and archive['all_member_sha256_verified']
    assert shutdown['status'] == 'verified_terminal' and shutdown['temporary_credential_objects_remaining'] == 0
    assert cleanup['status'] == 'completed' and cleanup['raw_archive_local_copies'] == 0
    stages = '、'.join(f'{name} {state}' for name, state in acceptance['substage_status'].items())
    imo = read(PUBLIC / 's0_calibration_imo.json')
    metrics = (f'IMO {imo["n"]}/10 离线判分，合法标签率 {imo["valid_label_rate"]:.0%}、精确标签准确率 '
               f'{imo["exact_label_accuracy"]:.0%}。') if imo.get('n') else ''
    total = read(PUBLIC / 'token_summary.json')['total']['confirmed_plus_retained_reservations']
    date = datetime.now(ZoneInfo('Asia/Shanghai')).date()
    entry = (f'- {date}：Phase 2B-Rev11 独立验收，{stages}。{metrics}'
             f'新增 {acceptance["new_model_calls"]:,} 次模型调用、{acceptance["new_confirmed_tokens"]:,} 确认 Token，'
             f'含历史预留累计 {total:,}/50,000,000。星云任务已终态，OSS 整包与逐成员 SHA 核验及本地清理完成。'
             f'交付 SHA {archive["sha256"]}，详见 results/round2_verse/phase2b_rev11/PHASE2B_REV11_REPORT.md。\n').encode()
    with log.open('ab') as stream:
        stream.write(entry)
    write(WORK / 'log_append_receipt.json', {
        'baseline_sha256': hashlib.sha256(original).hexdigest(),
        'append_sha256': hashlib.sha256(entry).hexdigest(),
        'result_sha256': hashlib.sha256(log.read_bytes()).hexdigest(),
    })


def main():
    acceptance = read(PUBLIC / 'phase2b_acceptance.json')
    assert acceptance['status'] in ('passed', 'failed') and not (PUBLIC / 'delivery_archive.json').exists()
    store = bucket()
    verify_history(metadata_only=True)
    runs = run_receipts(store)
    history = read(PUBLIC / 'historical_integrity.json')
    history['verified_new_worker_archives'] = [row[5]['sha256'] for row in runs]
    write(PUBLIC / 'historical_integrity.json', history)
    report(acceptance, runs)
    archive_helpers.NAME, archive_helpers.WORK, archive_helpers.PUBLIC = NAME, WORK, PUBLIC
    members = archive_helpers.archive(runs, store)
    archive_helpers.cleanup(runs, members)
    review_path = MICRO / 'empty-diff-source-review.json'
    if review_path.exists():
        round_summary = PUBLIC / 'smoke_round_summary.json'
        assert read(review_path) == read(round_summary)['asset_review']
        assert hashlib.sha256(round_summary.read_bytes()).hexdigest() == members['light_results/smoke_round_summary.json']['sha256']
        review_path.unlink()
        receipt = read(PUBLIC / 'local_storage_cleanup.json')
        receipt['review_copy_removed_after_verified_delivery'] = True
        write(PUBLIC / 'local_storage_cleanup.json', receipt)
    append_log()
    print(json.dumps({'delivered': acceptance['status'], 'archive': read(PUBLIC / 'delivery_archive.json')}))


if __name__ == '__main__':
    main()
