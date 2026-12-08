# training_free1

按 [实验指导书](EXPERIMENT_SPEC_ROUND1.md) 执行 training-free HyperAgents 研究，Stage 1A 已获人工审阅放行，Stage 1B 在Gen0遇到基础设施中断，正在准备保留原答案的恢复。

[Stage 1B 中断与恢复记录](results/round1/stage1b_source/RECOVERY.md)：106次请求精确结算、19次HTTP失败保留全部未知预留；三个种子尚无完整Gen0结果，不构成Stage 1B验收通过，未启动Stage 1C。

[Stage 1A-Rev2 原始验收简报](results/round1/stage1a_rev2/REPORT.md)与49M历史账本永久保留。2026-12-08人工豁免修复前11笔GLM未知预留项并授权Stage 1B，详见[放行记录](results/round1/stage1b_source/stage1a_release.json)、[两项启动核查](results/round1/stage1b_source/preflight.json)和[Stage 1B预注册约定](notes/STAGE1B_PROTOCOL.md)。三个独立种子各80M硬预算，仅paper_review训练/验证；完成并推送后停止，禁止自动启动Stage 1C。

[验收闸门](results/round1/stage1a_rev2/acceptance.json) · [完整 Token 汇总](results/round1/stage1a_rev2/token_summary.json) · [来源与归档校验](results/round1/stage1a_rev2/provenance.json) · [LOG.md](LOG.md)

原版 S₀ 的四条件 0/50 及原阶段未通过结果保留在 [stage1a_smoke](results/round1/stage1a_smoke/REPORT.md)。仓库仅收录代码、切分 ID、紧凑结果与补丁；数据、凭据及原始轨迹不入 Git。
