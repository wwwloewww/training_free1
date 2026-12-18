# Phase 2C-1B · Seed 42 · R2 外层恢复与 R3 停机

**R2 已提交并可恢复。R3 在优化器阶段停止，未产生正式训练或验证成绩。** 本次一次性续跑授权已使用。未重提、未进入 R4、其他种子、最终验证或封存测试。

## 云端确认

首次合成测试因预签名 PUT 被客户端隐式发为 POST 而返回 405。显式指定方法后，独立星云 CPU 自测 `01a289096af459151a33eba64e43be96` 成功。五份并发判分、两份轮次包通过，重复确认幂等，错误 SHA 拒绝。自测无模型调用。[自测回执](cloud_ack_smoke.json)

正式作业 `01a289117ac36c366d7f1828408da5f1` 使用 nebula_dev、12 CPU、0 GPU，平台终态 FAILED，用时 4,025 秒。Mac 完成启动凭据交接后退出控制流程。星云可信宿主与独立 Linux ossutil 完成回读，Mac 不写 ACK。R2 轮次包及 R3 的 8 份探针均经云端确认，探针原件与 ACK 的 OSS 时间差为 0–1 秒。原版离线 66 项、提交包和终态复测各 69 项、ACK 单测 6 项均通过。

## R2 恢复与提交

- 延用 v2 已结算账本，复核 1,130 笔请求。未重复调用 Stage 0、基线、R1、R2 内层或判分。原作业的四份迟到回执保留原状态。按原始日志复算 14 份探针、5 份训练与 5 份验证，10 份正式候选树哈希一致。外层只读取合规训练证据和聚合指标。[恢复核验](r2_recovery.json)
- 训练 1/5，验证 1/5，与 R1 持平。严格提升条件未满足，保留 h₁。外层 6 次调用更新 g₂，硬审计通过，训练 ID 字面命中为零。两段角色隔离分别核验 25 和 1 个角色，冲突均为零。
- h₂ 为 `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`，g₂ 为 `9f4b26d2d850fd1a4f55405ef6b93aa1917babf71a57e79251f2bbecb5c778d7`。
- [检查点与恢复证据](resume_manifest.json)对应 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r2_3_v3/resume/checkpoints/round-2/evidence.tar.gz`，SHA-256 为 `ae8018ea65a7acac8477b305e4157e9b1253e1c1ef8b3155f5ef1e5686373b2c`。异目录恢复通过，模型重算 0 次。

## R3 停机取证

第 6 次优化器响应写入的 memory.md 包含英文副词 Conversely。审计器将文本转为小写后按子串检索，命中禁词 converse。第 7、8 次响应的探针报错，第 9、10、12 次提交均被拒。第 13 次响应以 end_turn 结束，没有成功提交，未达到 60 轮上限。协调器收到退出码 2 后停止。R3 的 9 个角色无 PID 冲突，已完成 8 份探针，正式判分为零。

工具只回传通用 RuntimeError。用同版审计器对探针候选和两版提交候选做静态复现，三者都触发同一类别。在临时副本中只替换该副词，三者均通过。未修改生产候选、冻结规则或成绩。[取证记录](r3_forensics.json)

## 账本与停机

| 范围 | 调用 | Token |
|---|---:|---:|
| v2 已结算，含微核验 | 1,130 | 22,325,084 |
| 本次 R2 外层 | 6 | 228,796 |
| 本次 R3 内层 | 357 | 7,293,310 |
| 本次新增 | 363 | 7,522,106 |
| 合并账本 | 1,493 | 29,847,190 |

55,000,000 硬上限剩余 25,152,810。全部历史累计 98,120,179。未结算、未知请求、越界、HTTP 402/429、自动重试均为零。没有 R3 检查点、h₃、g₃ 或后续成本外推。[账本及分段结果](seed42_r2_3_summary.json)

[私有交付回执](delivery_archive.json)对应 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r2_3_v3/resume/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 为 `ad5b2e73f9d75ee49bece4549cb54bce342999f23e71a714559aa7946c01ec32`。复核 349 个交付成员、3,304 个 worker 成员及 R2 包。历史原件留在原 OSS 前缀。

[清零核验](final_process_shutdown.json)覆盖活动星云作业、ROCK 活动实例（16 个实验）、临时信封、本轮工作文件和新增钥匙串项，均为 0。授权标志为 stage1c_authorized=false、verse_full_evolution_authorized=false、phase2c_1_evolution_authorized=true、sealed_test_model_eval_authorized=false。当前停机待审。
