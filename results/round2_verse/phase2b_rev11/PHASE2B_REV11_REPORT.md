# Phase 2B-Rev11 验收

阶段状态为 2B-0 passed，2B-1 passed，2B-2 passed，2B-3 failed。

冻结 IMO 验证集正式离线判分 10/10，合法标签率 100%，精确标签准确率 60%，标准化 MAE 0.343。

SWE 结转 8/10 道正式判分，其中 4 道通过。人工净空豁免给出的完整 10 题通过率边界为 40%–60%。

本轮新增 333 次模型调用，确认 4,071,212 Token。计入历史永久预留的累计用量为 18,956,254 / 50,000,000 Token。

止损停在 2B-3。具体证据见总验收。

内层优化器达到 1,800 秒墙钟上限，未交付角色结果。外层自更新未启动，归档保留 0 字节的 smoke_g.diff。止损前共完成 11 局 SWE 执行和正式判分。 [超时诊断](failure_diagnostic.json)

[总验收](phase2b_acceptance.json) · [历史完整性](historical_integrity.json) · [归档](delivery_archive.json) · [停机](final_process_shutdown.json)
