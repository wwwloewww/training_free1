"""Close and deliver a passed run or an audited P0 stop-loss."""

import gzip
from hashlib import sha256
import io
import json
import shutil
import tarfile
from pathlib import Path

from infra.oss import PREFIX
from ..phase2b_rev8_relaunch.control import TERMINAL
from ..phase2b_rev8_relaunch.deliver import CREDENTIAL
from ..phase2b_rev8_resume import history_layered
from ..phase2c_0.prefetch import direct_store
from .history import NAME, PUBLIC, WORK, read, write

METERED_REPORTS = ('cell3b_coach_probes.json', 'cell3a_imo_executor_probes.json', 'cell3a_swe_minimax_probe.json')
INPUT_METADATA = ('source_split.private.json', 'oss_multipart_abort_intent.private.json',
                  'historical_oss_metadata.private.json')
SAFE_RECEIPTS = ('task.json', 'platform-check.json', 'cli_verified_receipt.json', 'handoff_cleanup.json',
                 'handoff.json', 'credential_handoff.json', 'credential_cleanup.json')


def retrieve(run, names):
    cfg, state, platform = [read(run / name) for name in ('plan.json', 'latest-status.json', 'platform-check.json')]
    assert platform['status'] in TERMINAL and state['terminal']
    archive = {'kind': NAME, 'layout': 'output', 'key': cfg['results_key'], **state['artifact']}
    expected, raw = history_layered.full_read(archive, True)
    assert expected == archive['sha256'] and history_layered.members(raw, archive) == archive['members']
    write(run / 'cli_verified_receipt.json',
          {**archive, 'full_oss_cli_readback': True, 'all_members_verified': True})
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as handle:
        return {name: handle.extractfile('output/' + name).read()
                for name in names if 'output/' + name in handle.getnames()}


def prepare_reports(stopped):
    paid = WORK / 'paid-probes-v1'
    if stopped:
        assert not (paid / 'submit.intent.json').exists()
        for name in METERED_REPORTS:
            write(PUBLIC / name, {'status': 'not_run_p0_stop_loss', 'model_calls': 0, 'model_tokens': 0})
        counts = {'confirmed_tokens': 0, 'confirmed_plus_retained_reservations': 0,
                  'unknown_requests': 0, 'hard_limit': 5_000_000, 'calls': 0,
                  'by_stage': dict.fromkeys(('2C-P1', '2C-P2', '2C-P3'), 0)}
        recommended = {'status': 'no_paid_probe_results', 'cell_3a': [], 'cell_3b': []}
    else:
        result = retrieve(paid, (*METERED_REPORTS, 'token_summary.json'))
        assert set(result) == {*METERED_REPORTS, 'token_summary.json'}
        for name, data in result.items():
            (PUBLIC / name).write_bytes(data)
        counts = read(PUBLIC / 'token_summary.json')
        assert counts['confirmed_plus_retained_reservations'] <= 5_000_000
        assert all(counts['by_stage'][stage] <= cap for stage, cap in
                   [('2C-P1', 1_000_000), ('2C-P2', 1_000_000), ('2C-P3', 3_000_000)])
        coach, imo, swe = [read(PUBLIC / name) for name in METERED_REPORTS]
        a = [{'model': r['model'], 'domain': 'imo_grading'} for r in imo
             if r['valid_label_rate'] == 1.0 and r['answered'] == 10 and r['unknown_requests'] == 0]
        if swe['tool_closure_rate'] >= 0.9 and swe['pass_at_1'] is not None and swe['unknown_requests'] == 0:
            a.append({'model': swe['model'], 'domain': 'swe', 'pass_at_1': swe['pass_at_1']})
        b = [r['model'] for r in coach if r['closed_loop_rate'] == 1.0 and r['file_fidelity'] and r['unknown_requests'] == 0]
        recommended = {'status': 'recommendations_pending_human_review', 'cell_3a': a, 'cell_3b': b}
    write(PUBLIC / 'token_summary.json', counts)
    write(PUBLIC / 'cross_family_admission_recommendations.json', recommended)
    return counts, recommended


def archive_evidence(runs, *, repair=False):
    store = direct_store()
    entries = {}
    worker_entries = 0
    for name in (('repair_history.json', 'replay.json') if repair else INPUT_METADATA):
        entries['private/' + name] = (WORK / name).read_bytes()
    for run in runs:
        extra = ('independent_shutdown.json', 'old.private.json', 'old_cli.private.json',
                 'new_cli.private.json', 'fixture_events.private.json', 'role_ids.private.json', 'v5_evidence.json') if repair else ()
        for name in SAFE_RECEIPTS + extra:
            path = run / name
            if path.exists():
                entries[f'runs/{run.name}/{name}'] = path.read_bytes()
        receipt = run / 'cli_verified_receipt.json'
        if receipt.exists():
            row = {**read(receipt), 'layout': 'output', 'kind': NAME}
            digest, raw = history_layered.full_read(row, True)
            assert digest == row['sha256'] and history_layered.members(raw, row) == row['members']
            entries[f'runs/{run.name}/worker-evidence.tar.gz'] = raw
            worker_entries += 1
    for name, data in entries.items():
        if not name.endswith('.tar.gz') and CREDENTIAL.search(data):
            raise ValueError('Credential-shaped data in non-archive member')
    manifest = {n: {'sha256': sha256(data).hexdigest(), 'bytes': len(data)} for n, data in entries.items()}
    entries['MEMBER_SHA256.json'] = json.dumps(manifest, sort_keys=True).encode()
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as tar:
        for name, data in sorted(entries.items()):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    payload = gzip.compress(stream.getvalue(), mtime=0)
    directory = 'p0-repair-v3' if repair else 'delivery'
    suffix = f'round2_verse/{NAME}/{directory}/evidence.tar.gz'
    key = PREFIX + suffix
    if not store.object_exists(key):
        store.put_object(key, payload)
    row = {'key': key, 'sha256': sha256(payload).hexdigest(), 'bytes': len(payload),
           'members': len(manifest), 'kind': NAME, 'layout': 'delivery'}
    verified, raw = history_layered.full_read(row, True)
    assert verified == row['sha256'] and raw == payload and history_layered.members(raw, row) == len(manifest)
    return {'object_suffix': suffix, 'sha256': verified, 'members': len(manifest), 'bytes': len(payload),
            'worker_archives_fully_reverified': worker_entries, 'oss_cli_full_readback_verified': True,
            'all_member_sha256_verified': True}


def main():
    stopped = (WORK / 'STOP_LOSS.json').exists()
    verified = read(PUBLIC / 'historical_integrity.json')
    assert verified['final_metadata_unchanged'] and verified['final_git_files_verified'] == verified['git_files_verified']
    runs = [p.parent for p in sorted(WORK.glob('*/task.json'))]
    tasks = [read(run / 'platform-check.json') for run in runs]
    assert all(row['status'] in TERMINAL for row in tasks)
    rock = read(PUBLIC / 'rock_production_gate.json')
    assert rock['remaining_active_instances'] == 0
    store = direct_store()
    for run in runs:
        plan = read(run / 'plan.json')
        if 'envelope_key' in plan:
            assert plan['envelope_key'].startswith(plan['prefix']) and not store.object_exists(plan['envelope_key'])
    counts, recommendations = prepare_reports(stopped)
    receipt = archive_evidence(runs)
    write(PUBLIC / 'delivery_archive.json', receipt)
    preflight = read(PUBLIC / 'phase2c1_orchestrator_preflight.json')
    verdict = ('P0 在第 1 轮触发停机。候选 h 和 g 位于检查点临时目录，未处于该轮私有角色运行根内。'
               '挂载检查在角色启动前拦截，完成 0/6 轮。P1、P2、P3 根据指导书均未启动。'
               if stopped else f'P0 完成 {preflight["rounds_completed"]}/6 轮，P1、P2、P3 顺序执行。')
    cell3a = json.dumps(recommendations['cell_3a'], ensure_ascii=False) if recommendations['cell_3a'] else '无'
    cell3b = json.dumps(recommendations['cell_3b'], ensure_ascii=False) if recommendations['cell_3b'] else '无'
    report = (
        '# Phase 2C-Probes 验收简报\n\n'
        'Phase 2C-0（9f81607 + 84a878a）已正式验收并永久只读封存。'
        '本轮沿用原 ROCK 3/3 对照、日志 SHA 和断网降权证据。平台未独立返回运行时 Digest，'
        '按裁定使用固定镜像引用和匹配的 /testbed HEAD 作为补充证据。\n\n'
        f'{verdict}既有 {preflight["historical_regression_passed"]}/162 项回归通过。'
        '[编排预检回执](phase2c1_orchestrator_preflight.json)\n\n'
        '星云控制面直连 ROCK 成功。三台沙箱未通过同时就绪门控，也未取得符合时长要求的证据。'
        '生产裁定采用星云 Podman 与 OSS 缓存镜像。ROCK 活动实例和加密凭据对象均为 0。'
        '[ROCK 门控回执](rock_production_gate.json)\n\n'
        f'Cell 3a 建议名单为{cell3a}。'
        f'Cell 3b 建议名单为{cell3b}。'
        '[候选准入结果](cross_family_admission_recommendations.json)\n\n'
        f'本轮共 {counts["calls"]:,} 次模型调用，含保守预留共 '
        f'{counts["confirmed_plus_retained_reservations"]:,} Token。'
        '旧账本 2,512 行和含预留 24,894,297 Token 经哈希核验。'
        '[Token 汇总](token_summary.json) · [历史完整性](historical_integrity.json)\n\n'
        f'私有 OSS 整包 SHA-256 为 `{receipt["sha256"]}`，已回读核验 {receipt["members"]} 个成员。'
        '本机临时副本已清除。'
        '[OSS 回读回执](delivery_archive.json) · [停机回执](final_process_shutdown.json)\n\n'
        'Phase 2C-1 正式执行仍待人工签发。\n'
    )
    (PUBLIC / 'PHASE2C_PROBES_REPORT.md').write_text(report)
    write(PUBLIC / 'final_process_shutdown.json', {
        'all_nebula_terminal': True, 'nebula_tasks': tasks, 'remaining_rock_instances': 0,
        'remaining_temporary_credential_objects': 0, 'stopped_at_p0': stopped,
        'phase2c1_evolution_authorized': False,
    })
    for run in runs:
        if (run / 'bundle').exists():
            shutil.rmtree(run / 'bundle')
    # Remove this phase's scratch and signed input capabilities only, after
    # every preserved member is in the verified new archive.
    leftovers = [p for p in WORK.iterdir()]
    for path in leftovers:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    assert not any(WORK.iterdir())
    write(PUBLIC / 'local_storage_cleanup.json', {'verified_archive_sha256': receipt['sha256'],
          'remaining_local_work_entries': 0, 'git_lightweight_reports_only': True})


if __name__ == '__main__':
    main()
