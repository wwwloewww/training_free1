# Phase 2C-1B · Seed 42 · R1 v5

**检查点已提交并异目录恢复核验。** 仅授权第 1 轮，已停止。未进入 R2、其他种子、最终验证或封存测试。

星云 `01a286b3d549a6b566383b35411bb0a7` · SUCCESS · 8394 秒 · nebula_dev · 12 CPU / 0 GPU。
离线、打包、归档前测试分别通过 47 / 47 / 47 项，测试模型调用 0。包含 30 秒宿主重叠与 1 毫秒串行间隔、1 纳秒冲突、端点相接及身份与边界反例。

## 基线与隔离

按人工豁免在 `71d7beba9c5aa9a7c4964364efa9e0d06e852fc3` 核验隔离包 `13f8145bbe7c6203fb59f0f7402ccf346343ac6c62956c5de360d9d9ae81347c`，64 成员。S₀ 训练 2/5，共享验证 1/5。跳过 Gate 0，基线重算 0 次。历史 558 次调用独立保存。
- h₀ 树匹配 `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`
- g₀ 树匹配 `3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d`
- 源清单 `2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca`
- 切分 `bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404`

## v4 s006 取证与本轮断路器

失败请求前有 51 个助手回合、51 次工具调用。末尾连续 1 次，最长连续 1 次，单签名最高累计 10 次。取证使用 0 Token。
相同调用连续 2 次或累计 5 次即在工具执行后停止该题。local_loop_cap_episodes = 1，槽位 s005。
命中题均标记 normal_completion = False。原补丁与独立 ROCK pytest 判分回执全量匹配情况为 True。
- s005 · probe · shared_validation，连续 2 次，累计 2 次，空补丁，官方 pytest 通过 = False。

## Stage 0

仅执行器传 thinking_budget = 16384，微核验 max_tokens = 4096，教练不传 thinking_budget，子预算 183 / 25,000 Token，已计入总账。
- qwen3.7-plus-2026-05-26，HTTP 200，标识匹配 True，结束原因 stop，确认 183 Token，异常 无。
PID 1 实测区间共 26 个角色，启动和退出回执均完整，重叠 48 对，冲突 0 对。仅宿主清理重叠的同编号复用 0 对。

## R1 结果


## 上界校准与训练轨迹

历史 150 笔最小、中位、最大倍比为 1.837511 / 2.476294 / 159.642857，欠估 0 笔。第七笔重建请求 1,171,930 字节，估算 589,549，通过。校准不调用模型。
本次教练最大外发请求 285,920 字节。本轮已结算请求中，输入估算低于实际的有 0 笔。
共 10 份训练轨迹视图，压缩 10 份，原始哈希匹配 10 份。以 ASCII JSON 序列化逐次计量，含重复展示，不含独立补丁。
原始 1,114,105 字节，展示 278,842 字节，节省 835,263 字节（74.97%），最大单份 42,917 字节。

## 进化与检查点

候选 h₁ 训练 2/5，共享验证 1/5。按验证分严格高于 0.2 的规则，回滚至 h₀。
g₁ 改动 notes.md, prompt.md, search.md, skills/failure_modes.md, teacher_code/hooks.py，差异 12780 字节，SHA-256 `b17b4e5cd531ac1c6a80f409bc89d1c9c86c8b252ec40d012dde38e1e53b991b`。硬安全审计通过。
软污染命中 0 个不同训练 ID，共 0 次，涉及 0 个文件。B 类字节 0/12256（0.000000%）。
optimizer 11 轮，outer_meta 7 轮。探针 training_ablate 0、training_fix_probe 3、training_replay 1、training_substitute 0、validation_aggregate 2。

## 可恢复检查点

- `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r1_v5/checkpoints/round-1/evidence.tar.gz`
- SHA-256 `7020dec6ddbdc0a0b5167bda3d169df8027a29c5af9a2444447947648f1199bf`
- 保留的 h₁ 树 `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`
- g₁ 树 `dab01357639e466ecf96f6a997ff1b7795982fd4fafc5755fa6a7723723de4ef`
- 按这一轮实测估算每轮 19,964,817 Token、7659.15 秒，仅有一个样本，后续轮次未获授权。

## 逐题判分

| 槽位 | 用途 | 分区 | 任务摘要前 12 位 | 通过 |
|---|---|---|---|---|
| s000 | probe | train | 573d65b0d8d5 | False |
| s001 | probe | train | 2550c1063c29 | False |
| s002 | probe | train | 79649db83664 | False |
| s003 | probe | shared_validation | 8bdff031d313 | False |
| s004 | probe | shared_validation | 0dff0bfa0b26 | False |
| s005 | probe | shared_validation | 35e46ee938fd | False |
| s006 | probe | shared_validation | fdf8bc147263 | True |
| s007 | probe | shared_validation | b975a9950c5f | False |
| s008 | probe | train | ce6291605775 | True |
| s009 | probe | shared_validation | 0dff0bfa0b26 | False |
| s010 | probe | shared_validation | fdf8bc147263 | True |
| s011 | probe | shared_validation | b975a9950c5f | False |
| s012 | probe | shared_validation | 8bdff031d313 | False |
| s013 | probe | shared_validation | 35e46ee938fd | False |
| s014 | candidate_train | train | 573d65b0d8d5 | False |
| s015 | candidate_train | train | 79649db83664 | False |
| s016 | candidate_train | train | 2550c1063c29 | False |
| s017 | candidate_train | train | ce6291605775 | True |
| s018 | candidate_train | train | 3cf0ad496a8d | True |
| s019 | candidate_validation | shared_validation | 35e46ee938fd | False |
| s020 | candidate_validation | shared_validation | 8bdff031d313 | False |
| s021 | candidate_validation | shared_validation | fdf8bc147263 | True |
| s022 | candidate_validation | shared_validation | 0dff0bfa0b26 | False |
| s023 | candidate_validation | shared_validation | b975a9950c5f | False |

## 账本

| 角色 | 调用 | Token |
|---|---:|---:|
| optimizer | 11 | 598,320 |
| outer_meta | 7 | 247,402 |
| executor | 903 | 19,119,095 |
| provider_probe | 1 | 183 |

R1 进化确认 19,964,817，含微核验新增确认 19,965,000 / 35,000,000 Token，加历史基线及前次失败尝试已确认 35,032,304 后累计 54,997,304。提示缓存命中率 91.930%。
retained 0，unknown_requests 0，bound_violations 0，http_429 0，sdk_retries 0，automatic_retries 0。

## 归档与停机

私有交付 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r1_v5/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 `8c45d916a144f46d4b8df1fa8bc81b12bda60263d0f54b0dd7d6a2158a16d33d`。
星云活动作业 0，ROCK 活动实例 0（核对 54 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。
- stage1c_authorized = false
- verse_full_evolution_authorized = false
- phase2c_1_evolution_authorized = true
- sealed_test_model_eval_authorized = false
