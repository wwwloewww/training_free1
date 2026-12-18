# Phase 2C-1B · Seed 42 · R3 恢复验收

**R3 已完成。候选训练通过 1/5，验证通过 0/5，低于原验证成绩 1/5。** 按严格提升规则不采纳候选，h₃ 继承 h₂，保留验证成绩 0.2。外层完成 9 次调用，g₃ 通过硬审计，训练 ID 字面命中为 0。R3 后硬停，未进入 R4、其他种子、最终验证或封存测试。

## 审计修复与历史复用

仅修正 Markdown 中独立副词 Conversely 被大小写不敏感的 converse 子串检查误拒的问题。原有代码、API、路径、凭据和其他关键词检查保留。没有改写历史候选。三个原始失败版本和成对禁用样例通过回归。原版 66 项、提交包 71 项、终态复测 71 项全部通过，离线模型调用为 0。[测试记录](unit_evidence.json)

星云 CPU 作业 `01a28963e87495ce3c53d6e84ac9a3ae` 在 nebula_dev 上使用 12 CPU、0 GPU，平台终态 SUCCESS，耗时 5,632 秒。恢复已结算的 1,493 笔请求，未重跑 Stage 0、基线、R1 或 R2。

- 8 份历史探针对应 3 份训练和 5 份验证判分，合计 4 次工具调用。按原始请求、候选树、任务、补丁、官方判分脚本、原始日志和回执复核。训练反馈经原压缩器重建，验证仅提供聚合。历史槽位 s024–s031 保留，不作为新成绩。
- 优化器前 7 次请求字节完全匹配，复用其响应。从第 7 次响应中原先被拒的工具调用恢复。第 8–13 次旧响应未参与回放，432,861 Token 仍计入账本。[回放证明](replay.json)
- 旧执行器 344 次调用消耗 6,498,751 Token，复用的 7 次优化器响应消耗 361,698 Token。两者历史用量共 6,860,449 Token，均未重复计费。[历史成本](replay_cost.json)

## R3 成绩与预算

新判分从 s032 开始，6 份新增探针、5 份正式训练和 5 份正式验证，官方日志复算一致。16 份星云 ACK 延迟 0–1 秒。s034 触发本地工具循环上限，保留原补丁判分。18 个新角色有 34 对存活期重叠，PID 冲突为 0。历史角色独立核验。[判分回执](grade_receipts.json)

| 账本范围 | 调用 | Token |
|---|---:|---:|
| 续跑前累计 | 1,493 | 29,847,190 |
| 本次新增 | 654 | 15,980,374 |
| 合并账本 | 2,147 | 45,827,564 |

硬上限 55,000,000，余额 9,172,436。R3 含中断段的总支出为 23,273,684 Token。全部历史累计 114,100,553。未结算、未知请求、越界、HTTP 402/429 和自动重试均为 0。[分段结果与账本](seed42_r2_3_summary.json)

## 检查点与交付

- [R3 检查点](resume_manifest.json)位于 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r2_3_v4/resume/checkpoints/round-3/evidence.tar.gz`，SHA-256 为 `7d32dfb13ce3e5bc0fd21725528d40d677364270ed7d9f2b139fced735e849f1`。异目录恢复通过，模型重算 0 次。
- h₃ 为 `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`。g₃ 为 `7847de8802bf41664bdb533c3a3232d59880f97e2d31e324535ac4e4e3c33d14`。
- g₀ 至 g₃ 累积差异涉及 5 个文件、16,499 字节，SHA-256 为 `5c8b3b6b09b9aa0e69bdb20dfd252525590e1e10b2999825356766d62a2fbd10`。按前三轮含中断的消耗粗估 R4–R6 约需 65,792,248 Token 和 8.1 小时。现有预算不足，未获继续授权。
- [私有归档](delivery_archive.json)位于 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r2_3_v4/resume/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 为 `255dde2586b6f44c9b8fa95fc934dd314ea5f5fee2953cdee28bca3758d33f48`。核验 351 个交付成员、4,657 个作业成员及两份嵌套检查点。
- [五项清零](final_process_shutdown.json)覆盖活动星云作业、ROCK 活动实例（33 个实验）、加密信封、本轮工作文件和新增钥匙串项。四项授权状态为 stage1c_authorized=false、verse_full_evolution_authorized=false、phase2c_1_evolution_authorized=true、sealed_test_model_eval_authorized=false。
