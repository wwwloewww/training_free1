# Phase 2C-1B · Seed 42 · R1

**作业失败，未自动重跑。** 仅授权第 1 轮，已停止。未进入 R2、其他种子、最终验证或封存测试。

星云 `01a283ded3595630c49912a44a829199` · FAILED · 7126 秒 · nebula_dev · 12 CPU / 0 GPU。
离线、打包、归档前测试分别通过 21 / 21 / 21 项，测试模型调用 0。包含 30 秒宿主重叠与 1 毫秒串行间隔、1 纳秒冲突、端点相接及身份与边界反例。

## 基线与隔离

按人工豁免从 `8e70395e5c4e92f51d37e76ec1f03a43b6cb034a` 采纳隔离包 `13f8145bbe7c6203fb59f0f7402ccf346343ac6c62956c5de360d9d9ae81347c`，64 成员。S₀ 训练 2/5，共享验证 1/5。跳过 Gate 0，基线重算 0 次。历史 558 次调用独立保存。
- h₀ 树匹配 `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`
- g₀ 树匹配 `3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d`
- 源清单 `2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca`
- 切分 `bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404`

角色生存期证据不完整，无法判定全部角色隔离。
共 9 个角色，仅 8 个有完整 PID 1 时间戳，可核验区间重叠 13 对，冲突 0 对。缺失角色不作推断。

## R1 结果

中止于 `round-1_optimizer`，错误类型 `RuntimeError`。详见脱敏摘要中的失败位置。
没有已提交的 R1 检查点。训练和验证未形成可准入结论，无法推算完整单轮成本。

共享验证探针 s007 的执行器在 3,300 秒墙钟截止时触发 TimeoutExpired。求解沙盒启动 1 次，判分沙盒启动 0 次。缺失判分不记模型答错。
唯一未结算请求的流包含 46,830 个事件，其中 46,829 个携带推理增量，正文和工具增量均为 0。最后落盘距预留约 2988.52 秒。没有结束标志或最终用量，无法判定服务端最终计费。
执行器失败后代理停止后续调用，本地 402 触发 1 次。含预留的峰值 7,532,161，未达 35M。心跳记录 325 次，终态账本 326 次，按后者统计。
optimizer 完成 8 轮，outer_meta 0 轮。按已结算响应统计工具请求，training_replay 1、training_fix_probe 2、validation_aggregate 1、training_ablate 0、training_substitute 0。共享验证未返回完整聚合。未提交候选，未作准入或回滚，g₁ 改动、差异字节、硬审计与软污染遥测均无实测值。下表仅列探针。

## 逐题判分

| 槽位 | 用途 | 分区 | 任务摘要前 12 位 | 通过 |
|---|---|---|---|---|
| s000 | probe | train | 573d65b0d8d5 | False |
| s001 | probe | train | 2550c1063c29 | False |
| s002 | probe | train | 79649db83664 | False |
| s003 | probe | shared_validation | 8bdff031d313 | False |
| s004 | probe | shared_validation | 0dff0bfa0b26 | False |
| s005 | probe | shared_validation | b975a9950c5f | False |
| s006 | probe | shared_validation | fdf8bc147263 | True |

## 账本

| 角色 | 调用 | Token |
|---|---:|---:|
| optimizer | 8 | 1,235,065 |
| outer_meta | 0 | 0 |
| executor | 318 | 4,946,156 |

新增确认 6,181,221 / 35,000,000 Token，加历史 16,168,060 后累计 22,349,281。提示缓存命中率 88.945%。
retained 497222，unknown_requests 1，bound_violations 0，http_429 0，sdk_retries 0，automatic_retries 0。

## 归档与停机

私有交付 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r1/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 `237ba9997f8606824cdd1c739773a6f660b26afc4e827b061741a7404f34f0ce`。
星云活动作业 0，ROCK 活动实例 0（核对 15 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。
- stage1c_authorized = false
- verse_full_evolution_authorized = false
- phase2c_1_evolution_authorized = true
- sealed_test_model_eval_authorized = false
