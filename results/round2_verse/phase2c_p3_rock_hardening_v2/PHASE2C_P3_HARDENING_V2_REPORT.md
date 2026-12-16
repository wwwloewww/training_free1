# Phase 2C-P3 ROCK 加固 v2

2026-12-16 Phase 2C-P3 ROCK 加固 v2，星云作业 `01a27e7a45c698777406204246fd8d8c` FAILED，两波六并发门控 failed。MiniMax-M2.5 官方判分 0/3，Pass@1 未取得，0 次调用，共 0 Token，未知请求 0 次。

以 `666b328afc4c5091ab3020d6a53666fd27af0746` 为基线，提交前通过 42 项离线测试，模型调用为 0。星云单作业关闭故障转移，全程未重跑。

## ROCK 门控

计划用 12 个门控位和 3 个求解位覆盖 13 道冻结验证题。两道重合题各次执行均须使用新实验和独立目录。proCAT-503 的上游环境提交使 HEAD 偏离 base_commit，因此第 11 号位改用 stellarmesh-51。每次启动均要求 `HEAD == base_commit`。

| 波次 | 结果 | 同时存活并完成核验 | 启动尝试 | pending 超时 | 瞬时错误 | 重新分配 | 清理后活动实例 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | failed | 0/6 | 10 | 4 | 0 | 4 | 0 |
| 1 | 未启动 | — | 0 | 0 | 0 | 0 | — |

门控调用 0 次，消耗 0 Token。本次共尝试启动 10 个 ROCK 实验。

最短提交间隔 6.001 秒。4 次 pending 超时中，4 次回收后核验为零。共 6 次进入 running，其中 4 次来自重新分配。

5 个位置在生命周期核验时停止，尚未执行 HEAD 检查。位置 4 已通过 HEAD、权限、隔离和 Git 基线检查，在等待其余位置时退出。未取得六实例同时通过核验的证据。

本次请求仍指定 4,200 秒自动清理。v2 将 v1 的运行时下限检查（至少 3,600 秒）改为要求返回值恰好等于 4,200 秒。启动逻辑已用同一份状态核对了身份、镜像和存活状态，因此代码路径指向该新增等值检查。工作包未记录失败时的时长字段，回查已删除实例时自动停止时间为空，无法区分字段缺失和数值偏差。没有证据可据此判定 ROCK 的实际并发上限。

- 波次 0，位置 0，`lifecycle` 出现 `PermissionError`。
- 波次 0，位置 1，`lifecycle` 出现 `PermissionError`。
- 波次 0，位置 2，`lifecycle` 出现 `PermissionError`。
- 波次 0，位置 3，`lifecycle` 出现 `PermissionError`。
- 波次 0，位置 4，`ready_barrier` 出现 `BrokenBarrierError`。
- 波次 0，位置 5，`lifecycle` 出现 `PermissionError`。

## MiniMax-M2.5 源域验证

状态为 not_run_gate12_failed，正常完成率 未取得，输入缓存命中率 未取得，并发验证总耗时为 未取得。在途峰值 0/3，确认用量 0/3,000,000 Token，未结算预留 0 Token，超出预留上限 0 次。

| 冻结验证题 | 判分 | 正常完成 | 调用 | Token | 秒 |
| --- | --- | --- | --- | --- | --- |
| `01dc1570a44f80bf82d78c42` | 未启动 | — | 0 | 0 | — |
| `3a000ea757b8c75c93c23f4a` | 未启动 | — | 0 | 0 | — |
| `938032a1031115afd07387b2` | 未启动 | — | 0 | 0 | — |

## 准入与归档

ROCK 六并发结论为 `not_admitted`。MiniMax-M2.5 的 SWE 结论为 `not_admitted`。四项授权均为 false，未进入 Phase 2C-1。

星云活动作业、10 个实验的活动实例、加密凭据对象和本地工作文件均为 0。OSS CLI 已完整回读 `round2_verse/phase2c_p3_rock_hardening_v2/delivery/evidence.tar.gz`，核验外层 330 个成员与工作包 24 个成员。交付 SHA-256 为 `ee3a82aa3ba379b4ab6899fa064fadb9c26365f6529006ad015f3aeceb7832f5`。
