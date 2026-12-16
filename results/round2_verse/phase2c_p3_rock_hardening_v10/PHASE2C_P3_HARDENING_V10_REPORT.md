# Phase 2C-P3 ROCK 加固 v10

2026-12-17 Phase 2C-P3 ROCK 加固 v10，72 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a27fa91c815e55c21168d34b308fa2` 终态为 FAILED。MiniMax-M2.5 官方判分 2/3，Pass@1 未取得，正常完成率 未取得，118 次调用，1,445,832 Token，未知请求 0 次，预留违规 0 次。SWE 结论为 `not_admitted`。

## Step 2 运行条件

基线 `3d39346ae5b0242621db48c8493fed059757c633`。v9 交付 SHA-256 为 `dc0589c09a96f60e9c9af11d100b7a8f1a4d3d721447f026408c406c5b9a7ce1`。沿用 v6 门控 `0c4d5eeff08a9e4de4cfb225782aa8412aa4a11f8a3310535cfc1b77d99fbb62`，两波各 6/6，未重跑门控。ImperialCollegeLondon__proCAT-503 的 HEAD 与 base_commit 不一致，继续隔离。

星云采用 `--algo_name pytorch260` 和 `--sys_env PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/,PIP_DEFAULT_TIMEOUT=90,PIP_RETRIES=10,PIP_DISABLE_PIP_VERSION_CHECK=1`。调度器与工作容器均安装 pip 24.0 和 tornado 6.1。容器内确认 `containers-stage1a.conf` 权限为 0644，verse_engine 可读，rootless Podman 初始化成功。 作业耗时 1518 秒，入口前重试 0 次，进入 worker.py 后未重跑。

复核 v7 的 86 条已结算请求，使用 v8 校准文件 `30488f457387a5af73ed8504df5d9c27959f00aa51005098008150683e510a74`。输入估值为 `ceil(ASCII_JSON_bytes/2)+2048+64*messages`，上限 196,608，推理预留 204,800，每次至少预留 360,000。求解和模型并发上限均为 3，温度为 0，开启思考，禁用 fallback 和 store_diff，SDK 和自动重试均为 0。

每次求解和判分均要求新建 ROCK 实例，验证 HEAD == base_commit。工作进程使用 65534:65534，NoNewPrivs=1，能力全零，仅有 lo，路由数为 0。

## 官方判分

| 题目 | Pass@1 | pytest 通过/总数 | 正常完成 | 调用 | Token | 秒 | 判分日志 SHA-256 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| stellarmesh-51 `01dc1570a44f80bf82d78c42` | 未取得 | — | 0.00% | 47 | 855679 | 633.728 | — |
| pyinaturalist-643 `3a000ea757b8c75c93c23f4a` | 100.00% | 317/317 | 100.00% | 31 | 242730 | 503.894 | af3329e524a2c63c0194fb31dbff36c3ac0569451dd425b80d93db53077a4bbc |
| pymovements-1408 `938032a1031115afd07387b2` | 0.00% | 10/11 | 100.00% | 40 | 347423 | 549.065 | 52fefad8a458978470e9ee78aa815f00c813a70154749f9d4a41a8428e31c581 |

三题须全部取得官方判分才能计算总体 Pass@1 和正常完成率。本次两项均留空。

stellarmesh-51 在 47 次请求结算后，下一次请求的输入估值超过 196,608。本地代理返回 HTTP 400，未向模型服务发送该次请求。求解中止，未进入官方判分。总预算未耗尽，进入工作进程后未重试。

pytest 总数按官方摘要统计，排除警告。Pass@1 按冻结判分器的解决标准计算。

Step 2 墙钟时间为 633.767 秒。确认用量 1,445,832/3,000,000 Token，保留预留 0 Token。提示缓存命中率 92.74%（1320704/1424164）。

## 跨家族准入与回收

Cell 3a SWE 的 MiniMax-M2.5 结论为 `not_admitted`。Cell 3a IMO 为 deepseek-v4-pro, glm-5。Cell 3b 教练为 deepseek-v4-pro, glm-5，备用教练为 MiniMax-M2.5。ROCK 容量 6、20g 结论为 `passed`。四项授权均为 false，未启动 Phase 2C-1。

复核 1,951 个封存文件和 13,433 个历史 OSS 对象。活动作业、5 个 ROCK 实验的活动实例、加密信封、本轮钥匙串新增项和本轮本机工作文件均为 0。OSS CLI 完整回读 `round2_verse/phase2c_p3_rock_hardening_v10/delivery/evidence.tar.gz`，核验外层 346 个成员及工作包 458 个成员。交付 SHA-256 为 `910b5dc24c04ca6c65da83453668b1d8f4852f13759be7fce5b7868b61014d5f`。

## 离线测试

umask 077 下通过 pytest 72 项，提交包通过 68 项，归档前复验 68 项。使用项目 .venv 和临时 local-schema，包含 jsonschema 4.24.0、pytest 8.4.2 及 SQLite 3.26.0 动态库。设置 V10_SQLITE326 指向 libsqlite326.dylib，PYTHONPATH 指向 local-schema，TMPDIR 指向本轮工作目录，运行 `python -m pytest -v -p no:cacheprovider -o consider_namespace_packages=true` 并指定 v10 目录。全部离线测试均未调用模型。
