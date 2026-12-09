# training_free1

按 [实验指导书](EXPERIMENT_SPEC_ROUND1.md) 执行 training-free HyperAgents 研究，Stage 1A 已获人工审阅放行，Stage 1B 三个原始种子均已完成15代源域进化（不含Gen0）。

[Stage 1B 原始验收简报](results/round1/stage1b_source/REPORT.md)：科学红线与硬预算核验通过，三个种子均无符合明确元侧实质修改规则的 I_T，负结果及28份共享改动补丁完整保留。实测119,318,580 Tokens，21笔未知用量继续全额预留6,300,000，上界125,618,580低于240M；原自动“未知请求为0”项未通过，现已按[人工裁定](results/round1/stage1b_forensics/human_acceptance.json)豁免该项、正式验收通过。原审计、48个检查点及账本永久保留，不改写未知用量。所有调度进程已退出，**未启动Stage 1C**。历次失败及同种子断点恢复见[恢复记录](results/round1/stage1b_source/RECOVERY.md)。

[零成本归档法医核查](results/round1/stage1b_forensics/REPORT.md)已整理三份被拒元侧Diff、四份高分任务Diff、共享工具层对比及46个历史读取窗口交叉表；分析全程只读本地归档、0网络/模型调用。Stage 1B-v2与Stage 1C路线均待后续人工决定。

[OSS归档与本地清理核验](results/round1/storage_audit/REPORT.md)：90个既有归档及5个补充包已完整回读核验，包含原48个检查点和完整账本。本地work原始中间数据与缓存已按用户要求删除，保留私有恢复索引；后续复算先从OSS恢复，严禁重置账本。项目外测试保险库的迁移/删除被自动审批拦截，等待具体载荷授权；代码、轻量报告、开发环境及认证配置保留。

[Stage 1A-Rev2 原始验收简报](results/round1/stage1a_rev2/REPORT.md)与49M历史账本永久保留。2026-12-08人工豁免修复前11笔GLM未知预留项并授权Stage 1B，详见[放行记录](results/round1/stage1b_source/stage1a_release.json)、[两项启动核查](results/round1/stage1b_source/preflight.json)和[Stage 1B预注册约定](notes/STAGE1B_PROTOCOL.md)。三个独立种子各80M硬预算，仅paper_review训练/验证；完成并推送后停止，禁止自动启动Stage 1C。

[验收闸门](results/round1/stage1a_rev2/acceptance.json) · [完整 Token 汇总](results/round1/stage1a_rev2/token_summary.json) · [来源与归档校验](results/round1/stage1a_rev2/provenance.json) · [LOG.md](LOG.md)

原版 S₀ 的四条件 0/50 及原阶段未通过结果保留在 [stage1a_smoke](results/round1/stage1a_smoke/REPORT.md)。仓库仅收录代码、切分 ID、紧凑结果与补丁；数据、凭据及原始轨迹不入 Git。
