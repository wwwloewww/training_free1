# Phase 2C-1B · Seed 42 · R2–R3 v2

**提前停止，未自动重跑。** 本次仅授权 R2、R3，未进入 R4、其他种子、最终验证或封存测试。

星云 `01a287ffbd1d43da12db26bd4fbeaf02` · FAILED · 12,542 秒 · nebula_dev · 12 CPU / 0 GPU。
离线、打包、归档前测试分别通过 66 / 66 / 66 项，测试模型调用 0。
基线提交 `7a424e7c752cbc4531888c55a4d160096cb728b2`，源清单 `2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca`，切分 `bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404`。五个冻结文件与历史封存链均已复核。
Stage 0 · qwen3.7-plus-2026-05-26 · HTTP 200 · max_tokens 4096 · thinking_budget 16384 · 133 / 25,000 Token，已计入新增用量。

从已核验的隔离基线和 R1 恢复两代历史及 3 份失败训练轨迹。S₀ 与 R1 重算调用均为 0，未重新上传 R1。保留验证分 0.2。
- h₁ = h₀ `a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914`
- g₀ `3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d`
- g₁ `dab01357639e466ecf96f6a997ff1b7795982fd4fafc5755fa6a7723723de4ef`

中止于 round-2_validation，错误类型 TimeoutError。下表中 R2 共享验证采用离线复核结果，未提交为轮次成绩。

## 四阶段对照

| 阶段 | 训练 | 共享验证 | 保留验证分 | 准入 | 循环截停次数与槽位 | 调用 | Token | 秒 |
|---|---:|---:|---:|---|---|---:|---:|---:|
| S₀ | 2/5 | 1/5 | 0.2 | 人工采纳 | 未启用 | 558 | 16,168,060 | 未独立计时 |
| R1 | 2/5 | 1/5 | 0.2 | 回滚 | 1 s005 | 921 | 19,964,817 | 7659.15 |
| R2 | 1/5 | 1/5 | 沿用前轮 | 未提交 | 3 s005 s006 s019 | 1129 | 22,324,951 | — |
| R3 | 已判 0/5 | 已判 0/5 | 沿用前轮 | 未提交 | 0  | 0 | 0 | — |

## R2 确认超时与离线复核

R2 训练 1/5，验证 1/5 为事后离线复核值，不能作为已完成的轮次。5 份验证中仅 s023 的回执在 worker 等待期间到达。原始判分日志已全部核验，无模型重算或 pytest 重跑。未作准入决策，仍保留 R1 验证分 0.2。R3 未启动。
确认延迟为 s019 3859 秒、s020 3653 秒、s021 3307 秒、s022 3362 秒，均超过 900 秒。四份新诊断的 complete 表示 ROCK 输出回读已完成。worker 最终栈停在 grade_ack。
北京时间 18:22:36 至 19:19:36，Mac 电源记录显示进入睡眠后未正常唤醒。更早也多次短暂唤醒后进入睡眠。本机确认进程无法持续在线，19:19:55 至 19:19:57 的回执晚于 worker 结束时间 18:41:06。备用轮询也运行在同一台 Mac 上。后续应使用独立常在线的可信确认端，先做本机断开演练。
未生成 g₂ 或 g₃，逐轮及累计差异、外层硬审计和软污染遥测均不适用。唯一可恢复检查点仍是 R1。

## 前序取证与本次工程修复

前序 s015 完成 6 次模型调用。前五轮 25 个操作均与沙箱匹配。第六轮 stdout 共 2,463 字节，SHA-256 相符。stderr 哈希请求在 ROCK 平台为 HTTP 200，在沙箱访问与命令记录中均未找到，未继续读取 stderr。将故障定位至该只读请求链路，平台内部错误码仍未知。取证及用户授权见 r2_s015_forensics.json 与 s015_rock_crosscheck.json。
v2 只对幂等读取做至多三次短退避重试，拒绝重放模型或写操作。以 32 KiB 块回读 Base64，核验两路原始长度及 SHA-256，在解析前保存完整判分字节。宿主工具异常原子留证。
本轮 ROCK 日志读取重试 0 次，工具异常记录 4 份。
- s019 · official_grade · complete · tool_failure
- s020 · official_grade · complete · tool_failure
- s021 · official_grade · complete · tool_failure
- s022 · official_grade · complete · tool_failure
- round-2 未提交，实测角色 25，重叠 54 对，冲突 0 对。
R3 未形成可恢复检查点，缺少外推后三轮成本所需的完整实测数据。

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

教练最大请求 270,649 字节，输入欠估 0 笔。按展示次数统计，7 份轨迹中压缩 7 份，原始哈希匹配 7 份。
原始 824,949 字节，展示 182,723 字节，节省 642,226 字节，最大单份 40,909 字节。上限 48 KiB，原始轨迹仅存私有 OSS。
本轮本地断路器命中 3 次。命中题的原补丁、独立 pytest 判分及 normal_completion=False 联合核验结果为 True。

| 轮次 | 槽位 | 用途 | 分区 | 任务摘要前 12 位 | 正常结束 | 循环截停 | 通过 | 确认方式 |
|---|---|---|---|---|---|---|---|---|
| round-2 | s000 | probe | train | 573d65b0d8d5 | True | False | False | 在线 |
| round-2 | s001 | probe | train | 2550c1063c29 | True | False | False | 在线 |
| round-2 | s002 | probe | train | 79649db83664 | True | False | False | 在线 |
| round-2 | s003 | probe | train | 79649db83664 | True | False | False | 在线 |
| round-2 | s004 | probe | shared_validation | b975a9950c5f | True | False | False | 在线 |
| round-2 | s005 | probe | shared_validation | fdf8bc147263 | False | True | False | 在线 |
| round-2 | s006 | probe | shared_validation | 35e46ee938fd | False | True | False | 在线 |
| round-2 | s007 | probe | shared_validation | 8bdff031d313 | True | False | False | 在线 |
| round-2 | s008 | probe | shared_validation | 0dff0bfa0b26 | True | False | False | 在线 |
| round-2 | s009 | probe | shared_validation | 35e46ee938fd | False | False | False | 在线 |
| round-2 | s010 | probe | shared_validation | fdf8bc147263 | True | False | True | 在线 |
| round-2 | s011 | probe | shared_validation | 8bdff031d313 | True | False | False | 在线 |
| round-2 | s012 | probe | shared_validation | 0dff0bfa0b26 | True | False | False | 在线 |
| round-2 | s013 | probe | shared_validation | b975a9950c5f | True | False | False | 在线 |
| round-2 | s014 | candidate_train | train | 3cf0ad496a8d | True | False | False | 在线 |
| round-2 | s015 | candidate_train | train | ce6291605775 | True | False | True | 在线 |
| round-2 | s016 | candidate_train | train | 2550c1063c29 | True | False | False | 在线 |
| round-2 | s017 | candidate_train | train | 79649db83664 | True | False | False | 在线 |
| round-2 | s018 | candidate_train | train | 573d65b0d8d5 | True | False | False | 在线 |
| round-2 | s019 | candidate_validation | shared_validation | fdf8bc147263 | False | True | True | 迟到，离线复核 |
| round-2 | s020 | candidate_validation | shared_validation | 8bdff031d313 | True | False | False | 迟到，离线复核 |
| round-2 | s021 | candidate_validation | shared_validation | b975a9950c5f | True | False | False | 迟到，离线复核 |
| round-2 | s022 | candidate_validation | shared_validation | 35e46ee938fd | False | False | False | 迟到，离线复核 |
| round-2 | s023 | candidate_validation | shared_validation | 0dff0bfa0b26 | True | False | False | 在线 |

## 账本

| 角色 | 调用 | Token |
|---|---:|---:|
| optimizer | 15 | 778,067 |
| outer_meta | 0 | 0 |
| executor | 1114 | 21,546,884 |
| provider_probe | 1 | 133 |

R2–R3 进化确认 22,324,951，含微核验新增确认 22,325,084 / 55,000,000 Token，历史 68,272,989，累计 90,598,073。提示缓存命中率 92.070%。
R3 启动安全预留为一个教练与五个执行器各一次最大请求上界，共 7,409,084 Token。实际支出按账本结算。
retained 0，unknown_requests 0，bound_violations 0，http_429 0，http_402 0，sdk_retries 0，automatic_retries 0。

## 归档与停机

私有交付 `oss://dlporn-data-crawler/visual-intelligence/shucaizhou/training-free1/round2_verse/phase2c_1b_seed42_r2_3_v2/delivery/evidence.tar.gz`，CLI 全量回读 SHA-256 `92cee9daaccb81ad9c6759c62cc2f27ff0a2ad448748efb0d5e9287b557d5e96`。
星云活动作业 0，ROCK 活动实例 0（核对 54 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。
- stage1c_authorized = false
- verse_full_evolution_authorized = false
- phase2c_1_evolution_authorized = true
- sealed_test_model_eval_authorized = false
