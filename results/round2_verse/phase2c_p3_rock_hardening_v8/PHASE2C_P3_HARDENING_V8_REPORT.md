# Phase 2C-P3 ROCK 加固 v8

2026-12-16 Phase 2C-P3 ROCK 加固 v8。59 项离线测试全部通过。v7 的 86 次真实请求校准无低估、无预留违规。沿用 v6 的 12/12 门控。星云首次提交 `01a27f7bc3eac8950a71d0f3424388ec` 和唯一重试 `01a27f8035cf95e72fb09966413dbf02` 均为 FAILED，调度器分别无法安装 pip 24.0 和 tornado 6.1。两次均未进入 worker.py。MiniMax-M2.5 未执行 Step 2，官方判分 0/3，Pass@1 与正常完成率无观测值，SWE 未准入。

以 `c81427d52099f79ff4f6bb99e8b6fb055492eee2` 为基线。每次提交前均在项目 .venv 中对打包代码执行离线测试，模型调用为 0。

## 平台启动与止损

| 提交 | Nebula 作业 | 状态 | 平台耗时 | 调度器报错 |
| --- | --- | --- | --- | --- |
| 首次 | `01a27f7bc3eac8950a71d0f3424388ec` | FAILED | 133 秒 | `ERROR: No matching distribution found for pip==24.0` |
| 唯一重试 | `01a27f8035cf95e72fb09966413dbf02` | FAILED | 174 秒 | `ERROR: No matching distribution found for tornado==6.1` |

两次均关闭故障转移。调度器以 1 退出，工作容器尚在安装依赖，收到 SIGTERM 后以 143 退出。首次确认未进入 worker.py、未交接凭据、无 ROCK 或模型调用后，沿用相同的源文件清单，使用独立前缀与新随机数重提一次。重试后停止提交。两个运行前缀均为空。

## v7 的 86 次请求校准

交付 SHA-256 为 `461fa347bbe9d434299ea017d069f1e918be349ee32076c6bd1bc440c313e00b`。逐条验证账本、HTTP 请求哈希和原始 SSE，共 86 条已结算记录。按默认空格的 ASCII JSON 估算，用紧凑 JSON 校验传输哈希。输入估值采用 `ceil(ASCII_JSON_bytes/2)+2048+64*messages`，预留采用 `max(360000, input_upper + 204800 + max_tokens + 10)`。输入上限为 196,608。

估值与实际输入的比值最小为 2.772503，中位数为 3.969109，最大为 5.784348。最大实际输入 16,231，最大估值 72,180。输入估值未严格超过实测值的请求有 0 条，预留未严格超过实测总量的请求有 0 条。该结果仅覆盖已结算的请求。

## Step 2 与准入结论

沿用封存的 v6 门控 `0c4d5eeff08a9e4de4cfb225782aa8412aa4a11f8a3310535cfc1b77d99fbb62`。两波各 6/6，磁盘 20g，ROCK 容量 6，结论为 `passed`。v8 未重跑门控。MiniMax-M2.5 SWE 结论为 `not_admitted`。缺少官方成绩，无法评价解题能力。

| 冻结题目 | 官方 pytest | 调用 | Token | 耗时 | 判分日志 SHA-256 |
| --- | --- | --- | --- | --- | --- |
| stellarmesh-51 `01dc1570a44f80bf82d78c42` | 未运行 | 0 | 0 | — | — |
| pyinaturalist-643 `3a000ea757b8c75c93c23f4a` | 未运行 | 0 | 0 | — | — |
| pymovements-1408 `938032a1031115afd07387b2` | 未运行 | 0 | 0 | — | — |

模型调用为 0，Token 用量 0/3,000,000，未知请求和预留违规均为 0。没有 Step 2 耗时、缓存命中率、SQLite 结算账本或判分日志。四项授权均为 false，未进入 Phase 2C-1。

## 归档核验

已复核 1,894 个封存文件及 13,429 个历史 OSS 对象的元数据。两个作业均已终止，未启动 ROCK 实验，没有生成加密信封，本机工作文件剩余 0。两次均未产生工作进程归档。交付包含提交清单、离线测试记录、平台日志摘要及哈希。OSS CLI 完整回读 `round2_verse/phase2c_p3_rock_hardening_v8/delivery/evidence.tar.gz`，核验外层 339 个成员和内层平台诊断包 12 个成员。交付 SHA-256 为 `16bd5629a38503a1a211af0b226e41ba6743af4f45df1573422ba8eff1fddb51`。

## 离线复现环境

测试使用项目 .venv 和 v8 工作目录下的 local-schema 临时依赖。jsonschema 版本为 4.24.0。SQLite 3.26.0 由官方 2018 年 amalgamation 的 sqlite3.c 编译为 `libsqlite326.dylib`，源码 SHA3-256 为 `72c08830da9b5d1cb397c612c0e870d7f5eb41a323b41aa3d8aa5ae9ccedb2c4`。测试只使用本地 Unix 套接字和模拟响应。临时依赖未提交至星云，已随本机工作目录清理。独立复现时将 local-schema 加入 PYTHONPATH，并将 V8_SQLITE326 指向该动态库。
