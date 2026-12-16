# Phase 2C-P3 ROCK 加固

2026-12-16 Phase 2C-P3 ROCK 加固，星云作业 FAILED，12 并发门控 failed，MiniMax-M2.5 官方判分 0/3，Pass@1 未取得，共 0 次调用，确认 0 Token，未结算预留 0 Token。

基线 fcf5985 的 8 个成功启动回合全部闭环，人工豁免重跑 10 局合成对话。本次只提交了一个星云作业 `01a27decba8b892c3a9689a44595ac3f`，关闭故障重试。门控失败后按止损规则停机，未重跑。

## ROCK 启动与回收

24 次启动均用于门控。9 次进入 running，未达到 12 个实例同时存活并通过隔离验证的要求。13 次 pending 超时均已回收并核验活动数为零。其中 12 次触发重新分配，6 次重新分配进入 running，1 个门控位连续三次超时。另有 2 次首次启动失败。

| 启动轮次 | 尝试 | 进入 running | pending 超时 | 其他启动失败 |
| --- | ---: | ---: | ---: | ---: |
| 首次 | 12 | 3 | 7 | 2 |
| 第二次 | 7 | 2 | 5 | 0 |
| 第三次 | 5 | 4 | 1 | 0 |

[启动记录](rock_startup_telemetry.json)按实验统计，[门控结果](rock_12_concurrency_gate.json)按并发位统计。12 个并发位中，8 个报告 BrokenBarrierError，2 个报告 RuntimeError，另有 TimeoutError 和 PermissionError 各 1 个。工作进程和本机 rockcli 均核验 24 个实验无活动实例。

## SWE 验证

两个冻结名单有 1 题重合，计划覆盖 14 道不同题目。门控失败后，3 道 MiniMax-M2.5 验证题均未启动（`not_run_gate12_failed`），无判分日志。Pass@1、输入缓存命中率和验证耗时均不可用。
在途峰值 0/3，含预留共 0/3,000,000 Token，未知请求和超出预留上限的请求均为 0。

## 跨家族名单

- IMO 执行器为 deepseek-v4-pro、glm-5。
- 教练为 deepseek-v4-pro、glm-5，备用为 MiniMax-M2.5。
- SWE 执行器 MiniMax-M2.5 的结论为 not_admitted。正式进化和封存测试仍未授权。

打包后 36 项离线测试通过。ROCK 活动实例和密文对象均已清零，本阶段工作目录已清理。OSS CLI 回读核验外层 329 个成员与工作包 30 个成员。交付 SHA-256 为 `da0c0ed9ac5759542045443169ab7b32217a0e48de3743bcb309541fc7d8e9a6`。
