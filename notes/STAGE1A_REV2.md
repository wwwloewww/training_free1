# Stage 1A-Rev2 冻结执行约定

2026-12-07 用户授权本修订，仍严禁 Stage 1B。原指导书的六条科学红线继续生效，用户本轮对契约种子、编辑范围及冒烟规模的明确修订优先。

- 官方 S0 的源码清单、四个 0/50 标定条件、标签契约 0/50 和原 1/2 微冒烟保留在 `results/round1/stage1a_smoke/`，不覆盖。Rev2 输出独立存于 `results/round1/stage1a_rev2/`。
- S0_contract 仅在 task_agent.py 增加 response 字段及领域合法字符串枚举；不增加标准、解题步骤、例子、清单或启发式。其余 15 个源文件逐字节保持官方版本，评估器与 domains/ 不改，固定新源码集合哈希。
- 候选解题模型：qwen3.6-plus-2026-04-02、glm-5、deepseek-v4-pro，共三个家族。教练 qwen4-max。三候选均对原冻结 paper_review source_val50、imo_grading val50 标定，固定启用思考。流式末包 usage 和 reasoning_tokens 独立记录，缺失 telemetry 为 unknown，不记为零。
- 准入要求是同一个主力 Qwen 解题器和至少一个跨家族解题器在两域均为 35%–70%、合法标签率至少 95%。不通过的候选如实保留；>75% 或 <30% 明确标记。不得修改提示或挑选样本凑分数。
- 共用原 work/probe/ledger.sqlite，49,000,000 Token 上限不变，历史 5 次未知请求的 10,000,000 预留不释放。Rev2 增量与历史累计分别汇报。代理只在收到精确 usage 后结算，断连保守预留，持久化请求身份与响应避免重复派发。
- actor 树内 task_agent.py、meta_agent.py、agent/、utils/ 和新建辅助模块可编辑；实际外层选择器、评估器、代理、账本、防火墙、调度器、数据及测试保险库位于独立可信挂载/宿主目录。它们不可由 actor 修改。utils/ 内的副本不承担可信外层职责。
- I_textbook 固定教练先跑 2 代，硬限制只改 task_agent.py；聚合历代训练/验证分数和谱系可见，失败输入及轨迹仅从当前父代训练集抽取至多 5 条。固定教练代码和模板不含领域词汇。其后 I_0 从同一 S0_contract 独立跑 5 代；每代最多 40 次工具调用，5 训练 + 5 验证样本，种子42。
- 外层选择继续使用未改的官方 score_child_prop、关闭 edit_select_parent，记录所有尝试。五代至少4代有非空、可应用且语法/导入通过的补丁，合法候选的训练/验证均须非零。不得重跑失败代来替换分母。
- 全部自动化与真实复验结束后核对账本、防火墙、硬熔断、I_textbook 约束与独立评分；提交轻量结果和 LOG.md，修复本仓库 GitHub 凭据并核验远端 SHA。Stage 1B 始终需要后续人工明确放行。

连接调查：旧代理 urllib 未采用连接池，读超时已经是540秒；旧记录证明4次 RemoteDisconnected 和1次 TimeoutError，但未记录失败耗时/上游请求追踪，不能据此断言每次的服务端根因。Rev2 将读超时设600秒，启用上游 SSE 和 include_usage，显式 Connection: close，并补充失败耗时、流式完成状态、思考设置和推理 Token。官方参考：https://www.alibabacloud.com/help/en/model-studio/stream 。流式只降低空闲断连风险，并不能在最终 usage 丢失时恢复精确用量。
