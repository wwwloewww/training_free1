# Phase 2C-P3 ROCK 加固 v12

2026-12-17 Phase 2C-P3 ROCK 加固 v12，85 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a282066bae0bff75b90d8347a992fc` 终态为 FAILED。Stage A 在 a-check 停止，HTTP 400。百炼返回产品未开通，无法确认温度 0 是否受支持，未触发温度豁免。未启动 ROCK、Stage B 或官方 pytest，未重试。kimi/kimi-k3.1-pro-highspeed 官方判分 0/3，Pass@1 未取得，正常完成率 未取得，1 次调用，确认 0 Token，未知请求 1 次，预留违规 0 次。SWE 结论为 `not_admitted`。

## Step 2 运行条件

基线 `33efcdbade0341332446b7525d5d9d79704d55d2`。v11 交付 SHA-256 为 `45b6b5f977a28058418f42337365b52ed39ff6e0b7eedab6ebea9feb63076530`。沿用 v6 门控 `0c4d5eeff08a9e4de4cfb225782aa8412aa4a11f8a3310535cfc1b77d99fbb62`，两波各 6/6，未重跑门控。ImperialCollegeLondon__proCAT-503 的 HEAD 与 base_commit 不一致，继续隔离。

星云采用 `--algo_name pytorch260` 和 `--sys_env PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/,PIP_DEFAULT_TIMEOUT=90,PIP_RETRIES=10,PIP_DISABLE_PIP_VERSION_CHECK=1`。调度器与工作容器均安装 pip 24.0 和 tornado 6.1。容器内确认 `containers-stage1a.conf` 权限为 0644，verse_engine 可读，rootless Podman 初始化成功。 作业耗时 593 秒，入口前重试 0 次，进入 worker.py 后未重跑。

复核 v7 的 86 条已结算请求，使用 v8 校准文件 `30488f457387a5af73ed8504df5d9c27959f00aa51005098008150683e510a74`。输入估值为 `ceil(ASCII_JSON_bytes/2)+2048+64*messages`，上限 1,048,576，推理预留 204,800，每次至少预留 360,000。Stage A 串行，Stage B 求解并发上限为 3，API 并发上限为 2，两阶段共用 5.0 秒请求启动间隔，角色侧温度为 0，开启思考，禁用 fallback 和 store_diff，SDK 和自动重试均为 0。

每次求解和判分均要求新建 ROCK 实例，验证 HEAD == base_commit。隔离要求为 65534:65534，NoNewPrivs=1，能力全零，仅有 lo，路由数为 0。

## Stage A 原生工具与参数检查

百炼 GET /models 列出 `kimi/kimi-k3.1-pro-highspeed`，使用此精确 ID。首次请求启用 enable_thinking 和 SSE，要求 include_usage，max_tokens 为 4096。实际请求不足两次，无法测量间隔。

结果为 failed，调用 1 次，确认用量 0/100,000。上游温度 0，温度豁免 False，工具对话 0/2。诊断为 The product is not activated, please confirm that you have activated products and try again after activation.。

- a-check 收到 HTTP 400，上游温度 0，状态 unknown，结束原因 未返回，用量 未知，耗时 0.207 秒。

## Stage B 官方判分

| 题目 | Pass@1 | pytest 通过/总数 | 正常完成 | 调用 | Token | 秒 | 判分日志 SHA-256 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| stellarmesh__stellarmesh-51 `01dc1570a44f80bf82d78c42` | 未取得 | — | 未取得 | 0 | 0 | — | — |
| niconoe__pyinaturalist-643 `3a000ea757b8c75c93c23f4a` | 未取得 | — | 未取得 | 0 | 0 | — | — |
| aeye-lab__pymovements-1408 `938032a1031115afd07387b2` | 未取得 | — | 未取得 | 0 | 0 | — | — |

三题须全部取得官方判分才能计算总体 Pass@1 和正常完成率。本次两项均留空。

pytest 总数按官方摘要统计，排除警告。Pass@1 按冻结判分器的解决标准计算。

Stage B 墙钟时间为 — 秒。确认用量 0/3,000,000 Token，未释放的预留为 360,000 Token，含预留的预算占用为 360,000 Token。提示缓存命中率未取得。

## 跨家族准入与回收

MiniMax-M2.5 的 SWE 结论保留为 not_admitted。Cell 3a SWE 的 kimi/kimi-k3.1-pro-highspeed 结论为 `not_admitted`。Cell 3a IMO 为 deepseek-v4-pro, glm-5。Cell 3b 教练为 deepseek-v4-pro, glm-5，备用教练为 MiniMax-M2.5。ROCK 容量 6、20g 结论为 `passed`。四项授权均为 false，未启动 Phase 2C-1。

复核 2,008 个封存文件和 13,439 个历史 OSS 对象。活动作业、0 个 ROCK 实验的活动实例、加密信封、本轮钥匙串新增项和本轮本机工作文件均为 0。OSS CLI 完整回读 `round2_verse/phase2c_p3_rock_hardening_v12/delivery/evidence.tar.gz`，核验外层 353 个成员及工作包 20 个成员。交付 SHA-256 为 `a4aa50f14163f8c88cea093ac75bee19b232db0c9a583517a5749826f33e1fdd`。

## 离线测试

umask 077 下通过 pytest 85 项，提交包通过 81 项，归档前复验 81 项。使用项目 .venv 和临时 local-schema，包含 jsonschema 4.24.0、pytest 8.4.2 及 SQLite 3.26.0 动态库。设置 V12_SQLITE326 指向 libsqlite326.dylib，PYTHONPATH 指向 local-schema，TMPDIR 指向本轮工作目录，运行 `python -m pytest -v -p no:cacheprovider -o consider_namespace_packages=true` 并指定 v12 目录。全部离线测试均未调用模型。
