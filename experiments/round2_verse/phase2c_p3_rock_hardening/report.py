"""Publish the aggregate P3 result and append a single receipt-linked line."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collect import REPORTS
from .deliver import REPORT, public_check
from .history import PUBLIC, ROOT, read
from .policy import CLOSED


def fmt(value):
    return '未取得' if value is None else f'{value:.3f}'.rstrip('0').rstrip('.')


def main():
    gate, telemetry, swe = [read(PUBLIC / name) for name in REPORTS]
    tokens, roster, shutdown, archive, cleanup = [read(PUBLIC / (name + '.json')) for name in (
        'token_summary', 'cross_family_final_roster', 'final_process_shutdown',
        'delivery_archive', 'local_storage_cleanup')]
    digest = archive['sha256']
    assert digest == cleanup['verified_delivery_sha256'] and cleanup['remaining_files'] == 0
    assert shutdown['verified_worker_sha256'] == archive['worker_sha256']
    assert shutdown['terminal'] and shutdown['remaining_rock_instances'] == shutdown['remaining_encrypted_objects'] == 0
    assert roster['authorizations'] == CLOSED and archive['nested_worker_members_verified']
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    scored = sum(row['scored'] for row in swe['source_cases'])
    summary = (f"{today} Phase 2C-P3 ROCK 加固，星云作业 {shutdown['nebula_status']}，"
               f"12 并发门控 {gate['status']}，MiniMax-M2.5 官方判分 {scored}/3，"
               f"Pass@1 {fmt(swe['pass_at_1'])}，共 {tokens['calls']} 次调用，"
               f"确认 {tokens['confirmed_tokens']:,} Token，未结算预留 {tokens['retained_reservations']:,} Token。")
    lines = [
        '# Phase 2C-P3 ROCK 加固', '', summary, '',
        f"基线 fcf5985 的 8 个成功启动回合全部闭环，人工豁免重跑 10 局合成对话。"
        f"本次门控调用 {gate['model_calls']} 次，共尝试启动 {telemetry['total_attempts']} 个 ROCK 实验（含求解与评测）。",
        "两个冻结名单有 1 题重合，12 个门控位与 3 个求解位共涉及 14 道不同题目。重合题使用独立实例。",
        f"源域执行状态为 {swe['status']}，正常完成率 {fmt(swe['normal_completion_rate'])}，"
        f"每题平均 {fmt(swe['mean_case_tokens'])} Token，平均用时 {fmt(swe['mean_case_seconds'])} 秒。",
        f"在途峰值 {tokens['max_in_flight_reservations']}/3，含预留共 "
        f"{tokens['confirmed_plus_retained_reservations']:,}/3,000,000 Token，未知请求 {tokens['unknown_requests']} 次。",
        '', '## 跨家族名单', '',
        f"- IMO 执行器为 {'、'.join(roster['cell_3a_imo'])}。",
        f"- 教练为 {'、'.join(roster['cell_3b_coach'])}，备用为 {roster['coach_backup']}。",
        f"- SWE 执行器 MiniMax-M2.5 的结论为 {roster['cell_3a_swe']['conclusion']}。正式进化和封存测试仍未授权。",
        '', f"打包后 {archive['offline_tests_passed']} 项离线测试通过。ROCK 活动实例和密文对象均已清零，"
        f"本阶段工作目录已清理。OSS CLI 回读核验外层 {archive['members']} 个成员与工作包 "
        f"{archive['worker_members']} 个成员。交付 SHA-256 为 `{digest}`。"]
    REPORT.write_text('\n'.join(lines) + '\n')
    for path in PUBLIC.rglob('*'):
        public_check(path)
    log = ROOT / 'LOG.md'
    if digest not in log.read_text():
        with log.open('a') as stream:
            stream.write(f'- {summary} ROCK 与密文已清零。交付 SHA-256 `{digest}`。\n')


if __name__ == '__main__':
    main()
