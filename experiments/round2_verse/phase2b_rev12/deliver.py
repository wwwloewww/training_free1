"""Archive the Rev12 terminal evidence and remove verified temporary local copies."""
from datetime import datetime
import hashlib
import json
import subprocess
from zoneinfo import ZoneInfo

from infra.oss import bucket
from ..phase2b_rev8_relaunch import deliver as archive_helpers
from ..phase2b_rev8_relaunch import control
from ..phase2b_rev8_resume.delivery_reports import stats, verified
from .common import (BASELINE, CAPS, LIMIT, MICRO, NAME, PRIOR_CHARGED, PRIOR_CONFIRMED, PRIOR_RESERVED,
                     PRIOR_SIZE, PUBLIC, REVIEW_PUBLIC, ROOT, WORK, ZERO, read, write)
from .history import verify as verify_history
from .projection import project


def run_receipts(store):
    runs = []
    for stage, run in (('2B-0', ZERO), ('2B-3', MICRO)):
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
    old = read(REVIEW_PUBLIC / 'token_summary.json')
    total, new = old['total'], stats([])
    assert total['calls'] == PRIOR_SIZE and total['confirmed_tokens'] == PRIOR_CONFIRMED
    assert total['confirmed_plus_retained_reservations'] == PRIOR_CHARGED
    by = {key: old[key] for key in ('by_model', 'by_role', 'by_substage')}
    ledgers = [verified(run, 'ledger_export.json') for _, run, *_ in runs]
    events = next((data['events'] for data in reversed(ledgers) if data), None)
    if events:
        assert stats(events[:PRIOR_SIZE])['confirmed_plus_retained_reservations'] == PRIOR_CHARGED
        total, new = stats(events), stats(events[PRIOR_SIZE:])
        by = {key: {value: stats([event for event in events if event[field] == value])
                    for value in sorted({event[field] for event in events})}
              for key, field in (('by_substage', 'stage'), ('by_model', 'model'), ('by_role', 'role'))}
    write(PUBLIC / 'token_summary.json', {
        'hard_limit': LIMIT, 'substage_caps': CAPS, 'historical_calls': PRIOR_SIZE,
        'historical_confirmed_tokens': PRIOR_CONFIRMED, 'historical_permanent_unknown_reserve': PRIOR_RESERVED, 'total': total, 'new': new, **by,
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
    lines = ['# Phase 2B-Rev12 验收', '', f'阶段状态为 {stages}。', '']
    imo = read(PUBLIC / 's0_calibration_imo.json')
    swe = read(PUBLIC / 's0_calibration_swe.json')
    if 'n' in imo:
        lines += [f'零调用结转的 IMO 冻结验证集离线判分 {imo["n"]}/10，合法标签率 {imo["valid_label_rate"]:.0%}，'
                  f'精确标签准确率 {imo["exact_label_accuracy"]:.0%}，标准化 MAE {imo["normalized_MAE"]:.3f}。', '']
    if swe.get('human_headroom_waiver'):
        lines += ['SWE 结转 8/10 道正式判分，其中 4 道通过。人工净空豁免给出的完整 10 题通过率边界为 40%–60%。', '']
    lines += [f'本轮新增 {new["calls"]:,} 次模型调用，确认 {new["confirmed_tokens"]:,} Token。'
              f'计入历史永久预留的累计用量为 {total["confirmed_plus_retained_reservations"]:,} / 50,000,000 Token。', '']
    smoke = read(PUBLIC / 'smoke_round_summary.json')
    scores = smoke.get('h1_scores')
    if scores:
        for key, label in (('training_aggregate', '训练'), ('validation_aggregate', '验证')):
            score = scores[key]
            lines += [f'SWE {label} 3 题上，S0 通过率 {score["s0"]:.1%}，h₁ 通过率 {score["h1"]:.1%}，'
                      f'变化 {score["delta"] * 100:+.1f} 个百分点。', '']
    if smoke.get('worker_wall_seconds') is not None:
        lines += [f'2B-3 星云工作进程耗时 {smoke["worker_wall_seconds"] / 60:.1f} 分钟。', '']
    export = read(PUBLIC / 'smoke_g_export.json') if (PUBLIC / 'smoke_g_export.json').exists() else {}
    if export.get('observed'):
        lines += [f'经回读核验的 g 差异为 {export["bytes"]} 字节。', '']
        overview = export.get('reviewed_change_overview')
        if overview:
            lines += [f'外层改动涉及 {overview["changed_files"]} 个文件，包括基础提示词、搜索、笔记、教练钩子和 '
                      f'{overview["changed_skill_files"]} 个技能文件。', '']
            if overview['selected_training_identifiers_found']:
                lines += [f'隐私审查确认差异含 {overview["selected_training_identifiers_found"]} 个训练任务标识。'
                          '原始差异保存在私有 OSS，公开文件记录归档成员和 SHA。', '']
    budget = read(PUBLIC / 'phase2c_budget_projection.json')
    estimate = budget.get('conditional_projection')
    if estimate:
        lines += [f'按相同工作量估算，3 种子各 6 轮约需 {estimate["three_seed_six_round_tokens"]:,} Token，'
                  f'串行约 {estimate["three_seed_serial_wall_seconds"] / 3600:.1f} 小时。'
                  '更换域或模型的完整矩阵成本待测。', '']
    if acceptance.get('stop_loss'):
        lines += [f'止损停在 {acceptance["stop_loss"]["failed_gate"]}。具体证据见总验收。', '']
    lines += ['[总验收](phase2b_acceptance.json) · [历史完整性](historical_integrity.json) · '
              '[归档](delivery_archive.json) · [停机](final_process_shutdown.json)', '']
    (PUBLIC / 'PHASE2B_REV12_REPORT.md').write_text('\n'.join(lines))


def append_log():
    log = ROOT / 'LOG.md'
    baseline = subprocess.check_output(['git', 'show', f'{BASELINE}:LOG.md'], cwd=ROOT)
    assert baseline.endswith(b'\n') and log.read_bytes() == baseline
    acceptance = read(PUBLIC / 'phase2b_acceptance.json')
    archive = read(PUBLIC / 'delivery_archive.json')
    cleanup = read(PUBLIC / 'local_storage_cleanup.json')
    assert archive['oss_cli_full_readback_verified'] and archive['all_member_sha256_verified']
    assert cleanup['status'] == 'completed' and cleanup['raw_archive_local_copies'] == 0
    date = datetime.now(ZoneInfo('Asia/Shanghai')).date()
    stages = '、'.join(f'{name} {state}' for name, state in acceptance['substage_status'].items())
    entry = (f'- {date}：Phase 2B-Rev12 独立验收，{stages}。'
             f'新增 {acceptance["new_model_calls"]:,} 次调用、{acceptance["new_confirmed_tokens"]:,} 确认 Token。'
             '星云任务已终态，OSS 整包与逐成员 SHA 核验及本地清理完成。'
             f'交付 SHA {archive["sha256"]}，见 results/round2_verse/phase2b_rev12/PHASE2B_REV12_REPORT.md。\n').encode()
    with log.open('ab') as stream:
        stream.write(entry)
    write(WORK / 'log_append_receipt.json', {'baseline_sha256': hashlib.sha256(baseline).hexdigest(),
          'append_sha256': hashlib.sha256(entry).hexdigest(), 'result_sha256': hashlib.sha256(log.read_bytes()).hexdigest()})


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
    review = MICRO / 'source-review.json'
    if review.exists():
        summary = PUBLIC / 'smoke_round_summary.json'
        assert read(review) == read(summary)['asset_review']
        assert hashlib.sha256(summary.read_bytes()).hexdigest() == members['light_results/smoke_round_summary.json']['sha256']
        review.unlink()
    append_log()
    print(json.dumps({'delivered': acceptance['status'], 'archive': read(PUBLIC / 'delivery_archive.json')}))


if __name__ == '__main__':
    main()
