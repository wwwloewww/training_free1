"""Archive the Rev10 terminal evidence and remove verified temporary local copies."""
import json

from infra.oss import bucket
from ..phase2b_rev8_relaunch import deliver as archive_helpers
from ..phase2b_rev8_relaunch import control
from ..phase2b_rev8_resume.delivery_reports import stats, verified
from .common import CALIBRATION, CAPS, LIMIT, MICRO, NAME, PUBLIC, REV9_PUBLIC, WORK, ZERO, read, write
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
    old = read(REV9_PUBLIC / 'token_summary.json')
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
    lines = ['# Phase 2B-Rev10 验收', '', f'阶段状态为 {stages}。', '']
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
    lines += ['[总验收](phase2b_acceptance.json) · [历史完整性](historical_integrity.json) · '
              '[归档](delivery_archive.json) · [停机](final_process_shutdown.json)', '']
    (PUBLIC / 'PHASE2B_REV10_REPORT.md').write_text('\n'.join(lines))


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
    print(json.dumps({'delivered': acceptance['status'], 'archive': read(PUBLIC / 'delivery_archive.json')}))


if __name__ == '__main__':
    main()
