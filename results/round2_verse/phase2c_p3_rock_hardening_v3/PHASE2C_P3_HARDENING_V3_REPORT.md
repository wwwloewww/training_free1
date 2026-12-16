# Phase 2C-P3 ROCK 加固 v3

2026-12-16 Phase 2C-P3 ROCK 加固 v3，星云作业 `01a27e97b25bb857305e0a984c1394ce` FAILED，单波 12 并发门控 failed。MiniMax-M2.5 官方判分 0/3，Pass@1 未取得，0 次调用，共 0 Token，未知请求 0 次。

以 `5e373b117bd961cfe6502cbf8728d82ece3cfd77` 为基线，提交前通过 47 项离线测试，模型调用为 0。星云单作业关闭故障转移，全程未重跑。

## ROCK 门控

计划用 12 个门控位和 3 个求解位覆盖 13 道冻结验证题。两道重合题各次执行均须使用新实验和独立目录。proCAT-503 的上游环境提交使 HEAD 偏离 base_commit，因此第 11 号位改用 stellarmesh-51。每次启动均要求 `HEAD == base_commit`。

| 波次 | 结果 | 同时存活并完成核验 | 启动尝试 | pending 超时 | 瞬时错误 | 重新分配 | 清理后活动实例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | failed | 0/12 | 24 | 17 | 0 | 12 | 0 |

门控调用 0 次，消耗 0 Token。本次共尝试启动 24 个 ROCK 实验。

最短提交间隔 6.000 秒。17 次 pending 超时中，16 次回收后核验为零。共 7 次进入 running，其中 1 次来自重新分配。

门控请求自动清理时间 4,200 秒，允许范围为 3,600 至 4,500 秒，有效数值观测范围为 4201.0 至 4204.0 秒。
所有启动均请求 disk='20g'。平台状态确认 20g 的次数为 24/24。

位置 0 已进入 running，但未取得可用的 auto_clear_seconds，在生命周期核验时停止，未重试。
位置 3, 4, 5, 6, 11 的第三次启动仍在 pending 时超时。
6 个位置已通过生命周期、HEAD、权限、隔离和 Git 基线检查，在等待全部位置就绪时退出。
位置 4 第 3 次尝试未能即时确认回收清零。工作端最终清点及本机按实验逐一复查均为零。
本次未取得 12 实例同时通过全部检查的证据。仅凭 pending 超时无法确定平台并发上限或磁盘配额是否为瓶颈。

- 波次 0，位置 0，`lifecycle` 出现 `PermissionError`。
- 波次 0，位置 1，`ready_barrier` 出现 `BrokenBarrierError`。
- 波次 0，位置 2，`ready_barrier` 出现 `BrokenBarrierError`。
- 波次 0，位置 3，`startup` 出现 `TimeoutError`。
- 波次 0，位置 4，`startup` 出现 `RuntimeError`。
- 波次 0，位置 5，`startup` 出现 `TimeoutError`。
- 波次 0，位置 6，`startup` 出现 `TimeoutError`。
- 波次 0，位置 7，`ready_barrier` 出现 `BrokenBarrierError`。
- 波次 0，位置 8，`ready_barrier` 出现 `BrokenBarrierError`。
- 波次 0，位置 9，`ready_barrier` 出现 `BrokenBarrierError`。
- 波次 0，位置 10，`ready_barrier` 出现 `BrokenBarrierError`。
- 波次 0，位置 11，`startup` 出现 `TimeoutError`。

## MiniMax-M2.5 源域验证

状态为 not_run_gate12_failed，正常完成率 未取得，输入缓存命中率 未取得，并发验证总耗时为 未取得。在途峰值 0/3，确认用量 0/3,000,000 Token，未结算预留 0 Token，超出预留上限 0 次。

| 冻结验证题 | 判分 | 正常完成 | 调用 | Token | 秒 |
| --- | --- | --- | --- | --- | --- |
| `01dc1570a44f80bf82d78c42` | 未启动 | — | 0 | 0 | — |
| `3a000ea757b8c75c93c23f4a` | 未启动 | — | 0 | 0 | — |
| `938032a1031115afd07387b2` | 未启动 | — | 0 | 0 | — |

## 准入与归档

ROCK 单波 12 并发（每台请求 20g）结论为 `not_admitted`。MiniMax-M2.5 的 SWE 结论为 `not_admitted`。四项授权均为 false，未进入 Phase 2C-1。

星云活动作业、24 个实验的活动实例、加密凭据对象和本地工作文件均为 0。OSS CLI 已完整回读 `round2_verse/phase2c_p3_rock_hardening_v3/delivery/evidence.tar.gz`，核验外层 331 个成员与工作包 30 个成员。交付 SHA-256 为 `d703c05aeda52a630fd7f20af67c6110c245f7e684acb1b50f8f1aba9c43e833`。
