"""Publish the aggregate P3 result and emit the receipt-linked LOG.md entry."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collect import REPORTS
from .deliver import REPORT, public_check
from .history import PUBLIC, ROOT, read
from .policy import CLOSED, MICRO, MODEL, BASELINE, V6_GATE, CALIBRATION, pinned, sealed_gate


def main():
    gate, telemetry, swe = [read(PUBLIC / name) for name in REPORTS]
    tokens, roster, shutdown, archive, cleanup = [read(PUBLIC / (name + '.json')) for name in (
        'token_summary', 'cross_family_final_roster', 'final_process_shutdown',
        'delivery_archive', 'local_storage_cleanup')]
    cal = pinned(PUBLIC / 'request_bound_calibration.json', CALIBRATION)
    ratios = cal['safety_ratio']
    digest = archive['sha256']
    assert digest == cleanup['verified_delivery_sha256'] and cleanup['remaining_files'] == 0
    assert shutdown['terminal'] and shutdown['remaining_rock_instances'] == shutdown['remaining_encrypted_objects'] == 0
    assert roster['authorizations'] == shutdown['authorizations'] == CLOSED
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    assert archive['worker_artifact_status'] == 'absent_before_entry'
    assert archive['nested_platform_members_verified'] and archive['worker_sha256'] is None
    assert gate == sealed_gate(PUBLIC / REPORTS[0])
    assert not telemetry['attempts'] and not shutdown['both_received']
    audit = read(PUBLIC / 'historical_integrity.json')
    platform = audit['platform_audit']
    failure = read(PUBLIC / 'bootstrap_failure.json')
    assert platform['active_jobs'] == platform['distinct_envelopes'] == failure['step2_attempts'] == 0
    assert platform['preentry_retries'] == 1 and platform['identical_source_manifest']
    first, retry = failure['first_attempt'], failure['retry']
    assert first == platform['first_attempt'] and retry['task_id'] == shutdown['task_id']
    assert tokens['calls'] == tokens['confirmed_tokens'] == tokens['unknown_requests'] == tokens['bound_violations'] == 0
    assert swe['status'] == 'not_started' and swe['pass_at_1'] is swe['normal_completion_rate'] is None
    summary = (f"{today} Phase 2C-P3 ROCK 加固 v8。{archive['offline_tests_passed']} 项离线测试全部通过。"
               f"v7 的 {cal['count']} 次真实请求校准无低估、无预留违规。沿用 v6 的 12/12 门控。"
               f"星云首次提交 `{first['task_id']}` 和唯一重试 `{retry['task_id']}` 均为 FAILED，"
               "调度器分别无法安装 pip 24.0 和 tornado 6.1。两次均未进入 worker.py。"
               f"{MODEL} 未执行 Step 2，官方判分 0/3，Pass@1 与正常完成率无观测值，SWE 未准入。")
    lines = [
        '# Phase 2C-P3 ROCK 加固 v8', '', summary, '',
        f"以 `{BASELINE}` 为基线。每次提交前均在项目 .venv 中对打包代码执行离线测试，模型调用为 0。",
        '', '## 平台启动与止损', '',
        '| 提交 | Nebula 作业 | 状态 | 平台耗时 | 调度器报错 |',
        '| --- | --- | --- | --- | --- |',
    ]
    for label, row in zip(('首次', '唯一重试'), (first, retry), strict=True):
        assert row['status'] == 'FAILED' and not row['worker_entry'] and row['oss_prefix_empty']
        lines.append(f"| {label} | `{row['task_id']}` | {row['status']} | {row['seconds']} 秒 | "
                     f"`{row['scheduler_error']}` |")
    lines += [
        '', "两次均关闭故障转移。调度器以 1 退出，工作容器尚在安装依赖，收到 SIGTERM 后以 143 退出。"
        "首次确认未进入 worker.py、未交接凭据、无 ROCK 或模型调用后，沿用相同的源文件清单，"
        "使用独立前缀与新随机数重提一次。重试后停止提交。两个运行前缀均为空。",
        '', '## v7 的 86 次请求校准', '',
        f"交付 SHA-256 为 `{cal['v7_delivery_sha256']}`。逐条验证账本、HTTP 请求哈希和原始 SSE，"
        f"共 {cal['count']} 条已结算记录。按默认空格的 ASCII JSON 估算，用紧凑 JSON 校验传输哈希。"
        f"输入估值采用 `{cal['wire_ceiling_policy']}`，预留采用 `{cal['reservation_policy']}`。"
        "输入上限为 196,608。", '',
        f"估值与实际输入的比值最小为 {ratios['min']:.6f}，中位数为 {ratios['median']:.6f}，"
        f"最大为 {ratios['max']:.6f}。最大实际输入 {cal['max_actual_prompt_tokens']:,}，"
        f"最大估值 {cal['max_input_upper']:,}。输入估值未严格超过实测值的请求有 {cal['under_estimates']} 条，"
        f"预留未严格超过实测总量的请求有 {cal['bound_violations']} 条。该结果仅覆盖已结算的请求。", '',
        '## Step 2 与准入结论', '',
        f"沿用封存的 v6 门控 `{V6_GATE}`。两波各 6/6，磁盘 20g，ROCK 容量 6，"
        f"结论为 `{roster['rock']['conclusion']}`。v8 未重跑门控。"
        f"{MODEL} SWE 结论为 `{roster['cell_3a_swe']['conclusion']}`。缺少官方成绩，无法评价解题能力。", '',
        '| 冻结题目 | 官方 pytest | 调用 | Token | 耗时 | 判分日志 SHA-256 |',
        '| --- | --- | --- | --- | --- | --- |',
    ]
    names = ('stellarmesh-51', 'pyinaturalist-643', 'pymovements-1408')
    for row, name, case in zip(swe['source_cases'], names, MICRO, strict=True):
        assert not row['scored'] and row['passed'] is row['pytest_counts'] is row['grader_log_sha256'] is None
        lines.append(f"| {name} `{case}` | 未运行 | {row['calls']} | {row['tokens']} | — | — |")
    lines += [
        '', "模型调用为 0，Token 用量 0/3,000,000，未知请求和预留违规均为 0。"
        "没有 Step 2 耗时、缓存命中率、SQLite 结算账本或判分日志。四项授权均为 false，未进入 Phase 2C-1。",
        '', '## 归档核验', '',
        f"已复核 {audit['sealed_files']:,} 个封存文件及 {audit['oss_objects']:,} 个历史 OSS 对象的元数据。"
        "两个作业均已终止，未启动 ROCK 实验，没有生成加密信封，本机工作文件剩余 0。"
        "两次均未产生工作进程归档。交付包含提交清单、离线测试记录、平台日志摘要及哈希。"
        f"OSS CLI 完整回读 `{archive['object_suffix']}`，核验外层 {archive['members']} 个成员和"
        f"内层平台诊断包 {archive['platform_members']} 个成员。交付 SHA-256 为 `{digest}`。"]
    lines += ['', '## 离线复现环境', '',
              '测试使用项目 .venv 和 v8 工作目录下的 local-schema 临时依赖。'
              'jsonschema 版本为 4.24.0。SQLite 3.26.0 由官方 2018 年 amalgamation 的 sqlite3.c 编译为 '
              '`libsqlite326.dylib`，源码 SHA3-256 为 '
              '`72c08830da9b5d1cb397c612c0e870d7f5eb41a323b41aa3d8aa5ae9ccedb2c4`。'
              '测试只使用本地 Unix 套接字和模拟响应。临时依赖未提交至星云，已随本机工作目录清理。'
              '独立复现时将 local-schema 加入 PYTHONPATH，并将 V8_SQLITE326 指向该动态库。']
    REPORT.write_text('\n'.join(lines) + '\n')
    for path in PUBLIC.rglob('*'):
        public_check(path)
    if digest not in (ROOT / 'LOG.md').read_text():
        print(f"- {summary} 模型调用及 Token 均为 0，星云、ROCK、密文与本机工作文件清零，"
              f"四项授权均为 false。交付 SHA-256 `{digest}`。见 [v8 报告]({REPORT.relative_to(ROOT)})。")


if __name__ == '__main__':
    main()
