# Phase 2C-P3 ROCK 加固 v9

2026-12-17 Phase 2C-P3 ROCK 加固 v9，65 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a27f92697635429a281e26491db5c7` 已安装 pip 24.0 和 tornado 6.1，进入 worker.py 后因 Podman 配置文件权限不足而停止，未交接凭据，未启动 Step 2，未重跑。终态为 FAILED。MiniMax-M2.5 官方判分 0/3，Pass@1 未取得，正常完成率 未取得，0 次调用，0 Token，未知请求 0 次，预留违规 0 次。SWE 结论为 `not_admitted`。

## 星云启动诊断

逐一核对 v8 两个作业的调度器与工作容器 stdout 和 stderr，八份日志哈希均与封存记录一致。作业 `01a27f7bc3eac8950a71d0f3424388ec` 的调度器启用 Dragonfly 后，pip 查询默认索引未找到 pip 24.0，工作容器同期安装成功。作业 `01a27f8035cf95e72fb09966413dbf02` 的调度器安装了 pip 24.0，查询 kazoo 时内网镜像出现 15 秒读取超时，之后查询 tornado 6.1 返回零候选，工作容器同期找到了该版本。两次均发生在平台安装调度依赖期间，调度器退出码 1，工作容器退出码 143。证据指向索引间歇性不可用，未能定位镜像内部原因或证明 Dragonfly 插件本身有故障。

星云 CLI 0.1.7 的 MDL 入口将额外配置字段写入作业配置。v9 采用 `--algo_name pytorch260` 和 `--sys_env PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/,PIP_DEFAULT_TIMEOUT=90,PIP_RETRIES=10,PIP_DISABLE_PIP_VERSION_CHECK=1`。保留单工作容器、12 CPU、0 GPU、24576 MB、零故障转移和 rootless Podman。平台配置包含全部设置的核验结果为 `True`，调度器日志出现额外索引为 `True`。两个容器均从新增的阿里云镜像下载 pip 24.0，从内部索引取得 tornado 6.1 源码并构建成功。此次核验不能保证远端镜像持续可用。

| 作业 | 终态 | 秒 | 阶段 |
| --- | --- | --- | --- |
| `01a27f9034a17fb92b347a874f92bfb9` | FAILED | 3 | 队列拒绝 pytorch280，容器数为 0，未交接凭据，ROCK 与模型调用均为 0 |
| `01a27f92697635429a281e26491db5c7` | FAILED | 591 | 工作进程在 rootless Podman 初始化时退出 |

## 工作进程失败与离线修复

工作进程运行 94.372 秒。安装依赖和创建用户成功。第二次打包使用了 umask 077，复制出的 containers-stage1a.conf 权限为 0600。verse_engine 执行 podman info 时读不到配置，报告 permission denied，退出码为 1。专用命名空间已停止。凭据交接、ROCK 启动和模型调用均为 0。工作进程已进入，禁止第三次提交。

归档的 submitted 目录保留实际运行的代码与清单。controller/code 另含事后修复。修复将普通源码复制期间的 umask 固定为 022，目录保持 0700，私有配置保持 0600。打包时校验 Podman 配置为 0644，工作进程也设置该文件的权限并以引擎用户检查可读性。修复后在 umask 077 下通过 67 项离线测试。未在星云复跑。

## 冻结条件与官方判分

基线 `57f5efd7ccfb73a93ba378ebe19a5075e19f06e8`。v8 交付 SHA-256 为 `16bd5629a38503a1a211af0b226e41ba6743af4f45df1573422ba8eff1fddb51`。重放 v7 已结算的 86 条记录，输入低估和预留违规均为 0，校准文件 SHA-256 为 `30488f457387a5af73ed8504df5d9c27959f00aa51005098008150683e510a74`。输入估值采用 `ceil(ASCII_JSON_bytes/2)+2048+64*messages`，上限 196,608，推理预留 204,800，每次至少预留 360,000。

沿用 v6 门控 `0c4d5eeff08a9e4de4cfb225782aa8412aa4a11f8a3310535cfc1b77d99fbb62`，两波各 6/6，未重跑门控。冻结方案规定三题并发求解，模型并发上限 3，温度为 0，开启思考，禁用 fallback 和 store_diff。SDK 和模型自动重试均为 0。三题均未进入求解或判分阶段。

| 题目 | 官方结果 | pytest 计数 | 正常完成 | 调用 | Token | 秒 | 判分日志 SHA-256 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| stellarmesh-51 `01dc1570a44f80bf82d78c42` | 未判分 | — | — | 0 | 0 | — | — |
| pyinaturalist-643 `3a000ea757b8c75c93c23f4a` | 未判分 | — | — | 0 | 0 | — | — |
| pymovements-1408 `938032a1031115afd07387b2` | 未判分 | — | — | 0 | 0 | — | — |

用量 0/3,000,000 Token，未产生 SQLite 台账、SSE 或判分日志。Step 2 墙钟时间和缓存命中率无观测值。缺少成绩，不能判断解题能力。

## 准入、回收与归档

ROCK 的 20g、容量 6 结论为 `passed`。MiniMax-M2.5 的 SWE 结论为 `not_admitted`。四项授权均为 false，未启动 Phase 2C-1。

已复核 1,924 个封存文件和 13,430 个历史 OSS 对象的元数据。活动作业、0 个 ROCK 实验的活动实例、加密信封和本机工作文件均为 0。OSS CLI 完整回读 `round2_verse/phase2c_p3_rock_hardening_v9/delivery/evidence.tar.gz`，核验外层 356 个成员及工作包 7 个成员。交付 SHA-256 为 `dc0589c09a96f60e9c9af11d100b7a8f1a4d3d721447f026408c406c5b9a7ce1`。

## 离线测试

使用项目 .venv，模型调用为 0。临时 local-schema 目录含 jsonschema 4.24.0 和 SQLite 3.26.0 动态库。首次测试因库尚未构建而失败，编译后完整重测。sqlite3.c 的 SHA3-256 为 `72c08830da9b5d1cb397c612c0e870d7f5eb41a323b41aa3d8aa5ae9ccedb2c4`。复现时将 local-schema 加入 PYTHONPATH，设置 V9_SQLITE326 指向 libsqlite326.dylib。临时依赖未提交至星云，归档回读后已清理。
