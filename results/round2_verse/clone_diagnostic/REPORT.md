# 容器 clone 故障诊断

结论：**已复现并用单变量干预验证**。问题是私有引擎 PID 命名空间的 PID1 不回收退出子进程，导致引擎用户 UID20001 下的僵尸 `conmon` 持续积累；原角色 `nproc=256` 启动边界随后触发 `crun clone` 的 EAGAIN。可并发启动容器，问题出在持续运行时的进程回收。

任务 `01a272d7d8cf28cb3f0a783f4a9e9f88` 使用与 Rev8 相同的 CPU12 / 24GiB / GPU0、pytorch260 和 rootless Podman/crun。原 Rev8 RoleRuntime 文件逐字复用；角色入口仅替换为无模型的合成程序，容器仍为 PID1 / UID10001、独立 PID namespace、network=none、pull=never。私有 init 仅加入初始不生效的可信 SIGUSR1 回收开关，基线保持原始 SIGCHLD 行为。

| 对照 | 引擎 UID20001 任务数 | 其中僵尸数 | 原 nproc=256 启动 |
|---|---:|---:|---|
| 初始 | 2 | 1 | 双角色并发通过 |
| 原实现重复执行后 | 239 | 237 | 失败，退出码 126 |
| 同一运行环境启用回收后 | 2 | 0 | 立即恢复 |
| 继续重复执行后 | 2 | 0 | 继续通过 |

原实现执行 208 次合成任务 exec 后复现原错误。故障时全部 237 个引擎僵尸的父进程均为私有 namespace init，进程名分布为 `{'conmon': 237}`。同一积累状态下，仅将一次合成探针的 nproc 改为512即可启动；随后保持原256，通过 SIGUSR1 在原 init 内启用 waitpid 回收，不重启任务、不改变 UID/挂载/网络，即恢复启动。回收后又执行 416 次合成 exec，最终引擎僵尸仍为0；共 8 对真实重叠角色启动通过。表中计数取自探针间隙/失败退出后的快照，不含启动瞬间 Podman/crun 的全部临时线程，因此不能把静态任务数当作硬上限值；限制归因来自512反事实及原256恢复的对照。

修复方向：让可信 namespace PID1 持续回收已退出的孤儿子进程，保留原来的角色隔离和256限制；单纯放大限制只会延后积累问题。同时应在调度器读取 actor_result.json 前记录容器退出码与有界 stderr，避免底层错误被 FileNotFoundError 遮蔽。本轮只在独立诊断中验证回收机制，没有修改或恢复 Rev8 标定。

证据边界：Rev8 没有保留故障瞬间的进程/配额快照，不能事后补出该瞬间的精确计数。本轮提供相同源码和关键配置下的同错误复现、进程父子关系及同一命名空间内的单变量解除故障证据。原 Rev8 的科学结果、未知预留与账本保持原样。

模型调用、模型 Token、模型密钥读取均为0；未读取题目/答案，未恢复标定或启动后续阶段。原始快照和日志保留在 OSS，经 CLI 整包与逐成员 SHA 核验后删除本地中间副本。详见 [机器可读诊断](diagnosis.json)、[历史完整性](historical_integrity.json)、[工作归档](worker_archive.json)、[交付归档](delivery_archive.json)、[清理回执](local_cleanup.json)。

Linux 行为依据：[fork 的 EAGAIN 与 RLIMIT_NPROC](https://man7.org/linux/man-pages/man2/fork.2.html)、[wait 对退出子进程的回收](https://man7.org/linux/man-pages/man2/wait.2.html)。
