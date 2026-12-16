"""Publish the aggregate P3 result and emit the receipt-linked LOG.md entry."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collect import REPORTS
from .deliver import REPORT, public_check
from .history import PUBLIC, ROOT, read
from .policy import AUTH, CLOSED, MICRO, MODEL, BASELINE


def rate(value):
    return '未取得' if value is None else f'{value:.2%}'


def fmt(value):
    return '未取得' if value is None else f'{value:.3f}'.rstrip('0').rstrip('.')


def main():
    gate, telemetry, swe = [read(PUBLIC / name) for name in REPORTS]
    tokens, roster, shutdown, archive, cleanup = [read(PUBLIC / (name + '.json')) for name in (
        'token_summary', 'cross_family_final_roster', 'final_process_shutdown',
        'delivery_archive', 'local_storage_cleanup')]
    digest = archive['sha256']
    assert digest == cleanup['verified_delivery_sha256'] and cleanup['remaining_files'] == 0
    assert shutdown['terminal'] and shutdown['remaining_rock_instances'] == shutdown['remaining_encrypted_objects'] == 0
    assert roster['authorizations'] == shutdown['authorizations'] == CLOSED
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    assert shutdown['verified_worker_sha256'] == archive['worker_sha256']
    assert archive['nested_worker_members_verified']
    scored = sum(row['scored'] for row in swe['source_cases'])
    summary = (f"{today} Phase 2C-P3 ROCK 加固 v5，星云作业 `{shutdown['task_id']}` "
               f"{shutdown['nebula_status']}，两波各 6 并发门控 {gate['status']}。"
               f"{MODEL} 官方判分 {scored}/3，Pass@1 {rate(swe['pass_at_1'])}，"
               f"{tokens['calls']} 次调用，共 {tokens['confirmed_tokens']:,} Token，"
               f"未知请求 {tokens['unknown_requests']} 次。")
    attempts = telemetry['attempts']
    capacity = AUTH['rock_gate_capacity']
    audit = read(PUBLIC / 'historical_integrity.json')
    platform = audit['platform_audit']
    assert platform['active_jobs'] == platform['replacements'] == 0
    assert len(audit['rock_terminal_checks']) == len(attempts)
    assert all(not item['alive'] for item in audit['rock_terminal_checks'])
    lines = [
        '# Phase 2C-P3 ROCK 加固 v5', '', summary, '',
        f"以 `{BASELINE}` 为基线，提交前通过 {archive['offline_tests_passed']} 项离线测试，"
        f"模型调用为 0。星云作业耗时 {platform['nebula_seconds']:,} 秒，关闭故障转移，全程未重跑。",
        '', '## v4 启动故障', '',
        '已回读 v4 交付归档及平台诊断包。Rev12 快照和 v4 提交的 298 个文件均未固定 pip 版本。'
        '星云 pytorch260 启动脚本在启用 Dragonfly 后、执行 worker.py 前安装 pip==24.0，'
        '内部默认索引未返回候选版本。日志无法区分服务中断、索引同步或单个节点的访问问题。'
        'v5 提交前从本机确认索引已列出 24.0 的 wheel，保留原算法入口，并在构建时检查依赖文件与版本固定。'
        'v5 日志确认 `Successfully installed pip-24.0`，工作进程成功启动并接收两份独立的 RSA-3072 加密凭据。'
        '控制端随即删除两份密文，工作进程确认删除后才进入门控。',
        '', '## ROCK 门控', '',
        '计划用 12 个门控位和 3 个求解位覆盖 13 道冻结验证题。两道重合题各次执行均须使用新实验和独立目录。'
        'proCAT-503 的上游环境提交使 HEAD 偏离 base_commit，因此第 11 号位改用 stellarmesh-51。'
        '每次启动均要求 `HEAD == base_commit`。每个位置最多启动 3 次，单次时限 420 秒。'
        '只有两波都通过且回收清零后，才允许对冻结的三道题调用模型和执行官方 pytest 判分。',
        '', '| 波次 | 结果 | 同时存活并完成核验 | 启动尝试 | pending 超时 | 瞬时错误 | 重新分配 | 清理后活动实例 |',
        '| --- | --- | --- | --- | --- | --- | --- | --- |',
    ]
    for i in range(AUTH['rock_waves']):
        if i >= len(gate['waves']):
            lines.append(f'| {i} | 未启动 | — | 0 | 0 | 0 | 0 | — |')
            continue
        wave = gate['waves'][i]
        group = [a for a in attempts if a.get('wave') == i]
        lines.append(f"| {i} | {wave['status']} | {wave['simultaneous_verified']}/{capacity} | {len(group)} | "
                     f"{sum(a['outcome']=='pending_timeout' for a in group)} | "
                     f"{sum(a['outcome']=='transient' for a in group)} | "
                     f"{sum(a['attempt']>1 for a in group)} | {wave['remaining_active_instances']} |")
    lines += ['', f"门控调用 {gate['model_calls']} 次，消耗 {gate['tokens']} Token。"
              f"本次共尝试启动 {len(attempts)} 个 ROCK 实验。"]
    pending = [a for a in attempts if a['outcome'] == 'pending_timeout']
    running = [a for a in attempts if a['outcome'] == 'running']
    submissions = sorted(a['submitted_monotonic'] for a in attempts if a['submitted_monotonic'] is not None)
    if len(submissions) > 1:
        gap = min(b - a for a, b in zip(submissions, submissions[1:]))
        lines += ['', f"最短提交间隔 {gap:.3f} 秒。{len(pending)} 次 pending 超时中，"
                  f"{sum(a['reclaimed_verified_zero'] for a in pending)} 次回收后核验为零。"
                  f"共 {len(running)} 次进入 running，其中 {sum(a['attempt'] > 1 for a in running)} 次来自重新分配。"]
    observed = [a['auto_clear_seconds'] for a in attempts if a['stage'] == 'gate']
    slots = [slot for wave in gate['waves'] for slot in wave['slots']]
    for slot in slots:
        observed.extend([slot['auto_clear_seconds'], slot.get('final_auto_clear_seconds')])
    seconds = [s for s in observed if type(s) in (int, float)]
    span = f'{min(seconds)} 至 {max(seconds)} 秒' if seconds else '未取得'
    assert all(a['disk_requested'] == '20g' for a in attempts if a['submitted_monotonic'] is not None)
    lines += ['', f"门控请求自动清理时间 4,200 秒，允许范围为 3,600 至 4,500 秒，全部数值观测范围为 {span}。",
              f"有 {sum(a['lifetime_repolls'] > 0 for a in attempts)} 次启动因生命周期字段缺失而追加轮询。"
              "每 3 秒复查，最多等待 30 秒，计入 420 秒启动时限。清理核验时限为 180 秒。",
              f"所有启动均请求 disk='20g'。平台状态确认 20g 的次数为 "
              f"{sum(a['disk_observed'] == '20g' for a in attempts)}/{len(attempts)}。", '']
    if gate['status'] == 'failed':
        rejected = [p for p in slots if p['step'] == 'verify_live' and p['error_type'] == 'PermissionError'
                    and p['auto_clear_seconds'] is not None and p['auto_clear_seconds'] > 4500]
        if rejected:
            starts = {a['slot']: a for a in running if a['stage'] == 'gate'}
            assert len(starts) == len(slots) == capacity
            assert all(p['step'] in ('verify_live', 'verified_barrier') for p in slots)
            last = max(a['submitted_monotonic'] + a['elapsed_seconds'] for a in starts.values())
            lines += ['### 第 0 波的复查结果', '',
                      '六个位置最终均进入 running，并在集合前通过首次生命周期、HEAD、权限、隔离和 Git 基线检查。'
                      f'集合后有 {len(rejected)} 个位置的自动清理时间超过上限，触发 PermissionError，未重试。'
                      '其余位置在等待全组核验时退出。第 1 波与模型验证均未启动。', '',
                      '| 位置 | 成功启动序号 | 初始秒数 | 复查秒数 | 增量 | 比最后一个位置提前就绪的秒数 |',
                      '| --- | --- | --- | --- | --- | --- |']
            for p in slots:
                a = starts[p['slot']]
                before, after = a['auto_clear_seconds'], p['auto_clear_seconds']
                lead = last - (a['submitted_monotonic'] + a['elapsed_seconds'])
                lines.append(f"| {p['slot']} | {a['attempt']} | {before:g} | {after:g} | {after-before:g} | {lead:.1f} |")
            lines += ['', '表中就绪时间取首次返回有效时长的 running 观测。时长增量与提前就绪时间相差约 14–16 秒，'
                      '符合等待期间自动停止时间向后移动的表现。客户端在缺少直接时长字段时会用 '
                      '`auto_stop_time - start_time` 计算时长。日志未记录各次取值所用的原始字段，'
                      '无法据此确认平台是否续期。此次保留了严格的 4,500 秒上限。', '']
        waiting = sum(p['step'] == 'ready_barrier' for p in slots)
        missing = [str(p['slot']) for p in slots if p['step'] == 'lifecycle' and p['auto_clear_seconds'] is None]
        exhausted = [str(a['slot']) for a in pending if a['attempt'] == AUTH['rock_max_start_attempts']]
        if missing:
            lines.append(f"位置 {', '.join(missing)} 已进入 running，但未取得可用的 auto_clear_seconds，"
                         "在生命周期核验时停止，未重试。")
        if exhausted:
            lines.append(f"位置 {', '.join(sorted(exhausted, key=int))} 的第三次启动仍在 pending 时超时。")
        if waiting:
            lines.append(f"{waiting} 个位置已通过生命周期、HEAD、权限、隔离和 Git 基线检查，"
                         "在等待全部位置就绪时退出。")
        for a in pending:
            if not a['reclaimed_verified_zero']:
                lines.append(f"位置 {a['slot']} 第 {a['attempt']} 次尝试未能即时确认回收清零。"
                             "工作端最终清点及本机按实验逐一复查均为零。")
        lines += ["所有 pending 超时均发生在模型调用之前。现有数据无法确定这些超时的底层原因。", ""]
    for wave in gate['waves']:
        for slot in wave['slots']:
            if not slot['live']:
                lines.append(f"- 波次 {slot['wave']}，位置 {slot['slot']}，"
                             f"`{slot['step']}` 出现 `{slot['error_type']}`。")
    lines += ['', '## MiniMax-M2.5 源域验证', '',
              '官方判分仅统计真实执行结果。未启动的题目没有通过或失败判定，耗时和比率均无观测值。' if not swe['source_cases'] else '',
              f"状态为 {swe['status']}，正常完成率 {rate(swe['normal_completion_rate'])}，"
              f"输入缓存命中率 {rate(tokens['cache_hit_rate'])}，"
              f"并发验证总耗时为 {fmt(swe.get('wall_seconds'))}{' 秒' if 'wall_seconds' in swe else ''}。"
              f"在途峰值 {tokens['max_in_flight_reservations']}/3，确认用量 {tokens['confirmed_tokens']:,}/3,000,000 Token，"
              f"未结算预留 {tokens['retained_reservations']:,} Token，超出预留上限 {tokens['bound_violations']} 次。",
              '', '| 冻结验证题 | 判分 | 正常完成 | 调用 | Token | 秒 |', '| --- | --- | --- | --- | --- | --- |']
    for i, case in enumerate(MICRO):
        if not swe['source_cases']:
            lines.append(f'| `{case}` | 未启动 | — | 0 | 0 | — |')
            continue
        row = swe['source_cases'][i]
        outcome = ('通过' if row['passed'] else '未通过') if row['scored'] else row.get('error_type', '未判分')
        lines.append(f"| `{case}` | {outcome} | {'是' if row['normally_completed'] else '否'} | "
                     f"{row['calls']} | {row['tokens']:,} | {row['elapsed_seconds']} |")
    lines += ['', '## 准入与归档', '',
              f"ROCK 两波各 6 并发（每台请求 20g）结论为 `{roster['rock']['conclusion']}`。"
              f"MiniMax-M2.5 的 SWE 结论为 `{roster['cell_3a_swe']['conclusion']}`。"
              "四项授权均为 false，未进入 Phase 2C-1。", '',
              f"已复核 {audit['sealed_files']:,} 个历史文件、{audit['oss_objects']:,} 个历史 OSS 对象的元数据和历次交付归档。"
              f"星云活动作业、{shutdown['rock_experiments']} 个实验的活动实例、加密凭据对象和本地工作文件均为 0。"
              "本机按实验核对活动列表，并逐一核对沙箱终态。"
              f"OSS CLI 已完整回读 `{archive['object_suffix']}`，核验外层 {archive['members']} 个成员"
              f"与工作包 {archive['worker_members']} 个成员。交付 SHA-256 为 `{digest}`。"]
    REPORT.write_text('\n'.join(lines) + '\n')
    for path in PUBLIC.rglob('*'):
        public_check(path)
    if digest not in (ROOT / 'LOG.md').read_text():
        print(f'- {summary} ROCK 与密文已清零。交付 SHA-256 `{digest}`。')


if __name__ == '__main__':
    main()
