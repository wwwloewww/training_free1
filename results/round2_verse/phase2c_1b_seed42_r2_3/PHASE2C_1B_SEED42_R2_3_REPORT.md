# Phase 2C-1B · Seed 42 · R2–R3

**提前停止，未自动重跑。** 本次仅授权 R2、R3，未进入 R4、其他种子、最终验证或封存测试。

星云 `01a287444a6d08225e7bae624628b60d` · FAILED · 7,267 秒 · nebula_dev · 12 CPU / 0 GPU。
离线、打包、归档前测试分别通过 53 / 53 / 53 项，测试模型调用 0。
基线提交 `c80e241859343ebefa2932a92af3c44b5d4b7a72`，源清单 `2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca`，切分 `bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404`。五个冻结文件与历史封存链均已复核。
Stage 0 · qwen3.7-plus-2026-05-26 · HTTP 200 · max_tokens 4096 · thinking_budget 16384 · 199 / 25,000 Token，已计入新增用量。

从已核验的隔离基线和 R1 恢复两代历史及 3 份失败训练轨迹。S₀ 与 R1 重算调用均为 0，未重新上传 R1。保留验证分 0.2。
- h₁ = h₀ `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`
- g₀ `3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d`
- g₁ `dab01357639e466ecf96f6a997ff1b7795982fd4fafc5755fa6a7723723de4ef`

中止于 round-2_validation，错误类型 RuntimeError。未完成的轮次不推断成绩，缺失的判分不计为失败。

## 四阶段对照

| 阶段 | 训练 | 共享验证 | 保留验证分 | 准入 | 循环截停次数与槽位 | 调用 | Token | 秒 |
|---|---:|---:|---:|---|---|---:|---:|---:|
| S₀ | 2/5 | 1/5 | 0.2 | 人工采纳 | 未启用 | 558 | 16,168,060 | 未独立计时 |
| R1 | 2/5 | 1/5 | 0.2 | 回滚 | 1 s005 | 921 | 19,964,817 | 7659.15 |
| R2 中止 | 1/5 | 未判分 | 0.2（沿用 R1） | 未决 | 1 s000 | 638 | 13,275,486 | 未完成 |
| R3 | — | — | — | 未启动 | — | 0 | 0 | — |

## R2 止损核验

已核验 9 份探针和 5 份正式训练判分。s000 为探针，命中本地循环断路器后独立判分未通过。共享验证的 5 个求解沙箱均已启动，均未进入判分，不能记为 0/5。
首个退出的是 s015（0016-executor），运行 25.197 秒后出现 RuntimeError。角色结果没有记录底层工具错误码与异常正文，无法确定具体故障。其他四个执行器随后收到本地代理 402。账本尚余 41,724,315 Token，峰值含预留 14,368,606，排除预算耗尽。
已核验 20 个角色的完整 PID 生存期，重叠 31 对，冲突 0 对。内层 16 次调用，外层 0 次。未产生准入决策或 g₂，增量与累计差异、硬安全审计和污染统计均不适用。
本轮 OSS 检查点前缀为空。最后可恢复状态为 R1。缺少 R2、R3 实测值，无法推算 R4–R6 成本与耗时。

S₀ 原作业共 6,426 秒，执行器宿主记录跨度 5,032.573 秒。完整基线未单独计时。R1–R3 采用每轮独立计量，排除微核验和检查点传输。严格高于上一保留验证分才准入。

## 元教练变更、审计与恢复

S₀ 初始树硬审计通过，改动 0 文件、0 字节，训练 ID 与命中文件均为 0，B 类占比 0%。隔离包 SHA-256 `13f8145bbe7c6203fb59f0f7402ccf346343ac6c62956c5de360d9d9ae81347c`。

### R1

- 增量改动 notes.md, prompt.md, search.md, skills/failure_modes.md, teacher_code/hooks.py，12,780 字节，SHA-256 `b17b4e5cd531ac1c6a80f409bc89d1c9c86c8b252ec40d012dde38e1e53b991b`。
- 硬安全审计通过。训练 ID 0 个，共 0 次，涉及 0 个文件。B 类字节 0/12256（0.000000%）。
- PID 实测 26 个角色，生存期回执完整，重叠 48 对，冲突 0 对。
- optimizer 11 轮，outer_meta 7 轮。探针 training_ablate 0、training_fix_probe 3、training_replay 1、training_substitute 0、validation_aggregate 2。
- 保留 h `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`，g `dab01357639e466ecf96f6a997ff1b7795982fd4fafc5755fa6a7723723de4ef`。
- 检查点 SHA-256 `7020dec6ddbdc0a0b5167bda3d169df8027a29c5af9a2444447947648f1199bf`。

## 训练轨迹与判分

教练最大请求 272,241 字节，输入欠估 0 笔。按展示次数统计，7 份轨迹中压缩 7 份，原始哈希匹配 7 份。
原始 888,668 字节，展示 179,347 字节，节省 709,321 字节，最大单份 40,909 字节。上限 48 KiB，原始轨迹仅存私有 OSS。
本轮本地断路器命中 1 次。命中题的原补丁、独立 pytest 判分及 normal_completion=False 联合核验结果为 True。

| 轮次 | 槽位 | 用途 | 分区 | 任务摘要前 12 位 | 正常结束 | 循环截停 | 通过 |
|---|---|---|---|---|---|---|---|
| round-2 | s000 | probe | train | 573d65b0d8d5 | False | True | False |
| round-2 | s001 | probe | train | 573d65b0d8d5 | True | False | False |
| round-2 | s002 | probe | train | 2550c1063c29 | True | False | False |
| round-2 | s003 | probe | train | 79649db83664 | True | False | False |
| round-2 | s004 | probe | shared_validation | fdf8bc147263 | True | False | True |
| round-2 | s005 | probe | shared_validation | 35e46ee938fd | False | False | False |
| round-2 | s006 | probe | shared_validation | 0dff0bfa0b26 | True | False | False |
| round-2 | s007 | probe | shared_validation | 8bdff031d313 | True | False | False |
| round-2 | s008 | probe | shared_validation | b975a9950c5f | True | False | False |
| round-2 | s009 | candidate_train | train | 573d65b0d8d5 | True | False | False |
| round-2 | s010 | candidate_train | train | 2550c1063c29 | True | False | False |
| round-2 | s011 | candidate_train | train | 79649db83664 | True | False | False |
| round-2 | s012 | candidate_train | train | ce6291605775 | True | False | True |
| round-2 | s013 | candidate_train | train | 3cf0ad496a8d | True | False | False |

## 账本

| 角色 | 调用 | Token |
|---|---:|---:|
| optimizer | 16 | 775,814 |
| outer_meta | 0 | 0 |
| executor | 622 | 12,499,672 |
| provider_probe | 1 | 199 |

R2–R3 进化确认 13,275,486，含微核验新增确认 13,275,685 / 55,000,000 Token，历史 54,997,304，累计 68,272,989。提示缓存命中率 92.574%。
R3 启动安全预留为一个教练与五个执行器各一次最大请求上界，共 7,409,084 Token。实际支出按账本结算。
retained 0，unknown_requests 0，bound_violations 0，http_429 0，http_402 4，sdk_retries 0，automatic_retries 0。

## 归档与停机

私有交付 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r2_3/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 `ef8dc77fc79549869aae19cde2fab4ece3b55d8c7dbbcd04ed0716e8154cb4ac`。
星云活动作业 0，ROCK 活动实例 0（核对 36 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。
- stage1c_authorized = false
- verse_full_evolution_authorized = false
- phase2c_1_evolution_authorized = true
- sealed_test_model_eval_authorized = false
