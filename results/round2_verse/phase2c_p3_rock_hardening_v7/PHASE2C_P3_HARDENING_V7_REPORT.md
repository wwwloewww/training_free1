# Phase 2C-P3 ROCK 加固 v7

2026-12-16 Phase 2C-P3 ROCK 加固 v7，星云作业 `01a27f3a53686ab1714176824d29a569` FAILED，沿用 v6 两波各 6 并发门控 passed。MiniMax-M2.5 官方判分 1/3，Pass@1 未取得，86 次调用，共 719,249 Token，未知请求 0 次。

以 `4008ca0346b5c0612face21d37d5884ece2f1e7f` 为基线，提交前通过 54 项离线测试，模型调用为 0。星云作业耗时 2,991 秒，关闭故障转移，全程未重跑。

## v6 故障取证与修复

已回读 v6 交付 `8ef5fa21e6969753c72856436488e63faeec9245cdc7c4d5c438a88e89bf7dda`，逐项核验外层 334 个和工作包 232 个成员。星云作业 `01a27f00145533a6a4b949d34a4f8008` 的日志列出 jsonschema 4.24.0。三份角色输出均已生成，角色 stderr 只有 rootless cgroups 警告。两个进入 running 的执行器加载了相同的模块，包括 task_start 后才用到的 jsonschema。v6 没有持久化 broker.failures，平台日志也没有内部异常栈。以下区分实际记录和离线复现。

- 位置 2 在 51.922 秒进入 running，记录 TransportHardStop 和本地 HTTP 503。账本文件头偏移 96 的写入版本号为 3026000。离线使用 [SQLite 3.26.0](https://sqlite.org/releaselog/3_26_0.html) 复现了 `ProbeBroker.dispatch → _dispatch → ProbeLedger.reserve → db.execute` 的故障。第一条含两个 COUNT FILTER 的查询报 `sqlite3.OperationalError: near ",": syntax error`。事务在 INSERT 前回滚，UDS 服务返回 503。[SQLite 3.30.0](https://sqlite.org/releaselog/3_30_0.html) 才开始支持普通聚合 FILTER。v7 在同一事务中改用 COUNT(CASE WHEN … THEN 1 END)，保持并发、预留及隔离规则。

- 位置 0 在 101.729 秒进入 running，角色记录 RuntimeError。Coordinator._actor 对非零退出码抛出 `Role stopped; preserve private actor result`。模块记录表明该角色也已进入请求编码，共用同一不兼容查询。ROCK 历史显示两者均执行完四条初始化命令。位置 2 停止后查询两次状态。位置 0 第二次 stop 返回 HTTP 200 的时间为 21:42:22，角色结果在 21:42:23.294 写入，早于成功返回后必经的 4 秒等待，且中间没有后续状态查询。故障定位到第二次停止请求的处理。复现表明，native_executor.run_task 的 finally 中若 task_close 被拒绝，actor.rpc 的 RuntimeError 会覆盖 TransportHardStop，原异常仅在 __context__ 中，v6 只遍历 `__cause__`。停止响应正文未留存，无法区分应用错误和响应解析错误，也无法确认工具 RPC 状态码。v7 在宿主机启动并核验环境，task_close 立即撤销访问，收到角色结果后由宿主机回收，单独记录会话、角色和 broker 故障。

- 位置 1 在 v6 连续 3 次 pending 超时。v7 求解与新判分环境单次启动时限 420 秒，最多尝试 5 次。仅在本会话调用数为 0、错误可重试且前一次回收清零后重试。权限错误及模型请求均不重试。

## 仅执行 Step 2

沿用 v6 门控文件 `0c4d5eeff08a9e4de4cfb225782aa8412aa4a11f8a3310535cfc1b77d99fbb62`。两波各 6/6，活动实例、模型调用及 Token 均为 0。本次未重新运行门控。三题并发上限为 3，每次预留至少 360,000 Token。ROCK 启动间隔至少 8 秒，2 CPU、4g 内存、20g 磁盘，vpc-sg-a。严格验证 HEAD、无新权限、零能力、仅 lo 和零路由。独立判分环境保留原 Git 历史。

Step 2 耗时 2357.198 秒，正常完成率 未取得，输入缓存命中率 92.74%，预留并发峰值 3/3，确认用量 719,249/3,000,000，保留预留 0，超出预留 0 次。共尝试启动 8 个实验。

| 题目与冻结 ID | 官方 pytest | 正常完成 | 调用 | Token | 秒 | 判分日志 SHA-256 |
| --- | --- | --- | --- | --- | --- | --- |
| stellarmesh-51 `01dc1570a44f80bf82d78c42` | 未判分 | 否 | 25 | 210,095 | 347.964 | `—` |
| pyinaturalist-643 `3a000ea757b8c75c93c23f4a` | 通过 | 是 | 33 | 281,383 | 2357.167 | `300099db0d79916cd9128012ae6feba933cf1236e78ff0169d0c3ec12d48c5f7` |
| pymovements-1408 `938032a1031115afd07387b2` | 未判分 | 否 | 28 | 227,771 | 386.513 | `—` |

## v7 执行结果

三个求解环境均首次启动成功。pyinaturalist-643 正常提交，新判分环境连续四次 pending 超时，每次都回收清零，第五次启动成功。官方 pytest 日志记录 317 passed，原始日志与本地复算一致。三题中仅一题正常完成并通过判分。按冻结口径，三题未全部判分时 Pass@1 与正常完成率均留空。

另两题遇到同一项新限制。第 0 位和第 2 位分别结算 25 和 28 次，下一次请求在 `provider.py:39` 触发 `ValueError: Request exceeds the documented input ceiling`。本地代理返回 HTTP 400，执行器以 TransportHardStop 停止。这两次请求均未预留或发往百炼，未生成可判分提交，未启动判分环境。

该检查把 ASCII 转义后的 JSON 字节数加上 4,096 和每条消息 1,024 的预留，与 196,608 上限比较。第 0 位和第 2 位最后一次成功请求的估值分别为 169,962 和 194,536，供应商实际输入分别为 15,064 和 14,861 Token。被拒绝请求的具体估值没有留存。保留单请求限制和总预算，未截断消息、重放请求或重提作业。

共复核 86 份 SSE 及账本状态转换，缓存命中 655,360/706,643 个输入 Token。SDK 重试和自动重试均为 0，温度为 0，启用思考，禁用 fallback 与 store_diff。

## 准入与归档

ROCK 两波各 6 并发（每台请求 20g）结论为 `passed`。MiniMax-M2.5 的 SWE 结论为 `not_admitted`。四项授权均为 false，未进入 Phase 2C-1。

已复核 1,869 个历史文件、13,426 个历史 OSS 对象的元数据和历次交付归档。星云活动作业、8 个实验的活动实例、加密凭据对象和本地工作文件均为 0。本机按实验核对活动列表，并逐一核对沙箱终态。OSS CLI 已完整回读 `round2_verse/phase2c_p3_rock_hardening_v7/delivery/evidence.tar.gz`，核验外层 336 个成员与工作包 393 个成员。交付 SHA-256 为 `461fa347bbe9d434299ea017d069f1e918be349ee32076c6bd1bc440c313e00b`。

## 离线复现环境

测试使用项目 .venv 和 v7 工作目录下的 local-schema 临时依赖。jsonschema 版本为 4.24.0。SQLite 3.26.0 由官方 2018 年 amalgamation 的 sqlite3.c 编译为 `libsqlite326.dylib`，源码 SHA3-256 为 `72c08830da9b5d1cb397c612c0e870d7f5eb41a323b41aa3d8aa5ae9ccedb2c4`。测试只使用本地 Unix 套接字和模拟响应。临时依赖未提交至星云，已随本机工作目录清理。独立复现时将 local-schema 加入 PYTHONPATH，并将 V7_SQLITE326 指向该动态库。
