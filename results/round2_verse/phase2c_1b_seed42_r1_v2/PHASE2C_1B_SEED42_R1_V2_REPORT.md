# Phase 2C-1B · Seed 42 · R1 v2

**作业失败，未自动重跑。** 仅授权第 1 轮，已停止。未进入 R2、其他种子、最终验证或封存测试。

星云 `01a28475e30e3ec8f21295a54ff3ab7a` · FAILED · 631 秒 · nebula_dev · 12 CPU / 0 GPU。
离线、打包、归档前测试分别通过 28 / 28 / 28 项，测试模型调用 0。包含 30 秒宿主重叠与 1 毫秒串行间隔、1 纳秒冲突、端点相接及身份与边界反例。

## 基线与隔离

按人工豁免在 `5211b966ba27205d5fd08e5887342f1ec7c1c06e` 核验隔离包 `13f8145bbe7c6203fb59f0f7402ccf346343ac6c62956c5de360d9d9ae81347c`，64 成员。S₀ 训练 2/5，共享验证 1/5。跳过 Gate 0，基线重算 0 次。历史 558 次调用独立保存。
- h₀ 树匹配 `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`
- g₀ 树匹配 `3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d`
- 源清单 `2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca`
- 切分 `bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404`


## Stage 0

thinking_budget = 16384，子预算已确认 0 / 20,000 Token，已计入总账。
- qwen4-max，HTTP 400，未收到模型标识和结束原因，确认 0 Token，异常 HTTPError。
错误响应提及 thinking_budget。仅保存错误正文哈希与参数命中标记，无法区分参数不支持、取值限制或与 max_tokens=256 的组合限制。无最终 usage，计费未知。
- qwen3.7-plus-2026-05-26 按快速失败规则未请求，兼容性未知。

微核验未通过。仅在本机恢复核验基线，云端未进入基线恢复、ROCK 或 R1。角色容器共 0 个。候选训练和验证分数、准入、g₁ 改动和审计均不适用。优化器及外层自更新均为 0 轮。
无角色回执，完整区间 0，重叠 0，冲突 0。

## R1 结果

中止于 `thinking_budget_preflight`，错误类型 `HTTPError`。详见脱敏摘要中的失败位置。
没有已提交的 R1 检查点。训练和验证未形成可准入结论，无法推算完整单轮成本。
未完成的环节不推断结果，不将缺失判分记为答错。
内层及外层已结算调用见账本。已返回的探针请求如下。
- training_replay 0
- training_fix_probe 0
- validation_aggregate 0
- training_ablate 0
- training_substitute 0
- provider_probe 未完整结算，状态 unknown，预留 18,000，流事件 0，结束标记 False，用量字段 False。

本轮未进入逐题判分。

## 账本

| 角色 | 调用 | Token |
|---|---:|---:|
| optimizer | 0 | 0 |
| outer_meta | 0 | 0 |
| executor | 0 | 0 |
| provider_probe | 1 | 0 |

R1 进化确认 0，含微核验新增确认 0 / 35,000,000 Token，加历史基线及前次失败尝试已确认 22,349,281 后累计 22,349,281。提示缓存命中率 无数据。
retained 18000，unknown_requests 1，bound_violations 0，http_429 0，sdk_retries 0，automatic_retries 0。

## 归档与停机

私有交付 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r1_v2/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 `d40da908b36afc5e3963b12cda4d87b2f2a2831b6edf2adbefe3ae771244b220`。
星云活动作业 0，ROCK 活动实例 0（核对 0 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。
- stage1c_authorized = false
- verse_full_evolution_authorized = false
- phase2c_1_evolution_authorized = true
- sealed_test_model_eval_authorized = false
