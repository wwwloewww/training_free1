"""Publish the aggregate P3 result and emit the receipt-linked LOG.md entry."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collect import REPORTS
from .deliver import REPORT, public_check
from .history import PUBLIC, ROOT, read
from .policy import CLOSED, MICRO, MODEL, BASELINE, V6_GATE, V6_DELIVERY, sealed_gate


def rate(value):
    return '未取得' if value is None else f'{value:.2%}'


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
    summary = (f"{today} Phase 2C-P3 ROCK 加固 v7，星云作业 `{shutdown['task_id']}` "
               f"{shutdown['nebula_status']}，沿用 v6 两波各 6 并发门控 {gate['status']}。"
               f"{MODEL} 官方判分 {scored}/3，Pass@1 {rate(swe['pass_at_1'])}，"
               f"{tokens['calls']} 次调用，共 {tokens['confirmed_tokens']:,} Token，"
               f"未知请求 {tokens['unknown_requests']} 次。")
    assert gate == sealed_gate(PUBLIC / REPORTS[0])
    attempts = telemetry['attempts']
    audit = read(PUBLIC / 'historical_integrity.json')
    platform = audit['platform_audit']
    assert platform['active_jobs'] == platform['replacements'] == 0
    assert len(audit['rock_terminal_checks']) == len(attempts)
    assert all(not item['alive'] for item in audit['rock_terminal_checks'])
    lines = [
        '# Phase 2C-P3 ROCK 加固 v7', '', summary, '',
        f"以 `{BASELINE}` 为基线，提交前通过 {archive['offline_tests_passed']} 项离线测试，"
        f"模型调用为 0。星云作业耗时 {platform['nebula_seconds']:,} 秒，关闭故障转移，全程未重跑。",
        '', '## v6 故障取证与修复', '',
        f"已回读 v6 交付 `{V6_DELIVERY}`，逐项核验外层 334 个和工作包 232 个成员。"
        "星云作业 `01a27f00145533a6a4b949d34a4f8008` 的日志列出 jsonschema 4.24.0。"
        "三份角色输出均已生成，角色 stderr 只有 rootless cgroups 警告。"
        "两个进入 running 的执行器加载了相同的模块，包括 task_start 后才用到的 jsonschema。"
        "v6 没有持久化 broker.failures，平台日志也没有内部异常栈。以下区分实际记录和离线复现。", '',
        "- 位置 2 在 51.922 秒进入 running，记录 TransportHardStop 和本地 HTTP 503。"
        "账本文件头偏移 96 的写入版本号为 3026000。离线使用 [SQLite 3.26.0](https://sqlite.org/releaselog/3_26_0.html) "
        "复现了 `ProbeBroker.dispatch → _dispatch → ProbeLedger.reserve → db.execute` 的故障。"
        "第一条含两个 COUNT FILTER 的查询报 `sqlite3.OperationalError: near \",\": syntax error`。"
        "事务在 INSERT 前回滚，UDS 服务返回 503。"
        "[SQLite 3.30.0](https://sqlite.org/releaselog/3_30_0.html) 才开始支持普通聚合 FILTER。"
        "v7 在同一事务中改用 COUNT(CASE WHEN … THEN 1 END)，保持并发、预留及隔离规则。", '',
        "- 位置 0 在 101.729 秒进入 running，角色记录 RuntimeError。"
        "Coordinator._actor 对非零退出码抛出 `Role stopped; preserve private actor result`。"
        "模块记录表明该角色也已进入请求编码，共用同一不兼容查询。"
        "ROCK 历史显示两者均执行完四条初始化命令。位置 2 停止后查询两次状态。"
        "位置 0 第二次 stop 返回 HTTP 200 的时间为 21:42:22，角色结果在 21:42:23.294 写入，"
        "早于成功返回后必经的 4 秒等待，且中间没有后续状态查询。故障定位到第二次停止请求的处理。"
        "复现表明，native_executor.run_task 的 finally 中若 task_close 被拒绝，"
        "actor.rpc 的 RuntimeError 会覆盖 TransportHardStop，原异常仅在 __context__ 中，"
        "v6 只遍历 `__cause__`。停止响应正文未留存，无法区分应用错误和响应解析错误，也无法确认工具 RPC 状态码。"
        "v7 在宿主机启动并核验环境，task_close 立即撤销访问，收到角色结果后由宿主机回收，"
        "单独记录会话、角色和 broker 故障。", '',
        "- 位置 1 在 v6 连续 3 次 pending 超时。v7 求解与新判分环境单次启动时限 420 秒，"
        "最多尝试 5 次。仅在本会话调用数为 0、错误可重试且前一次回收清零后重试。"
        "权限错误及模型请求均不重试。", '',
        '## 仅执行 Step 2', '',
        f"沿用 v6 门控文件 `{V6_GATE}`。两波各 6/6，活动实例、模型调用及 Token 均为 0。"
        "本次未重新运行门控。三题并发上限为 3，每次预留至少 360,000 Token。"
        "ROCK 启动间隔至少 8 秒，2 CPU、4g 内存、20g 磁盘，vpc-sg-a。"
        "严格验证 HEAD、无新权限、零能力、仅 lo 和零路由。独立判分环境保留原 Git 历史。", '',
        f"Step 2 耗时 {swe['wall_seconds']} 秒，正常完成率 {rate(swe['normal_completion_rate'])}，"
        f"输入缓存命中率 {rate(tokens['cache_hit_rate'])}，"
        f"预留并发峰值 {tokens['max_in_flight_reservations']}/3，"
        f"确认用量 {tokens['confirmed_tokens']:,}/3,000,000，保留预留 {tokens['retained_reservations']:,}，"
        f"超出预留 {tokens['bound_violations']} 次。共尝试启动 {len(attempts)} 个实验。", '',
        '| 题目与冻结 ID | 官方 pytest | 正常完成 | 调用 | Token | 秒 | 判分日志 SHA-256 |',
        '| --- | --- | --- | --- | --- | --- | --- |',
    ]
    names = ('stellarmesh-51', 'pyinaturalist-643', 'pymovements-1408')
    for row, name, case in zip(swe['source_cases'], names, MICRO, strict=True):
        outcome = ('通过' if row['passed'] else '未通过') if row['scored'] else '未判分'
        if row['scored']:
            assert row['grader_log_sha256_verified']
        lines.append(f"| {name} `{case}` | {outcome} | {'是' if row['normally_completed'] else '否'} | "
                     f"{row['calls']} | {row['tokens']:,} | {row['elapsed_seconds']} | "
                     f"`{row.get('grader_log_sha256', '—')}` |")
    assert archive['worker_sha256'] == '5622644cd85e5f7b8d106fa6ca32e6c537a2ca54b341d7c446a995b0ecbd1f6f'
    assert [row['passed'] for row in swe['source_cases']] == [None, True, None]
    assert [a['outcome'] for a in attempts if a['stage'] == 'grader'] == ['pending_timeout'] * 4 + ['running']
    for i in (0, 2):
        failure, = swe['source_cases'][i]['broker_failures']
        assert failure['frames'][-1] == 'provider.py:39:request_bound'
        assert failure['broker_HTTP_status'] == 400 and failure['provider_HTTP_status'] is None
    lines += ['', '## v7 执行结果', '',
              '三个求解环境均首次启动成功。pyinaturalist-643 正常提交，新判分环境连续四次 pending 超时，'
              '每次都回收清零，第五次启动成功。官方 pytest 日志记录 317 passed，原始日志与本地复算一致。'
              '三题中仅一题正常完成并通过判分。按冻结口径，三题未全部判分时 Pass@1 与正常完成率均留空。', '',
              '另两题遇到同一项新限制。第 0 位和第 2 位分别结算 25 和 28 次，'
              '下一次请求在 `provider.py:39` 触发 `ValueError: Request exceeds the documented input ceiling`。'
              '本地代理返回 HTTP 400，执行器以 TransportHardStop 停止。这两次请求均未预留或发往百炼，'
              '未生成可判分提交，未启动判分环境。', '',
              '该检查把 ASCII 转义后的 JSON 字节数加上 4,096 和每条消息 1,024 的预留，与 196,608 上限比较。'
              '第 0 位和第 2 位最后一次成功请求的估值分别为 169,962 和 194,536，'
              '供应商实际输入分别为 15,064 和 14,861 Token。被拒绝请求的具体估值没有留存。'
              '保留单请求限制和总预算，未截断消息、重放请求或重提作业。', '',
              f"共复核 {tokens['settled_sse_verified']} 份 SSE 及账本状态转换，"
              f"缓存命中 {tokens['cached_tokens']:,}/{tokens['prompt_tokens']:,} 个输入 Token。"
              "SDK 重试和自动重试均为 0，温度为 0，启用思考，禁用 fallback 与 store_diff。"]
    lines += ['', '## 准入与归档', '',
              f"ROCK 两波各 6 并发（每台请求 20g）结论为 `{roster['rock']['conclusion']}`。"
              f"MiniMax-M2.5 的 SWE 结论为 `{roster['cell_3a_swe']['conclusion']}`。"
              "四项授权均为 false，未进入 Phase 2C-1。", '',
              f"已复核 {audit['sealed_files']:,} 个历史文件、{audit['oss_objects']:,} 个历史 OSS 对象的元数据和历次交付归档。"
              f"星云活动作业、{shutdown['rock_experiments']} 个实验的活动实例、加密凭据对象和本地工作文件均为 0。"
              "本机按实验核对活动列表，并逐一核对沙箱终态。"
              f"OSS CLI 已完整回读 `{archive['object_suffix']}`，核验外层 {archive['members']} 个成员"
              f"与工作包 {archive['worker_members']} 个成员。交付 SHA-256 为 `{digest}`。"]
    lines += ['', '## 离线复现环境', '',
              '测试使用项目 .venv 和 v7 工作目录下的 local-schema 临时依赖。'
              'jsonschema 版本为 4.24.0。SQLite 3.26.0 由官方 2018 年 amalgamation 的 sqlite3.c 编译为 '
              '`libsqlite326.dylib`，源码 SHA3-256 为 '
              '`72c08830da9b5d1cb397c612c0e870d7f5eb41a323b41aa3d8aa5ae9ccedb2c4`。'
              '测试只使用本地 Unix 套接字和模拟响应。临时依赖未提交至星云，已随本机工作目录清理。'
              '独立复现时将 local-schema 加入 PYTHONPATH，并将 V7_SQLITE326 指向该动态库。']
    REPORT.write_text('\n'.join(lines) + '\n')
    for path in PUBLIC.rglob('*'):
        public_check(path)
    if digest not in (ROOT / 'LOG.md').read_text():
        print(f'- {summary} ROCK 与密文已清零。交付 SHA-256 `{digest}`。')


if __name__ == '__main__':
    main()
