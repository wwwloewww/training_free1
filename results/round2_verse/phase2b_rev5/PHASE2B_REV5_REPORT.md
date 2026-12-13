# Phase 2B-Rev5 验收简报

本轮状态：**failed**。2B-0 passed；2B-1 failed；2B-2 not_run_failed_prior_gate；2B-3 not_run_failed_prior_gate。门禁原因：Mandatory Qwen probe failed: stop before all later models/stages；未满足项：qwen_json_closure_at_least_95pct。

本轮新增 **232 次请求、424,604 Token**；结转 Rev3/Rev4 的 284 次 / 671,727 Token 后，累计 **516 次、1,096,331 确认 Token**。确认加保守预留 **1,096,331 / 20,000,000**，未知请求 **0**。子阶段上限为 0 / 4M / 5M / 11M，可选模型各 600K；历史事件行保留，只有新副本的授权预算策略迁移。

原生协议为 VERSE_NATIVE_OPENAI_TOOLS_V1：标准 tools 定义、按 index 拼接 tool_calls、保留原始 reasoning_content、完整工具 ID 配对与 Schema 校验。仅允许 auto/none，截断/缺失 usage/非法参数拒绝，不从 content 解析工具，也不二次反转义。配置中为 GLM-5 的有工具流式请求显式设置 tool_stream=true；Qwen/DeepSeek/MiniMax 默认省略。可选模型本轮未进入真机调用。所有请求零 SDK 重试、零模型回退。

零 Token Gate2B-0 的单测与真实隔离结果见 [单测](unit_tests_2b.json)：104/104通过（保留原84项，新增20项原生协议测试）；17角色 PID1/UID、7对并发 g/h、双域并发初始化及调用前 S0 防篡改全部通过。

主力套件每模型20×6轮，19/20达标；12轮压力独立报告，三级输出阶梯保持4K/16K/32K。批内不因其他对话失败取消；主力失败则停止可选模型及后续阶段。可选模型各10×6轮与三级阶梯，单模型失败仅隔离该模型。

| 模型 | 状态 | 标准闭环 | 闭环率 | 12轮压力 | 4K/16K/32K |
| --- | --- | --- | --- | --- | --- |
| qwen4-max | passed | 20/20 | 1.0 | True | 通过/通过/通过 |
| qwen3.6-plus-2026-04-02 | failed | 13/20 | 0.65 | False | 通过/通过/通过 |
| deepseek-v4-pro | not_probed | —/— | — | — | 未测 |
| glm-5 | not_probed | —/— | — | — | 未测 |
| MiniMax-M2.5 | not_probed | —/— | — | — | 未测 |

参数取证：标准套件7次失败及独立压力对话1次失败均为 store_diff.diff 丢失末尾 U+000A，91字符变为90字符。原生响应与严格解码后的值一致；未补写换行、未修复响应、未重判分。两主力的原生单步解码率均为100%，Qwen3压力对话在第2次调用处失败。回读另外核验了569条历史工具调用和440条存在的 reasoning 字段原样保留。

执行资源为 Nebula CPU12 / 24GiB / GPU0。SWE217 延后至 Phase2C-0、未预取镜像；TB16仅附录。三项批准契约逐字复用。未授权 Stage1C、完整进化或封存集模型评测。真实双域标定、单轮微冒烟、完整 g.diff 与观测成本推算分别见对应 JSON；未运行项保持 not_run/null。

780个基线 Git 文件、13,201条历史对象元数据按获批分层策略核验；884早期对象元数据全量比对，3个固定样本及 Rev2/Rev3/Rev4 各3份归档全量 CLI 读回、逐成员 SHA 校验。任意元数据漂移均触发完整字节回退并 fail-closed。所有新归档在独立 Rev5 OSS 前缀保存并全量验 SHA 后清理本地副本。旧目录、旧账本与旧对象只读，LOG.md仅追加。

最终归档、清理与停机事实见 [归档](delivery_archive.json)、[本地清理](local_storage_cleanup.json)、[进程终态](final_process_shutdown.json)。推送main并核对远端SHA后停止，等待人工审阅。

证据：[验收](phase2b_acceptance.json)、[原生协议](codec_contract_symmetry_audit.json)、[探针](provider_probes.json)、[参数保真](argument_fidelity_diagnostic.json)、[原生实流核验](native_flight_audit.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[预算](token_summary.json)、[后续推算](phase2c_budget_projection.json)、[历史](historical_integrity.json)。
