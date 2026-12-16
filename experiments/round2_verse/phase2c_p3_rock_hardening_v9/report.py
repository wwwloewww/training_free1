"""Render audited Step 2 measurements and emit a LOG.md line for append-only publication."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .collect import REPORTS
from .control import PIP_ENV
from .deliver import REPORT, public_check
from .history import PUBLIC, ROOT, read
from .policy import BASELINE, CALIBRATION, CLOSED, MICRO, MODEL, V6_GATE, V8_DELIVERY, pinned, sealed_gate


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
    failure = read(PUBLIC / 'setup_failure.json')
    assert platform['active_jobs'] == platform['step2_retries'] == platform['distinct_envelopes'] == 0
    assert not final['both_received'] and failure['worker_entry'] and failure['step2_attempts'] == 0
    assert swe['status'] == 'not_started' and swe['wall_seconds'] is None
    assert swe['pass_at_1'] is swe['normal_completion_rate'] is None
    attempts = telemetry['attempts']
    assert len(history['rock_terminal_checks']) == len(attempts) == final['rock_experiments']
    assert all(not item['alive'] for item in history['rock_terminal_checks'])
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    cases = swe['source_cases']
    scored = sum(row['scored'] for row in cases)
    summary = (f"{today} Phase 2C-P3 ROCK 加固 v9，{archive['offline_tests_passed']} 项离线测试通过。"
               f"沿用 v6 的 12/12 门控与 v8 校准。星云作业 `{final['task_id']}` "
               "已安装 pip 24.0 和 tornado 6.1，进入 worker.py 后因 Podman 配置文件权限不足而停止，"
               "未交接凭据，未启动 Step 2，未重跑。终态为 "
               f"{final['nebula_status']}。{MODEL} 官方判分 {scored}/3，Pass@1 {rate(swe['pass_at_1'])}，"
               f"正常完成率 {rate(swe['normal_completion_rate'])}，{usage['calls']} 次调用，"
               f"{usage['confirmed_tokens']:,} Token，未知请求 {usage['unknown_requests']} 次，"
               f"预留违规 {usage['bound_violations']} 次。SWE 结论为 `{roster['cell_3a_swe']['conclusion']}`。")
    lines = [
        '# Phase 2C-P3 ROCK 加固 v9', '', summary, '',
        '## 星云启动诊断', '',
        '逐一核对 v8 两个作业的调度器与工作容器 stdout 和 stderr，八份日志哈希均与封存记录一致。'
        '作业 `01a27f7bc3eac8950a71d0f3424388ec` 的调度器启用 Dragonfly 后，'
        'pip 查询默认索引未找到 pip 24.0，工作容器同期安装成功。'
        '作业 `01a27f8035cf95e72fb09966413dbf02` 的调度器安装了 pip 24.0，'
        '查询 kazoo 时内网镜像出现 15 秒读取超时，之后查询 tornado 6.1 返回零候选，'
        '工作容器同期找到了该版本。两次均发生在平台安装调度依赖期间，调度器退出码 1，工作容器退出码 143。'
        '证据指向索引间歇性不可用，未能定位镜像内部原因或证明 Dragonfly 插件本身有故障。', '',
        f"星云 CLI 0.1.7 的 MDL 入口将额外配置字段写入作业配置。v9 采用 `--algo_name {platform['algo']}` "
        f"和 `--sys_env {PIP_ENV}`。保留单工作容器、12 CPU、0 GPU、24576 MB、零故障转移和 rootless Podman。"
        f"平台配置包含全部设置的核验结果为 `{platform['sys_env_applied']}`，"
        f"调度器日志出现额外索引为 `{platform['scheduler_extra_index_seen']}`。"
        '两个容器均从新增的阿里云镜像下载 pip 24.0，从内部索引取得 tornado 6.1 源码并构建成功。'
        '此次核验不能保证远端镜像持续可用。', '',
        '| 作业 | 终态 | 秒 | 阶段 |', '| --- | --- | --- | --- |',
    ]
    for prior in platform['previous']:
        reason = ('队列拒绝 pytorch280，容器数为 0' if prior['reason'] == 'pytorch280_rejected_by_queue'
                  else '安装依赖失败 ' + prior['scheduler_dependency'])
        lines.append(f"| `{prior['task_id']}` | {prior['status']} | {prior['seconds']} | {reason}，未交接凭据，ROCK 与模型调用均为 0 |")
    lines += [
        f"| `{final['task_id']}` | {final['nebula_status']} | {platform['nebula_seconds']} | 工作进程在 rootless Podman 初始化时退出 |", '',
        '## 工作进程失败与离线修复', '',
        f"工作进程运行 {failure['worker_seconds']} 秒。安装依赖和创建用户成功。"
        "第二次打包使用了 umask 077，复制出的 containers-stage1a.conf 权限为 0600。"
        "verse_engine 执行 podman info 时读不到配置，报告 permission denied，退出码为 1。"
        "专用命名空间已停止。凭据交接、ROCK 启动和模型调用均为 0。工作进程已进入，禁止第三次提交。", '',
        "归档的 submitted 目录保留实际运行的代码与清单。controller/code 另含事后修复。"
        "修复将普通源码复制期间的 umask 固定为 022，目录保持 0700，私有配置保持 0600。"
        "打包时校验 Podman 配置为 0644，工作进程也设置该文件的权限并以引擎用户检查可读性。"
        f"修复后在 umask 077 下通过 {archive['postrun_offline_tests_passed']} 项离线测试。未在星云复跑。", '',
        '## 冻结条件与官方判分', '',
        f"基线 `{BASELINE}`。v8 交付 SHA-256 为 `{V8_DELIVERY}`。"
        f"重放 v7 已结算的 {calibration['count']} 条记录，输入低估和预留违规均为 0，"
        f"校准文件 SHA-256 为 `{CALIBRATION}`。输入估值采用 `{calibration['wire_ceiling_policy']}`，"
        "上限 196,608，推理预留 204,800，每次至少预留 360,000。", '',
        f"沿用 v6 门控 `{V6_GATE}`，两波各 6/6，未重跑门控。"
        "冻结方案规定三题并发求解，模型并发上限 3，温度为 0，开启思考，禁用 fallback 和 store_diff。"
        "SDK 和模型自动重试均为 0。三题均未进入求解或判分阶段。", '',
        '| 题目 | 官方结果 | pytest 计数 | 正常完成 | 调用 | Token | 秒 | 判分日志 SHA-256 |',
        '| --- | --- | --- | --- | --- | --- | --- | --- |',
    ]
    names = ('stellarmesh-51', 'pyinaturalist-643', 'pymovements-1408')
    for row, name, case in zip(cases, names, MICRO, strict=True):
        assert not row['scored'] and row['calls'] == row['tokens'] == 0
        assert row['passed'] is row['normally_completed'] is row['grader_log_sha256'] is None
        lines.append(f"| {name} `{case}` | 未判分 | — | — | 0 | 0 | — | — |")
    lines += [
        '', "用量 0/3,000,000 Token，未产生 SQLite 台账、SSE 或判分日志。"
        "Step 2 墙钟时间和缓存命中率无观测值。缺少成绩，不能判断解题能力。", '',
        '## 准入、回收与归档', '',
        f"ROCK 的 20g、容量 6 结论为 `{roster['rock']['conclusion']}`。"
        f"MiniMax-M2.5 的 SWE 结论为 `{roster['cell_3a_swe']['conclusion']}`。"
        "四项授权均为 false，未启动 Phase 2C-1。", '',
        f"已复核 {history['sealed_files']:,} 个封存文件和 {history['oss_objects']:,} 个历史 OSS 对象的元数据。"
        f"活动作业、{len(attempts)} 个 ROCK 实验的活动实例、加密信封和本机工作文件均为 0。"
        f"OSS CLI 完整回读 `{archive['object_suffix']}`，核验外层 {archive['members']} 个成员及"
        f"工作包 {archive['worker_members']} 个成员。交付 SHA-256 为 `{archive['sha256']}`。", '',
        '## 离线测试', '',
        '使用项目 .venv，模型调用为 0。临时 local-schema 目录含 jsonschema 4.24.0 和 '
        'SQLite 3.26.0 动态库。首次测试因库尚未构建而失败，编译后完整重测。'
        'sqlite3.c 的 SHA3-256 为 `72c08830da9b5d1cb397c612c0e870d7f5eb41a323b41aa3d8aa5ae9ccedb2c4`。'
        '复现时将 local-schema 加入 PYTHONPATH，设置 V9_SQLITE326 指向 libsqlite326.dylib。'
        '临时依赖未提交至星云，归档回读后已清理。',
    ]
    REPORT.write_text('\n'.join(lines) + '\n')
    for path in PUBLIC.rglob('*'):
        public_check(path)
    if archive['sha256'] not in (ROOT / 'LOG.md').read_text():
        print(f"- {summary} 星云、ROCK、密文与本机工作文件均已清零，四项授权均为 false。"
              f"交付 SHA-256 `{archive['sha256']}`。见 [v9 报告]({REPORT.relative_to(ROOT)})。")


if __name__ == '__main__':
    main()
