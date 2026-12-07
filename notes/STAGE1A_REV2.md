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

连接调查：旧代理 urllib 未采用连接池，读超时已经是540秒；旧记录证明4次 RemoteDisconnected 和1次 TimeoutError。GLM IMO 的持久化派发/错误时间差为540.158秒，与读超时吻合；另4次缺少上游追踪与错误耗时，不能断言服务端根因。Rev2 将读超时设600秒，启用上游 SSE 和 include_usage，显式 Connection: close，并补充失败耗时、流式完成状态、思考设置和推理 Token。官方参考：https://www.alibabacloud.com/help/en/model-studio/stream 。流式只降低空闲断连风险，并不能在最终 usage 丢失时恢复精确用量。

契约技术修订v2：首个契约种子未在追加的格式说明中明确保留官方解析器需要的 `<json>` 包裹；Qwen首个50题条件有24份合法裸JSON被原解析器忽略，官方分17/50、合法标签26/50。该尝试已控制性停止新付费派发，108份完成输出完整归档，SHA b96100100e24e988bd92ce8188da9733a8c288ef5de20eeea8501aae15ad2e1b；无新增未知用量。其种子哈希、测试回执与诊断独立保留在 diagnostics/contract_v1，不替换官方0/50结果，不将未完成条件算错。v2仅在 task_agent.py 输出格式说明中明确包裹标签，解析器、评估器和样本不改，源码集合新哈希 b84b4ba639e468fa2b69a423f2849665ab190bb366699d4ebe6312cbfa749d73。

提速配置：用户指出原4CPU配置后，先在原作业将代理4并发无损切换8并发，所有在途请求结算后再恢复，没有重复派发。契约v2新作业申请12CPU/24GiB、6条件并行和代理最多12并发；代理根据已结算与未知预留动态收缩在途容量，保留49M硬上限，资源与算法/样本修订分开记录。

用户进一步确认已验证Qwen支持数十路并发：契约v2采用Qwen每条件16线程（两域共32路），其他家族每条件4线程，代理最多32路，按可用账本容量自动下调（提交前剩余约29.7M，起始可完整资助24路）。只对已核验的四个模型把新请求预留从2M收紧到1.2M：Qwen3.6最大输入991808+最大思维链81920+原有回答上限16384=1090112；Qwen4与DeepSeek的max_tokens已覆盖思考+回答，输入不超过1M；GLM-5为200K上下文且原生输出上限131072。1.2M保留余量。原五笔2M未知预留不改；没有改变原始TaskAgent发出的16384输出参数。若新演化代码省略输出长度，代理显式兑现其既有16384默认上限。

上界依据：https://help.aliyun.com/zh/model-studio/qwen3-6-plus 、https://help.aliyun.com/zh/model-studio/qwen4-max 、https://help.aliyun.com/zh/model-studio/deepseek-v4-pro 、https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions （max_tokens语义）及 https://docs.aws.amazon.com/en_en/bedrock/latest/userguide/model-card-zai-glm-5.html （GLM-5原生200K上下文）。完整请求按实际usage结算；单次若突破预留仍会强制失败并保留审计，不能释放未知预留来增加并发。

活跃流式总时限修正：v3的GLM IMO出现长推理，初始实现把600秒同时作为空闲读超时和SSE总墙钟时限。已平滑切换为读超时600秒、总墙钟1200秒（仍低于远端RPC1500秒/桥1530秒），输入、模型思考/输出参数及已完成答案不改。切换前已有3条GLM请求在约600秒截止，新增3×1.2M=3.6M未知预留，必须保留在同一总账本并计入完整Rev2汇总；不得称本轮零中断。独立记录修复后窗口的稳定性，同时完整展示修复前损失，不用窗口统计替换总账。
