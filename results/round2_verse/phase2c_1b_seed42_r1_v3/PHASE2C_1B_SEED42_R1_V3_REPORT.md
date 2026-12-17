# Phase 2C-1B · Seed 42 · R1 v3

**作业失败，未自动重跑。** 仅授权第 1 轮，已停止。未进入 R2、其他种子、最终验证或封存测试。

星云 `01a28494b42df6e0379d817d47949809` · FAILED · 3884 秒 · nebula_dev · 12 CPU / 0 GPU。
离线、打包、归档前测试分别通过 34 / 34 / 34 项，测试模型调用 0。包含 30 秒宿主重叠与 1 毫秒串行间隔、1 纳秒冲突、端点相接及身份与边界反例。

## 基线与隔离

按人工豁免在 `a8a7855b180bcac7e57fe4d671694936be8e7da5` 核验隔离包 `13f8145bbe7c6203fb59f0f7402ccf346343ac6c62956c5de360d9d9ae81347c`，64 成员。S₀ 训练 2/5，共享验证 1/5。跳过 Gate 0，基线重算 0 次。历史 558 次调用独立保存。
- h₀ 树匹配 `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`
- g₀ 树匹配 `3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d`
- 源清单 `2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca`
- 切分 `bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404`


## Stage 0

仅执行器传 thinking_budget = 16384，微核验 max_tokens = 4096，教练不传 thinking_budget，子预算 197 / 25,000 Token，已计入总账。
- qwen3.7-plus-2026-05-26，HTTP 200，标识匹配 True，结束原因 stop，确认 197 Token，异常 无。
PID 1 实测区间共 4 个角色，启动和退出回执均完整，重叠 3 对，冲突 0 对。仅宿主清理重叠的同编号复用 0 对。

## R1 结果

中止于 `round-1_optimizer`，错误类型 `RuntimeError`。详见脱敏摘要中的失败位置。

内层教练完成 6 轮，外层 0 轮。第 6 轮请求 951,484 字节，离线重建逐字节匹配。两次训练修复探针返回完整轨迹后，重建的第 7 轮请求体 1,171,930 字节，另加 28,672 字节开销，合计 1,200,602 字节，超过本地上限 983,616 字节。
离线复现本地代理 Wire cap 拦截。角色侧收到 HTTP 400，第 7 轮未预留也未外发。所有已发送请求均已结算。3 次训练探针判分均为未通过，不计入正式候选成绩。尚未提交候选，无准入或回滚决定，g₁ 文件、差异字节、硬审计与污染遥测不适用。
没有已提交的 R1 检查点。训练和验证未形成可准入结论，无法推算完整单轮成本。
未完成的环节不推断结果，不将缺失判分记为答错。
内层及外层已结算调用见账本。已返回的探针请求如下。
- training_replay 1
- training_fix_probe 2
- validation_aggregate 0
- training_ablate 0
- training_substitute 0

## 逐题判分

| 槽位 | 用途 | 分区 | 任务摘要前 12 位 | 通过 |
|---|---|---|---|---|
| s000 | probe | train | 573d65b0d8d5 | False |
| s001 | probe | train | 2550c1063c29 | False |
| s002 | probe | train | 79649db83664 | False |

## 账本

| 角色 | 调用 | Token |
|---|---:|---:|
| optimizer | 6 | 885,085 |
| outer_meta | 0 | 0 |
| executor | 143 | 2,343,571 |
| provider_probe | 1 | 197 |

R1 进化确认 3,228,656，含微核验新增确认 3,228,853 / 35,000,000 Token，加历史基线及前次失败尝试已确认 22,349,281 后累计 25,578,134。提示缓存命中率 85.612%。
retained 0，unknown_requests 0，bound_violations 0，http_429 0，sdk_retries 0，automatic_retries 0。

## 归档与停机

私有交付 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r1_v3/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 `19db4bb062b7c8c963bbfcb275709d0369e246b6e943d4a877cef94a66bb4bde`。
星云活动作业 0，ROCK 活动实例 0（核对 7 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。
- stage1c_authorized = false
- verse_full_evolution_authorized = false
- phase2c_1_evolution_authorized = true
- sealed_test_model_eval_authorized = false
