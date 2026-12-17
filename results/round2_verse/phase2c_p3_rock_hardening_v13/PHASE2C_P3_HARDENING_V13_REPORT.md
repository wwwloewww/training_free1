# Phase 2C-P3 ROCK 加固 v13

2026-12-17 Phase 2C-P3 ROCK 加固 v13，87 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a282247fe85bbb955a63c449769496` 终态为 FAILED。kimi-k3 官方判分 1/3，Pass@1 未取得，正常完成率 未取得，49 次调用，确认 362,137 Token，未知请求 0 次，预留违规 0 次。SWE 结论为 `not_admitted`。

## Step 2 运行条件

基线 `432a5ba2afecd90c43cc0b270f16f67ba9ad80a9`。v12 交付 SHA-256 为 `a4aa50f14163f8c88cea093ac75bee19b232db0c9a583517a5749826f33e1fdd`。沿用 v6 门控 `0c4d5eeff08a9e4de4cfb225782aa8412aa4a11f8a3310535cfc1b77d99fbb62`，两波各 6/6，未重跑门控。ImperialCollegeLondon__proCAT-503 的 HEAD 与 base_commit 不一致，继续隔离。

星云采用 `--algo_name pytorch260` 和 `--sys_env PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/,PIP_DEFAULT_TIMEOUT=90,PIP_RETRIES=10,PIP_DISABLE_PIP_VERSION_CHECK=1`。调度器与工作容器均安装 pip 24.0 和 tornado 6.1。容器内确认 `containers-stage1a.conf` 权限为 0644，verse_engine 可读，rootless Podman 初始化成功。 作业耗时 1653 秒，入口前重试 0 次，进入 worker.py 后未重跑。

复核 v7 的 86 条已结算请求，使用 v8 校准文件 `30488f457387a5af73ed8504df5d9c27959f00aa51005098008150683e510a74`。输入估值为 `ceil(ASCII_JSON_bytes/2)+2048+64*messages`，上限 1,048,576，推理预留 204,800，每次至少预留 360,000。Stage A 串行，Stage B 求解并发上限为 3，API 并发上限为 2，两阶段共用 5.0 秒请求启动间隔，角色侧温度为 0，开启思考，禁用 fallback 和 store_diff，SDK 和自动重试均为 0。

每次求解和判分均要求新建 ROCK 实例，验证 HEAD == base_commit。隔离要求为 65534:65534，NoNewPrivs=1，能力全零，仅有 lo，路由数为 0。

## Stage A 原生工具与参数检查

百炼 GET /models 列出 `kimi-k3`，使用此精确 ID。首次请求启用 enable_thinking 和 SSE，要求 include_usage，max_tokens 为 4096。实测最短间隔为 5.001 秒。

结果为 passed，调用 5 次，确认用量 2,945/100,000。上游温度 0，温度豁免 False，工具对话 2/2。诊断为 无。

- a-check 收到 HTTP 200，上游温度 0，状态 settled，结束原因 stop，用量 354，耗时 1.392 秒。
- a-dialog-0 收到 HTTP 200，上游温度 0，状态 settled，结束原因 tool_calls，用量 715，耗时 7.0 秒。
- a-dialog-0 收到 HTTP 200，上游温度 0，状态 settled，结束原因 tool_calls，用量 808，耗时 1.552 秒。
- a-dialog-1 收到 HTTP 200，上游温度 0，状态 settled，结束原因 tool_calls，用量 489，耗时 2.675 秒。
- a-dialog-1 收到 HTTP 200，上游温度 0，状态 settled，结束原因 tool_calls，用量 579，耗时 1.815 秒。

## Stage B 官方判分

| 题目 | Pass@1 | pytest 通过/总数 | 正常完成 | 调用 | Token | 秒 | 判分日志 SHA-256 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| stellarmesh__stellarmesh-51 `01dc1570a44f80bf82d78c42` | 未取得 | — | 0.00% | 13 | 113213 | 512.525 | — |
| niconoe__pyinaturalist-643 `3a000ea757b8c75c93c23f4a` | 100.00% | 317/317 | 100.00% | 17 | 140304 | 559.019 | f24edf0c06c53cfbeb9757c1ff2eff8547f37cfbd6b1eb6fcaf10963952cd35e |
| aeye-lab__pymovements-1408 `938032a1031115afd07387b2` | 未取得 | — | 100.00% | 14 | 105675 | 997.158 | — |

三题须全部取得官方判分才能计算总体 Pass@1 和正常完成率。本次两项均留空。

stellarmesh__stellarmesh-51 的最后一次请求收到百炼 HTTP 200，生成 4,096 Token 后以 length 结束。本地代理拒绝截断结果并返回 HTTP 400，未启动判分。

aeye-lab__pymovements-1408 正常完成求解。首个判分实例等待就绪超时并已回收。第二个判分实例退出时 ROCK stop 返回应用错误，导致判分日志未能保存。无法核验分数。

pytest 总数按官方摘要统计，排除警告。Pass@1 按冻结判分器的解决标准计算。

Stage B 墙钟时间为 997.192 秒。确认用量 362,137/3,000,000 Token，未释放的预留为 0 Token，含预留的预算占用为 362,137 Token。提示缓存命中率81.13%（280576/345856）。

## 跨家族准入与回收

MiniMax-M2.5 的 SWE 结论保留为 not_admitted。Cell 3a SWE 的 kimi-k3 结论为 `not_admitted`。Cell 3a IMO 为 deepseek-v4-pro, glm-5。Cell 3b 教练为 deepseek-v4-pro, glm-5，备用教练为 MiniMax-M2.5。ROCK 容量 6、20g 结论为 `passed`。四项授权均为 false，未启动 Phase 2C-1。

复核 2,038 个封存文件和 13,442 个历史 OSS 对象。活动作业、6 个 ROCK 实验的活动实例、加密信封、本轮钥匙串新增项和本轮本机工作文件均为 0。OSS CLI 完整回读 `round2_verse/phase2c_p3_rock_hardening_v13/delivery/evidence.tar.gz`，核验外层 354 个成员及工作包 320 个成员。交付 SHA-256 为 `7678dde2001ba5051209bde94b0674807662289d9159e42c6de2ddd5a1a21f76`。

## 离线测试

umask 077 下通过 pytest 87 项，提交包通过 83 项，归档前复验 83 项。使用项目 .venv 和临时 local-schema，包含 jsonschema 4.24.0、pytest 8.4.2 及 SQLite 3.26.0 动态库。设置 V13_SQLITE326 指向 libsqlite326.dylib，PYTHONPATH 指向 local-schema，TMPDIR 指向本轮工作目录，运行 `python -m pytest -v -p no:cacheprovider -o consider_namespace_packages=true` 并指定 v13 目录。全部离线测试均未调用模型。
