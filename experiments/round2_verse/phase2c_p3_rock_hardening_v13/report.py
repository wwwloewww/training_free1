"""Render audited Step 2 measurements and emit a LOG.md line for append-only publication."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collect import REPORTS
from .control import PIP_ENV
from .deliver import REPORT, public_check
from .history import PUBLIC, ROOT, read
from .policy import BASELINE, CALIBRATION, CLOSED, MICRO, MODEL, V6_GATE, V12_DELIVERY, pinned, sealed_gate


def rate(value):
    return '未取得' if value is None else f'{value:.2%}'


def main():
    gate, telemetry, swe = [read(PUBLIC / name) for name in REPORTS]
    usage, roster, final, archive, cleanup, history = [read(PUBLIC / (name + '.json')) for name in (
        'token_summary', 'cross_family_final_roster', 'final_process_shutdown',
        'delivery_archive', 'local_storage_cleanup', 'historical_integrity')]
    calibration = pinned(PUBLIC / 'request_bound_calibration.json', CALIBRATION)
    platform = history['platform_audit']
    assert history['after_execution'] and history['status'] == 'passed'
    assert gate == sealed_gate(PUBLIC / REPORTS[0])
    assert roster['authorizations'] == final['authorizations'] == CLOSED
    assert archive['sha256'] == cleanup['verified_delivery_sha256'] and cleanup['remaining_files'] == 0
    assert archive['worker_sha256'] == final['verified_worker_sha256'] and archive['nested_worker_members_verified']
    assert final['terminal'] and final['remaining_rock_instances'] == final['remaining_encrypted_objects'] == 0
    assert platform['active_jobs'] == platform['step2_retries'] == final['active_nebula_jobs'] == 0
    assert platform['preentry_retries'] <= 1 and platform['algo'] == 'pytorch260'
    assert all(item['pip'] == '24.0' and item['tornado'] == '6.1'
               for item in platform['bootstrap'].values())
    assert final['remaining_keychain_items'] == final['remaining_work_files'] == 0
    if final['both_received']:
        assert platform['distinct_envelopes'] == 2
        assert final['engine_config_mode'] == '0644' and final['engine_config_readable']
        engine = '容器内确认 `containers-stage1a.conf` 权限为 0644，verse_engine 可读，rootless Podman 初始化成功。'
    else:
        failure = read(PUBLIC / 'setup_failure.json')
        assert failure['step2_attempts'] == platform['distinct_envelopes'] == 0
        engine = f"工作进程在 `{failure['setup_command']}` 退出，未交接凭据。"
    preflight = read(PUBLIC / 'kimi_contract_preflight.json')
    attempts = telemetry['attempts']
    assert len(history['rock_terminal_checks']) == len(attempts) == final['rock_experiments']
    assert all(not item['alive'] for item in history['rock_terminal_checks'])
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    cases = swe['source_cases']
    scored = sum(row['scored'] for row in cases)
    detail = ''
    events = preflight.get('events', [])
    cache = rate(usage['cache_hit_rate'])
    if usage['cached_tokens'] is not None and usage['prompt_tokens']:
        cache += f"（{usage['cached_tokens']}/{usage['prompt_tokens']}）"
    spacing = (f"实测最短间隔为 {usage['observed_min_interval']:.3f} 秒。"
               if usage.get('verified_intervals') else "实际请求不足两次，无法测量间隔。")
    if preflight['status'] == 'failed' and events:
        last = events[-1]
        reason = ''
        if (last['http_status'] == 400 and last['episode'] == 'a-check'
                and (last.get('diagnostic') or '').startswith('The product is not activated')):
            assert not preflight['temperature_zero_accepted'] and not preflight['temperature_waiver_used']
            reason = '百炼返回产品未开通，无法确认温度 0 是否受支持，未触发温度豁免。'
        detail = (f"Stage A 在 {last['episode']} 停止，HTTP {last['http_status']}。"
                  f"{reason}未启动 ROCK、Stage B 或官方 pytest，未重试。")
        assert swe['status'] == 'not_started' and not attempts
    summary = (f"{today} Phase 2C-P3 ROCK 加固 v13，{archive['offline_tests_passed']} 项离线测试通过。"
               f"沿用 v6 的 12/12 门控与 v8 校准。星云作业 `{final['task_id']}` "
               f"终态为 {final['nebula_status']}。{detail}{MODEL} 官方判分 {scored}/3，Pass@1 {rate(swe['pass_at_1'])}，"
               f"正常完成率 {rate(swe['normal_completion_rate'])}，{usage['calls']} 次调用，"
               f"确认 {usage['confirmed_tokens']:,} Token，未知请求 {usage['unknown_requests']} 次，"
               f"预留违规 {usage['bound_violations']} 次。SWE 结论为 `{roster['cell_3a_swe']['conclusion']}`。")
    lines = [
        '# Phase 2C-P3 ROCK 加固 v13', '', summary, '',
        '## Step 2 运行条件', '',
        f"基线 `{BASELINE}`。v12 交付 SHA-256 为 `{V12_DELIVERY}`。"
        f"沿用 v6 门控 `{V6_GATE}`，两波各 6/6，未重跑门控。"
        "ImperialCollegeLondon__proCAT-503 的 HEAD 与 base_commit 不一致，继续隔离。", '',
        f"星云采用 `--algo_name {platform['algo']}` 和 `--sys_env {PIP_ENV}`。"
        "调度器与工作容器均安装 pip 24.0 和 tornado 6.1。"
        f"{engine} 作业耗时 {platform['nebula_seconds']} 秒，入口前重试 {platform['preentry_retries']} 次，"
        "进入 worker.py 后未重跑。", '',
        f"复核 v7 的 {calibration['count']} 条已结算请求，使用 v8 校准文件 `{CALIBRATION}`。"
        f"输入估值为 `{calibration['wire_ceiling_policy']}`，上限 1,048,576，推理预留 204,800，每次至少预留 360,000。"
        "Stage A 串行，Stage B 求解并发上限为 3，API 并发上限为 2，两阶段共用 5.0 秒请求启动间隔，角色侧温度为 0，开启思考，禁用 fallback 和 store_diff，SDK 和自动重试均为 0。", '',
        "每次求解和判分均要求新建 ROCK 实例，验证 HEAD == base_commit。"
        "隔离要求为 65534:65534，NoNewPrivs=1，能力全零，仅有 lo，路由数为 0。", '',
        '## Stage A 原生工具与参数检查', '',
        f"百炼 GET /models 列出 `{MODEL}`，使用此精确 ID。"
        "首次请求启用 enable_thinking 和 SSE，要求 include_usage，max_tokens 为 4096。"
        f"{spacing}", '',
        f"结果为 {preflight['status']}，调用 {preflight['calls']} 次，确认用量 {preflight['tokens']:,}/100,000。"
        f"上游温度 {preflight['upstream_temperature']}，温度豁免 {preflight['temperature_waiver_used']}，"
        f"工具对话 {len(preflight['dialogs'])}/2。诊断为 {preflight.get('failure', '无')}。", '',
        *[f"- {e['episode']} 收到 HTTP {e['http_status']}，上游温度 {e['upstream_temperature']}，"
          f"状态 {e['state']}，结束原因 {e['finish_reason'] or '未返回'}，"
          f"用量 {e['tokens'] if e['tokens'] is not None else '未知'}，耗时 {e['elapsed_seconds']} 秒。" for e in events],
        '', '## Stage B 官方判分', '',
        '| 题目 | Pass@1 | pytest 通过/总数 | 正常完成 | 调用 | Token | 秒 | 判分日志 SHA-256 |',
        '| --- | --- | --- | --- | --- | --- | --- | --- |',
    ]
    names = ('stellarmesh__stellarmesh-51', 'niconoe__pyinaturalist-643', 'aeye-lab__pymovements-1408')
    for row, name, case in zip(cases, names, MICRO, strict=True):
        counts = row.get('pytest_counts')
        tests = '—'
        if row['scored']:
            assert counts and row['grader_log_sha256_verified']
            total = sum(n for k, n in counts.items() if k != 'warning')
            tests = f"{counts.get('passed', 0)}/{total}"
        lines.append(f"| {name} `{case}` | {rate(row['passed'])} | {tests} | {rate(row['normally_completed'])} | "
                     f"{row['calls']} | {row['tokens']} | {row['elapsed_seconds'] or '—'} | "
                     f"{row.get('grader_log_sha256') or '—'} |")
    if scored < len(cases):
        lines += ['', '三题须全部取得官方判分才能计算总体 Pass@1 和正常完成率。本次两项均留空。']
        for row, name in zip(cases, names, strict=True):
            diagnostic = row.get('failure_diagnostic', {})
            if diagnostic.get('reason') == 'truncated_completion':
                lines += ['', f"{name} 的最后一次请求收到百炼 HTTP 200，生成 4,096 Token 后以 length 结束。"
                          "本地代理拒绝截断结果并返回 HTTP 400，未启动判分。"]
            if diagnostic.get('reason') == 'rock_stop_application_error_on_grader_exit':
                lines += ['', f"{name} 正常完成求解。首个判分实例等待就绪超时并已回收。"
                          "第二个判分实例退出时 ROCK stop 返回应用错误，导致判分日志未能保存。无法核验分数。"]
            for failure in row.get('broker_failures', []):
                if failure.get('reason') == 'local_input_ceiling_exceeded':
                    lines += ['', f"{name} 在 {row['calls']} 次请求结算后，下一次请求的输入估值超过 "
                              f"{failure['input_ceiling']:,}。本地代理返回 HTTP 400，未向模型服务发送该次请求。"
                              "求解中止，未进入官方判分。总预算未耗尽，进入工作进程后未重试。"]
    lines += [
        '', 'pytest 总数按官方摘要统计，排除警告。Pass@1 按冻结判分器的解决标准计算。', '',
        f"Stage B 墙钟时间为 {swe['wall_seconds'] or '—'} 秒。确认用量 {usage['confirmed_tokens']:,}/3,000,000 Token，"
        f"未释放的预留为 {usage['retained_reservations']:,} Token，含预留的预算占用为 "
        f"{usage['confirmed_plus_retained_reservations']:,} Token。提示缓存命中率{cache}。", '',
        '## 跨家族准入与回收', '',
        f"MiniMax-M2.5 的 SWE 结论保留为 not_admitted。Cell 3a SWE 的 {MODEL} 结论为 `{roster['cell_3a_swe']['conclusion']}`。"
        f"Cell 3a IMO 为 {', '.join(roster['cell_3a_imo'])}。Cell 3b 教练为 {', '.join(roster['cell_3b_coach'])}，"
        f"备用教练为 {roster['coach_backup']}。ROCK 容量 6、20g 结论为 `{roster['rock']['conclusion']}`。"
        "四项授权均为 false，未启动 Phase 2C-1。", '',
        f"复核 {history['sealed_files']:,} 个封存文件和 {history['oss_objects']:,} 个历史 OSS 对象。"
        f"活动作业、{len(attempts)} 个 ROCK 实验的活动实例、加密信封、本轮钥匙串新增项和本轮本机工作文件均为 0。"
        f"OSS CLI 完整回读 `{archive['object_suffix']}`，核验外层 {archive['members']} 个成员及"
        f"工作包 {archive['worker_members']} 个成员。交付 SHA-256 为 `{archive['sha256']}`。", '',
        '## 离线测试', '',
        f"umask 077 下通过 pytest {archive['offline_tests_passed']} 项，提交包通过 {archive['bundled_tests_passed']} 项，"
        f"归档前复验 {archive['postrun_offline_tests_passed']} 项。使用项目 .venv 和临时 local-schema，"
        "包含 jsonschema 4.24.0、pytest 8.4.2 及 SQLite 3.26.0 动态库。"
        "设置 V13_SQLITE326 指向 libsqlite326.dylib，PYTHONPATH 指向 local-schema，"
        "TMPDIR 指向本轮工作目录，运行 `python -m pytest -v -p no:cacheprovider -o consider_namespace_packages=true` 并指定 v13 目录。"
        "全部离线测试均未调用模型。",
    ]
    REPORT.write_text('\n'.join(lines) + '\n')
    for path in PUBLIC.rglob('*'):
        public_check(path)
    if archive['sha256'] not in (ROOT / 'LOG.md').read_text():
        print(f"- {summary} 星云、ROCK、密文与本机工作文件均已清零，四项授权均为 false。"
              f"交付 SHA-256 `{archive['sha256']}`。见 [v13 报告]({REPORT.relative_to(ROOT)})。")


if __name__ == '__main__':
    main()
