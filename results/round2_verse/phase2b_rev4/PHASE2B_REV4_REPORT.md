# Phase 2B-Rev4 验收简报

本轮最终状态：**failed**。2B-0 passed；2B-1 failed；2B-2 not_run_failed_prior_gate；2B-3 not_run_failed_prior_gate。门禁原因：Mandatory Qwen probe failed: stop before all later models/stages；未满足项：qwen_json_closure_at_least_95pct。本轮新增 **256 次真实请求、554,710 Token**；加上已接受 Rev3 的 28 次 / 117,017 Token，Phase2B 累计 **284 次 / 671,727 确认 Token**，确认加保守预留 **671,727 / 20,000,000**，未知请求 **0**。历史账本仅按已验证 SHA 复制到新前缀继续累计，没有覆盖或重置旧账本。

工程修订仅针对 V2 编码对称性和升级探针：启用工具时，历史助手的块列表及纯文本均进入精确 text/tool_calls 信封；多段文本按原顺序零插入字符拼接，用户工具结果进入独立 user_tool_results 与可选 user_text。严格 decode 函数与 Rev3 字节完全一致，旧 verse_content_blocks、非法 Schema、非法工具与配对错误仍拒绝。原 77 项加 7 项专项单测共 **84/84** 通过；17 个真实角色容器 PID1/UID 隔离、7 对实际并发 g/h、SWE/IMO 同时存活初始化屏障及 S0 三类调用前防篡改检查全部通过。

主力模型标准套件为20×6轮，达标线19/20；另有一条12轮压力对话独立报告。可选模型各10×6轮。单条解码失败不取消同批其他对话；预算/未知用量保护造成的不可测请求单独标记，不冒充模型错误或完整测量。每条对话拥有独立计费能力，原角色60/100回合上限未放宽。主力模型在批次边界裁决，失败即不启动下一个模型或后续阶段；可选家族始终维持正式进化 fail-closed。

| 模型 | 状态 | 标准闭环完成 | 标准闭环率 | 12轮压力 | 4K/16K/32K |
| --- | --- | --- | --- | --- | --- |
| qwen4-max | passed | 20/20 | 1.0 | True | 通过/通过/通过 |
| qwen3.6-plus-2026-04-02 | failed | 15/20 | 0.75 | True | 通过/通过/通过 |
| deepseek-v4-pro | not_probed | 0/10 | — | — | 未测 |
| glm-5 | not_probed | 0/10 | — | — | 未测 |
| MiniMax-M2.5 | not_probed | 0/10 | — | — | 未测 |

本次唯一未过项是主力组闭环率：qwen4-max20/20（100%），qwen3.6-plus15/20（75%），标准达标线19/20。两者三档边界及各自12轮压力对话均通过，标准套件真实单步解码率均100%，无旧信封/Schema/工具ID/工具选择错误；5次均为字符串内容多保留了一层JSON转义（3次多行diff、2次嵌套note）。诊断中额外解转义仅用于定位失真，原响应未修复、未重新判分，仍为15/20。40条标准对话均到达各自终态，删失0；Qwen3的5条失败在自己的真实错误处结束，不取消其他对话。未启动三个可选家族、2B-2/3或原生OpenAI tools方案。详见 [参数保真诊断](argument_fidelity_diagnostic.json)。

本轮使用 Nebula CPU12 / 24GiB / GPU0，未下载模型权重、未运行 Notebook、未启动扩展 SWE217 镜像预取。SWE217 延后至 Phase2C-0，语言兼容计数未测；TB16 仅为附录。双域标定与微冒烟的实际状态见逐项 JSON；未执行的指标保持 null，不把 Gate0 合成循环写成真实模型进化结果，也不把空占位 diff 写成模型产物。未启动 Phase2C、Stage1C 或任何封存集模型评测。

691 个基线 Git 文件及13,196条旧对象元数据按获批分层策略核对；884个早期对象的 size/ETag/LastModified 全量比较，固定3个旧样本 CLI 全量回读，Rev3三份归档及额外 Rev2三份小型归档均全包 CLI 与逐成员 SHA 校验。**本轮没有重复回读全部261GB历史**；任意元数据漂移都会触发完整字节回退并 fail-closed。批准的三项契约文件逐字复用，c2230a8 和全部历史目录/对象保持只读，LOG.md 仅追加本轮裁定与结果。

本轮所有新 worker 与交付归档均完整 OSS CLI 回读并逐成员验 SHA 后清理本机新日志、原始输出、账本和回读包副本。后续阶段预备入口只做过源码与 AST 检查，未执行部分不计远端验收通过。百炼密钥明文仅在进程内存中；临时加密交接对象领取后删除。最终 main 推送并核对远端 SHA 后立即停止，等待人工审阅。

详见 [验收](phase2b_acceptance.json)、[单测](unit_tests_2b.json)、[编码对称性](codec_contract_symmetry_audit.json)、[探针](provider_probes.json)、[失败诊断](failure_diagnostic.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[预算](token_summary.json)、[Phase2C推算](phase2c_budget_projection.json)、[历史](historical_integrity.json)、[归档](delivery_archive.json)、[清理](local_storage_cleanup.json) 与 [进程终态](final_process_shutdown.json)。
