# Phase 2C-Probes 零 Token 复验

**P0 通过。** 星云作业 `01a27cd4ce74a58498fc868b47df88e4` 已成功结束。ROCK 通过三并发准入，选定为 Phase 2C 的单一 SWE 沙箱后端。授权仅覆盖 P0。P1、P2、P3 和 Phase 2C-1 正式进化均未启动，Cell 3a、3b 无模型评测结果。[准入与授权范围](p0_acceptance.json)

## 验收结果

| 项目 | 已核验结果 |
|---|---|
| 星云 CPU 作业 | 12 CPU、24 GiB、GPU 0。历史回归 162/162，新增检查 12/12 |
| 合成干跑 | 6/6 轮，84 个角色进程正常退出，42 对实际重叠的双轨角色通过隔离核验 |
| 检查点 | 3 次准入，3 次回滚，包含同分回滚。断点恢复重算 0 轮 |
| 双审计 | 6 轮无安全问题，合成训练 ID 命中数和 B 类字节占比均为 0 |
| ROCK | 星云直连，3 个独立沙箱同时存活、独立读写、提取补丁、回传验 SHA 并清零 |
| 本轮计费 | 未读取模型密钥，真实模型调用和 Token 均为 0 |

干跑使用预设合成分数，只验证编排逻辑。逐轮复查六份检查点的 SHA、前后继关系、角色退出码与重叠区间，准入轮次为 1、3、5，回滚轮次为 2、4、6。[六轮回执](phase2c1_orchestrator_preflight.json)

ROCK 请求时长为 4200 秒，按平台回传的启动和自动停止时间核验，读写前后每台配置间隔都超过 3600 秒。未持续运行一小时，未测并发上限。沿用已验收的三题官方 0/1/1 对照，平台没有独立暴露运行时 Digest，按裁定核验固定镜像引用与 /testbed HEAD。[ROCK 回执](rock_production_gate.json)

## 根因与修复

- [首次停机](p0_initial/phase2c1_orchestrator_preflight.json)发生在挂载阶段。候选目录位于本轮运行根外，现改为私有根内的独立副本。保留原运行时的挂载边界。
- [内部 503](p0_repair/REPORT.md)源于候选复制混入 Git 元数据，工具被拒后合成提供器超出五步脚本。六个请求哈希均能离线复现。现复用干净 S₀ 克隆并在启动前审计。ROCK 并发错误也已逐台记录，探针检查仓库忽略规则并分别验证文件和补丁。
- [v5 隔离断言](p0_revalidation/REPORT.md)误判串行复用的 PID 命名空间编号。v6 先保存角色时间线，再按实际重叠区间检查冲突。提交入口增加了随实际代码包运行的 24 项本地检查，已用本轮包验证通过。

## 核验与停机

阶段 2C-0（9f81607 + 84a878a）保持只读。原始 [ROCK 回退](p0_initial/rock_production_gate.json) 和 [首包回执](p0_initial/delivery_archive.json) 独立保留。核对 1,628 个基线 Git 文件、13,387 条历史 OSS 元数据及 Phase 2B 的 2,512 行账本，含预留 24,894,297 Token。五个冻结核心文件哈希未变。[历史核验](repair_history.json)

本轮五个作业均已终止，两个 ROCK 批次的活动实例和临时加密凭据均为零。私有交付包已通过 OSS CLI 整包、34 个成员及五份嵌套作业归档回读核验。本机临时副本已清除。[归档](delivery_archive.json) · [清理](local_storage_cleanup.json) · [停机](final_process_shutdown.json) · [计费](token_summary.json)
