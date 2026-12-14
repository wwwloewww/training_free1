# Phase 2B-Rev8 续跑验收

阶段状态为 2B-0 passed，2B-1 passed，2B-2 failed，2B-3 not_run_failed_prior_gate。

正式零 Token 门控验收记录覆盖 150 项回归。SWE 正式判分 8/10，IMO 正式判分 0/10。

本轮新增 486 次模型调用，确认 8,744,333 Token。含历史预留累计 14,885,042/20,000,000 Token。本轮新增未知用量 0 笔。

第 9 道 SWE 在下一笔请求的本地预算准入处止损，角色代理返回 HTTP 402。2B-2 累计计费 12,385,803 / 13,000,000 Token。已正式判分的 SWE 中有 4 道通过，完整 10 题分数缺失。IMO 完成 10 道执行，未生成正式分数。见[预算止损证据](calibration_budget_stop.json)。

[总验收](phase2b_acceptance.json)、[预算账本](token_summary.json)、[历史核验](historical_integrity.json)、[归档回执](delivery_archive.json)、[SWE 标定](s0_calibration_swe.json)、[IMO 标定](s0_calibration_imo.json)、[微冒烟回执](smoke_round_summary.json)、[预算推算](phase2c_budget_projection.json)、[停机回执](final_process_shutdown.json)。
