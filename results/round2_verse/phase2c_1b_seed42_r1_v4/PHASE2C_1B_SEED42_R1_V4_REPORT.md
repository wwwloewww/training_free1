# Phase 2C-1B · Seed 42 · R1 v4

**作业失败，未自动重跑。** 仅授权第 1 轮，已停止。未进入 R2、其他种子、最终验证或封存测试。

星云 `01a2850082ee61973e7bbcfe45b9b330` · FAILED · 4427 秒 · nebula_dev · 12 CPU / 0 GPU。
离线、打包、归档前测试分别通过 40 / 40 / 40 项，测试模型调用 0。包含 30 秒宿主重叠与 1 毫秒串行间隔、1 纳秒冲突、端点相接及身份与边界反例。

## 基线与隔离

按人工豁免在 `fd0d4183bfdfbbda48a25eabf2e0a388c66e3a8b` 核验隔离包 `13f8145bbe7c6203fb59f0f7402ccf346343ac6c62956c5de360d9d9ae81347c`，64 成员。S₀ 训练 2/5，共享验证 1/5。跳过 Gate 0，基线重算 0 次。历史 558 次调用独立保存。
- h₀ 树匹配 `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`
- g₀ 树匹配 `3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d`
- 源清单 `2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca`
- 切分 `bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404`


## Stage 0

仅执行器传 thinking_budget = 16384，微核验 max_tokens = 4096，教练不传 thinking_budget，子预算 215 / 25,000 Token，已计入总账。
- qwen3.7-plus-2026-05-26，HTTP 200，标识匹配 True，结束原因 stop，确认 215 Token，异常 无。
PID 1 实测区间共 9 个角色，启动和退出回执均完整，重叠 15 对，冲突 0 对。仅宿主清理重叠的同编号复用 0 对。

## R1 结果

中止于 `round-1_optimizer`，错误类型 `RuntimeError`。详见脱敏摘要中的失败位置。

## 上界校准与训练轨迹

历史 150 笔最小、中位、最大倍比为 1.837511 / 2.476294 / 159.642857，欠估 0 笔。第七笔重建请求 1,171,930 字节，估算 589,549，通过。校准不调用模型。
本次教练最大外发请求 231,695 字节。本轮已结算请求中，输入估算低于实际的有 0 笔。
共 6 份训练轨迹视图，压缩 6 份，原始哈希匹配 6 份。以 ASCII JSON 序列化逐次计量，含重复展示，不含独立补丁。
原始 741,540 字节，展示 156,049 字节，节省 585,491 字节（78.96%），最大单份 40,909 字节。

## 进化与检查点

没有已提交的 R1 检查点。训练和验证未形成可准入结论，无法推算完整单轮成本。

共享验证探针 s006 在执行器请求开始后约 24.7526 秒收到百炼 SSE 错误 invalid_parameter_error，诊断指出重复工具调用。流中没有最终用量或完成标志。执行器收到本地 503，代理随后拒绝教练继续调用并返回本地 402。没有触及 1,200 秒流式时限或 35M 预算。
内层教练完成 7 轮，外层 0 轮。3 次训练探针和 4 个共享验证探针判分均为未通过，另 1 个共享验证探针未进入判分。未产生完整验证聚合。候选 h₁ 未提交，训练和共享验证正式分数、准入或回滚、g₁ 差异、硬审计、软污染遥测均不适用。
未完成的环节不推断结果，不将缺失判分记为答错。
内层及外层已结算调用见账本。已返回的探针请求如下。
- training_replay 1
- training_fix_probe 2
- validation_aggregate 1
- training_ablate 0
- training_substitute 0
- s006 · probe · shared_validation · RuntimeError，求解与判分启动次数分别为 1、0。
- executor 未完整结算，状态 unknown，预留 417,286，流事件 378，结束标记 False，用量字段 False。

## 逐题判分

| 槽位 | 用途 | 分区 | 任务摘要前 12 位 | 通过 |
|---|---|---|---|---|
| s000 | probe | train | 573d65b0d8d5 | False |
| s001 | probe | train | 2550c1063c29 | False |
| s002 | probe | train | 79649db83664 | False |
| s003 | probe | shared_validation | fdf8bc147263 | False |
| s004 | probe | shared_validation | 8bdff031d313 | False |
| s005 | probe | shared_validation | 0dff0bfa0b26 | False |
| s007 | probe | shared_validation | b975a9950c5f | False |

## 账本

| 角色 | 调用 | Token |
|---|---:|---:|
| optimizer | 7 | 295,763 |
| outer_meta | 0 | 0 |
| executor | 415 | 9,158,192 |
| provider_probe | 1 | 215 |

R1 进化确认 9,453,955，含微核验新增确认 9,454,170 / 35,000,000 Token，加历史基线及前次失败尝试已确认 25,578,134 后累计 35,032,304。提示缓存命中率 92.362%。
retained 417286，unknown_requests 1，bound_violations 0，http_429 0，sdk_retries 0，automatic_retries 0。

## 归档与停机

私有交付 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r1_v4/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 `91ab0b90e3facb37b95d66a9df0f0ce1db1bd0a8692cb6d732c48b2ddff04bc7`。
星云活动作业 0，ROCK 活动实例 0（核对 17 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。
- stage1c_authorized = false
- verse_full_evolution_authorized = false
- phase2c_1_evolution_authorized = true
- sealed_test_model_eval_authorized = false
