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
    if gate['status'] == 'not_run':
        failure = read(PUBLIC / 'bootstrap_failure.json')
        assert failure['task_id'] == shutdown['task_id'] and failure['status'] == 'FAILED'
        assert not failure['worker_started'] and not failure['handoff_started']
        assert not gate['waves'] and telemetry['attempts'] == swe['source_cases'] == []
        assert tokens['calls'] == tokens['confirmed_tokens'] == tokens['unknown_requests'] == 0
        assert archive['nested_worker_members_verified'] is None and archive['nested_platform_members_verified']
        assert archive['all_member_sha256_verified'] and archive['oss_cli_full_readback_verified']
        summary = (f"{today} Phase 2C-P3 ROCK 加固 v4，星云作业 `{shutdown['task_id']}` FAILED。"
                   "平台安装 `pip==24.0` 时退出，未执行 worker.py。两波 ROCK 门控及三题官方判分均未启动，"
                   "模型调用和 Token 均为 0。未重跑，四项授权均为 false。")
        lines = [
            '# Phase 2C-P3 ROCK 加固 v4', '', summary, '',
            f"基线为 `{BASELINE}`。提交包通过 {archive['offline_tests_passed']} 项离线测试，模型调用为 0。",
            '', '## 平台启动失败', '',
            f"星云共查到 1 个同名作业，耗时 {failure['duration_seconds']} 秒，故障转移次数上限为 0。"
            f"唯一一次容器启动以退出码 1 结束。标准错误记录为 `{failure['error']}`。",
            "控制端未收到工作进程状态，未开始双密钥交接。运行前缀下没有状态文件或工作包。"
            "平台日志未说明安装源为何没有返回匹配版本。", '',
            '## ROCK 与 MiniMax-M2.5', '',
            "计划对冻结的 12 道 val 题连续执行两波六并发检查，每台请求 2 CPU、4g 内存和 20g 磁盘。"
            "自动清理时间设为 4,200 秒，缺失时在 360 秒启动时限内每 3 秒复查，最多等 30 秒。"
            "回收核验时限为 180 秒。以上行为仅通过离线测试，本次没有实测值。", '',
            '| 波次 | 位置 | 结果 | 启动尝试 | pending 超时 | 瞬时错误 | 重新分配 |',
            '| --- | --- | --- | --- | --- | --- | --- |',
            '| 0 | 0–5 | 未启动 | 0 | 0 | 0 | 0 |', '| 1 | 6–11 | 未启动 | 0 | 0 | 0 |', '',
            "门控未通过，未开放模型调用。官方 pytest 判分覆盖 0/3，Pass@1、正常完成率、缓存命中率和"
            "验证耗时均无观测值。确认用量 0/3,000,000 Token，未知请求与超出预留上限次数均为 0。"
            "零用量依据为启动失败和凭据未交接，本次未生成 SQLite 账本。", '',
            '| 冻结验证题 | 结果 | 调用 | Token |', '| --- | --- | --- | --- |',
            *(f'| `{case}` | 未启动 | 0 | 0 |' for case in MICRO), '',
            f"ROCK（6 并发、20g）为 `{roster['rock']['conclusion']}`，"
            f"MiniMax-M2.5 为 `{roster['cell_3a_swe']['conclusion']}`。本次无法评估两者的实际表现。"
            "未启动 Phase 2C-1。", '', '## 归档与清理', '',
            "星云活动作业、ROCK 实验和活动实例、加密凭据对象及本地工作文件均为 0。",
            f"OSS CLI 已全量回读 `{archive['object_suffix']}`，核验 {archive['members']} 个成员及"
            f"平台诊断包的 {archive['platform_members']} 个成员。没有工作进程产物，无法核验嵌套工作包。",
            f"交付 SHA-256 为 `{digest}`。"]
        REPORT.write_text('\n'.join(lines) + '\n')
        for path in PUBLIC.rglob('*'):
            public_check(path)
        if digest not in (ROOT / 'LOG.md').read_text():
            print(f'- {summary} 交付 SHA-256 `{digest}`。')
        return
    assert shutdown['verified_worker_sha256'] == archive['worker_sha256']
    assert archive['nested_worker_members_verified']
    scored = sum(row['scored'] for row in swe['source_cases'])
    summary = (f"{today} Phase 2C-P3 ROCK 加固 v4，星云作业 `{shutdown['task_id']}` "
               f"{shutdown['nebula_status']}，两波各 6 并发门控 {gate['status']}。"
               f"{MODEL} 官方判分 {scored}/3，Pass@1 {rate(swe['pass_at_1'])}，"
               f"{tokens['calls']} 次调用，共 {tokens['confirmed_tokens']:,} Token，"
               f"未知请求 {tokens['unknown_requests']} 次。")
    attempts = telemetry['attempts']
    capacity = AUTH['rock_gate_capacity']
    lines = [
        '# Phase 2C-P3 ROCK 加固 v4', '', summary, '',
        f"以 `{BASELINE}` 为基线，提交前通过 {archive['offline_tests_passed']} 项离线测试，"
        "模型调用为 0。星云单作业关闭故障转移，全程未重跑。",
        '', '## ROCK 门控', '',
        '计划用 12 个门控位和 3 个求解位覆盖 13 道冻结验证题。两道重合题各次执行均须使用新实验和独立目录。'
        'proCAT-503 的上游环境提交使 HEAD 偏离 base_commit，因此第 11 号位改用 stellarmesh-51。'
        '每次启动均要求 `HEAD == base_commit`。',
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
    lines += ['', f"门控请求自动清理时间 4,200 秒，允许范围为 3,600 至 4,500 秒，有效数值观测范围为 {span}。",
              f"有 {sum(a['lifetime_repolls'] > 0 for a in attempts)} 次启动因生命周期字段缺失而追加轮询。"
              "每 3 秒复查，最多等待 30 秒，计入 360 秒启动时限。清理核验时限为 180 秒。",
              f"所有启动均请求 disk='20g'。平台状态确认 20g 的次数为 "
              f"{sum(a['disk_observed'] == '20g' for a in attempts)}/{len(attempts)}。", '']
    if gate['status'] == 'failed':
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
        lines += ["本次未能连续两波各验证 6 个同时存活的实例。仅凭 pending 超时无法确定平台并发上限或磁盘配额是否为瓶颈。", ""]
    for wave in gate['waves']:
        for slot in wave['slots']:
            if not slot['live']:
                lines.append(f"- 波次 {slot['wave']}，位置 {slot['slot']}，"
                             f"`{slot['step']}` 出现 `{slot['error_type']}`。")
    lines += ['', '## MiniMax-M2.5 源域验证', '',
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
              f"星云活动作业、{shutdown['rock_experiments']} 个实验的活动实例、加密凭据对象和本地工作文件均为 0。"
              f"OSS CLI 已完整回读 `{archive['object_suffix']}`，核验外层 {archive['members']} 个成员"
              f"与工作包 {archive['worker_members']} 个成员。交付 SHA-256 为 `{digest}`。"]
    REPORT.write_text('\n'.join(lines) + '\n')
    for path in PUBLIC.rglob('*'):
        public_check(path)
    if digest not in (ROOT / 'LOG.md').read_text():
        print(f'- {summary} ROCK 与密文已清零。交付 SHA-256 `{digest}`。')


if __name__ == '__main__':
    main()
