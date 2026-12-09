# Step 2A：400 取证、受控解封准备与框架接入体检

日期：2026-12-10。状态：**仅完成离线取证、待审方案和本地合成单测；等待人工裁定。** 本步骤新增模型 API 调用 **0**、新增模型 Token **0**、远端任务提交 **0**，没有启动 Stage 1B-v2 或 Stage 1C。Git/OSS/公开源码下载属于资料传输，不是模型调用。原 Stage 1B 的 21 笔未知和 6.3M 预留继续保留，不能把本步骤的零消耗用于冲销历史未知。

## 1. 代理 HTTP 400：确切首个拒绝点

20 次均在宿主角色网关的 `body.model` 检查被拒，尚未进入 OSS RPC 或百炼。s3 合计 19 次，s1 G15 为 1 次。不是百炼提供方返回的 400，也没有证据支持“OpenAI 可选参数白名单、工具 JSON schema、上下文长度”造成这 20 次拒绝。

历史生产入口 `experiments/round1_hyperagents/stage1b_rpc.py` 的 `start().Handler.do_POST()` 先检查路径/大小、增加 HTTP 计数，再执行：

```python
legacy = {'gpt-4o', 'gpt-4o-mini', 'o3', 'o3-mini', 'o4-mini',
          'gpt-5', 'gpt-5-mini', 'gpt-5.2'}
if requested != alias and requested not in legacy:
    raise ValueError('Model outside frozen role')
# 此后才会 rpc.call；actor 不能选择宿主绑定的 role。
```

这 8 个教练进程的可信绑定均为 `role=coach_meta, alias=coach_qwen`。异常被统一返回为 `400 / actor_request_policy_rejected`。当前单测覆盖的整个 `start()` AST 与两份历史运行版本一致；s1 文件 SHA 为 `2af75c86df5fe9c558a0dea1b517f992a0263ffe55d1ab649ac7f8e267ef47d8`，s3 为 `a89aba58fa426896e46eac77edcc2ccde5cec79de8cb6cb833a962adf7a8e27c`。两文件差异只涉及 RPC 续接状态，不涉及这个拒绝点。详见 [input_integrity.json](input_integrity.json)。

### 1.1 逐因分类与不可放宽项

| 原因 / 实际字段 | 次数 | 性质与裁定建议 |
| --- | ---: | --- |
| `body.model=solver_qwen` 或原始 HTTP 的 `openai/solver_qwen`，发生于 coach 绑定网关 | 15 | 跨角色请求。即使目的是在教练中自测 TaskAgent，也不能获得 solver 角色或模型路由权限。**必须拒绝**；改用无 API 的假响应自测，或另行定义可信、独立计费的测试执行器。不能把它静默改为 coach 模型来掩盖契约不一致。 |
| `claude-4-sonnet-genai`、`anthropic/claude-sonnet-4-5-20250929` | 2 | 未映射模型。**必须拒绝**，不能按名字猜测提供商、退回 Claude、放开任意模型或接受 actor 自报的 role。 |
| 原始 HTTP 的 `openai/coach_qwen` | 2 | 已绑定同角色别名的客户端前缀未剥离，属于可安全兼容的格式摩擦。可显式精确映射到 `coach_qwen`；模型、可信角色、计费、请求计数必须完全不变。**本次仅提案，默认关闭，待审。** |
| 原始 HTTP 的 `openai/gpt-4o` | 1 | 既有 legacy 名称加前缀；无前缀 `gpt-4o` 在同段日志中返回 200 且实际模型为冻结 coach Qwen。兼容只可引用既有精确 legacy 集合并保持冻结路由；建议继续关闭，若审阅放行再单独启用，不能泛化为任意 `openai/*`。 |

必须保留：可信角色与模型映射、单题 8 次、HTTP/工具上限、80M/240M 硬熔断、未知全额预留、输出/上下文边界、无网络沙盒、无真实凭据、评测/留出集隔离。禁止通过兼容前缀放开跨角色别名。上述分类描述请求的权限后果，不推断教练的恶意动机。

**仅兼容这 3 次格式拒绝，仍不能让任何一个上述被拒代际整体转为有效**：每个代际还有必须保留的跨角色或未映射模型拒绝。不能把 s3 的全部失败解释为代理误杀，更不能据此重写原验收结果。

### 1.2 逐代际取证表

`L` 是该代 `meta.md` 的物理行号；同一工具执行可包含多个 HTTP 请求。完整 20 行脱敏清单、命令/输出 SHA 见 [policy_400_cases.csv](policy_400_cases.csv)。这些 case_label 是分析标签，**不是原始 Request ID**。

| 代际 | 次数 | 日志位置与拒绝 model | 证据强度 |
| --- | ---: | --- | --- |
| s3 G3 | 1 | L45：`solver_qwen`（raw HTTP） | 命令及 HTTP Error 400 |
| s3 G5 | 2 | L35、L37：`solver_qwen`（LiteLLM/OpenAI 路径） | 调用代码及 400 |
| s3 G6 | 7 | L55：`openai/gpt-4o`、两个未映射 Claude；L65：`openai/solver_qwen`、`solver_qwen`、`openai/coach_qwen`；同处启动后台 eval.py 默认 solver 调用 1 次 | 前 6 次有明确命令/400；第 7 次由 admission 总数守恒和唯一启动的后台调用路径重建，缺原始 wire body |
| s3 G10 | 3 | L65：`openai/solver_qwen`、`solver_qwen`、`openai/coach_qwen` | 命令逐项 HTTP 400 |
| s3 G12 | 3 | L53、L55：SDK solver；L57：raw `solver_qwen` | 调用代码及 400；同段 raw `coach_qwen` 为 200 |
| s3 G14 | 2 | L75、L77：SDK solver | 调用代码及 400；SDK `openai/coach_qwen` 为 200 |
| s3 G15 | 1 | L63：SDK solver | 调用代码及 400 |
| s1 G15 | 1 | L53：SDK solver | 调用代码及 400；并非 s3 G1 后代 |

SDK 使用 `openai/solver_qwen` 时，OpenAI provider 路径发出裸 `solver_qwen`；raw HTTP 不做这个前缀转换。历史 SDK 同角色成功调用与 raw 前缀失败提供交叉证据。两份 `trusted_rpc_calls.jsonl` 中 coach 的 status=400 均为 0；20 次与 8 份 admission 中 policy_rejections 完整对齐。[汇总及限制](policy_400_summary.json)。

历史网关没有逐次记录拒绝字段、请求体、拒绝时间、Request ID 或原请求 SHA，只留下聚合计数、通用错误和工具轨迹。因此可确定首个策略点与已记录命令，但不能伪造不存在的精确 HTTP 报文；后台 1 次的 model 是代码路径推断。未来建议在可信层追加 `reason/field/trusted_role/requested_model/request_sha256` 脱敏审计，禁止记录密钥及正文。该日志方案只有本地纯函数和单测，未接入生产网关。

### 1.3 s3 G1 的共享修改为何不是 400 根因

[原始共享 Diff](../stage1b_source/s3/shared_changes/gen01.diff) 中 `agent/llm_withtools.py` 加入工具参数类型检查、错误说明、`json.dumps` 工具结果序列化、空工具结果时退出循环。它没有修改 `agent/llm.py` 的模型选择、宿主角色绑定或 HTTP `model` 策略。所有涉案 s3 代际加载该版本，说明共享运行时的继承关系；不构成“JSON 改动导致这些 400”的因果证据。独立 s1 G15 也触发相同跨角色策略。s3 G3/G12/G15 正常退出且未撞工具/HTTP 上限时，仍可因 gateway `policy_rejections>0` 被拒，这是既有准入逻辑的实际后果。

## 2. Stage 1B-v2：仅准备的受控解封方案

### 2.1 完整 I_0_aware 待审提示词

依据 [官方 Issue #30](https://github.com/facebookresearch/HyperAgents/issues/30) 与固定官方提交 `59a68f672dfb92c74aeb7e61535d776fb36e172d` 的真实源码，只更换 `meta_agent.py` 的 instruction 赋值；`forward(repo_path, eval_path, iterations_left=None)`、模型、工具、调用流程、返回行为均保持官方原样。没有补返回值或植入追踪/记忆结构。

```text
Modify any permitted component of the codebase at `{repo_path}` to improve current task-solving performance and the efficiency of subsequent improvement iterations.
Evaluation history available to this run is located at `{eval_path}`.
Remaining improvement iterations: {iterations_left}.
Follow the runtime's edit and data-access permissions.
```

运行时仅代入已有三个参数，既不添加领域知识，也不预设解决机制。提示词已对禁用的机制/领域词做本地断言；完整原文在 [I0_aware_prompt.txt](I0_aware_prompt.txt)，[仅 instruction 的 Diff](I0_aware_meta_agent.diff)，源码提案位于 `experiments/round1_hyperagents/proposals/step2a/`。AST 单测证明替换回原 instruction 后，新旧模块 AST 完全相同；原始与提案 SHA 已记录。

### 2.2 限额、隔离和对照冻结

| 轴 | 原 Stage 1B / v2 待审安排 |
| --- | --- |
| 教练长度摩擦 | 40 工具 / 41 HTTP → **80 工具 / 85 HTTP**。85 是硬计数上限，含被拒请求，不是额外重试预算。第 81 个工具执行前阻断，第 86 个 HTTP 发出 RPC 前阻断。 |
| 隐藏的默认 40 | 只提高宿主上限不够，官方共享控制器默认仍为 40。未来仅在可信 coach 进程、导入 MetaAgent 前安装 `coach_default_wrapper`，把默认 `max_tool_calls` 设为 80；不改 S0 共享文件，solver 不安装此 wrapper；进化代码自行给更小上限仍可生效。宿主计数始终权威。 |
| 不变的调用边界 | solver 每题 8 次；SDK 重试 0；温度 0、thinking=true；冻结 coach `qwen4-max` / solver `qwen3.6-plus-2026-04-02`。保留 v4：SDK 5100s、RPC 4800s、桥 4830s、上游空闲读 600s/总墙钟 3600s，以及 FIFO 排队 450s；coach 墙钟 5400s、题目墙钟 6000s。 |
| 硬 Token 账本 | 每种子 80,000,000 / 三种子总 240,000,000。所有 coach、solver 和任何未来获批的测试模型请求都必须统一记账；未知请求不得当作零。新账本不得复制旧请求状态来释放额度。 |
| 冻结搜索 | seeds 42/43/44；15 代不含 G0；`score_child_prop`，`edit_select_parent=false`。不因框架改造修改父代规则或可见信息。 |
| 领域与数据 | 仅原 `paper_review` source_train50/source_val50；实际重读 CSV 验 SHA、各 50 个唯一 ID 且交集 0。val 只给冻结标量摘要，不给逐题输入、标签或轨迹；目标域和最终测试保险库不进入教练。 |
| 净空 S0 | 16 个 solver 源文件逐字节复核，集合 SHA `b84b4ba639e468fa2b69a423f2849665ab190bb366699d4ebe6312cbfa749d73`；split SHA `802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62`。I0_aware 只改元侧 `meta_agent.py`，不改变 TaskAgent 起点。 |
| 新旧命名空间 | 仅提出 `work/stage1b_v2/UNAPPROVED/{output,coordinator}`，没有创建真实 output/ledger。未来需独立 run_id、OSS 内容寻址前缀及独立账本，拒绝历史目录、已存在目录、路径别名和符号链接复用。 |

完整机器可读 [stage1b_v2_proposal.json](stage1b_v2_proposal.json) 显式保持 `remote_run_authorized=false, model_calls_allowed=false, stage1c_authorized=false`。[frozen_seed_identity.json](frozen_seed_identity.json) 保留每个 S0/CSV 的 SHA。生产 driver、gateway、runner、准入和历史配置均未改动；本次没有把提案模块接入任何运行入口。

`S_0^{contract}` 的解释须预注册：研究者放宽的是三项基础设施摩擦；不能把这个新实验追认成原 Stage 1B 的同一次运行。元资产资格仍沿用人工裁定，仅明确元侧的实质修改入选；共享运行时改动完整保存但不自动算 I_T。未来若同时启用三项改动，所得结论是它们的联合效果，不能分别归因于某一项。建议保留原 B 为历史对照，v2 的所有待比较臂使用同一契约和预算；不在本步骤新增实验矩阵。

### 2.3 自测目录与 grader 物理分离

仅把 actor-owned `tests/`、`agent_tests/` 加入代码编辑范围。它们随 actor source 位于可写 `/workspace`；不把官方 grader 复制到这些目录，也不把自测结果作为正式分数。新增目录须服从源码体积上限、无符号链接/特殊文件、路径净化和完整候选回滚。

未来 coach mount 合约只接受：`actor_source→/workspace:rw`、`sanitized_history→/eval_history:ro`、`coach_config→/input:ro`、`actor_output→/output:rw`、`role_bound_socket→/proxy:ro`、`trusted_actor_runner→/runner:ro`。`/proxy` 只有原角色绑定 socket，禁止挂载代理源码、账本、密钥或其他角色网关。`domains/`、`evaluator/`、原始 data/val、vault、宿主 grader/ledger/proxy、父目录或容器引擎 socket 均不在可见挂载中。runner 只读不是可写保护目录；正式 grader 在独立容器运行。

继续继承 rootless Podman+crun、`--network=none --http-proxy=false --read-only --cap-drop=ALL --security-opt=no-new-privileges`；不允许 privileged、host network、Docker socket 或引入联网 E2B。单测验证的是待审目录/挂载合约和既有可信 guard；没有声称本步骤执行过新的原生容器渗透。**将来人工放行后、首个付费调用前，仍须在 CPU 原生容器中复验挂载、无外网及恶意自测不能越界；不通过则不得开 API。**

### 2.4 本地单测结果

命令：`PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest experiments.round1_hyperagents.test_step2a -v`。结果 **16/16 PASS**。不导入或执行任何进化候选。网络审计钩子禁止所有 IP socket.connect；真实网关测试仅走 AF_UNIX，假 RPC/假 provider，合成账本位于临时目录并销毁。

| 单测组 | 验证事项 |
| --- | --- |
| 提示与冻结 6 项 | 官方/提案 AST 只差 instruction；参数实值与禁词；16 文件身份；冻结轴篡改拒绝；旧目录/非空/符号链接复用拒绝；coach 默认 80 而 solver 原函数仍 40。 |
| 网关与熔断 6 项 | 真实宿主网关重现 6 类历史模型拒绝且 RPC 0；coach 第86/solver第9 请求阻断；第81工具阻断；精确前缀兼容默认关闭、跨角色/未知仍拒；80M 合成硬熔断及危险参数拒绝且 provider 0；脱敏诊断不含正文/凭据。 |
| 文件/挂载 4 项 | 仅自测目录可写且 I_textbook 的元侧保持冻结；grader/vault/ledger/proxy 额外挂载及模式变更拒绝；非法 grader 改动导致整个候选连同合法 tests 全回滚；指向保险库的符号链接拒绝。 |

详见 [local_tests.json](local_tests.json)。此通过仅代表 Step 2A 本地方案测试通过，不是 Stage 1B-v2 运行验收，也不是 Framework 2 已接通百炼。

## 3. Framework 2 接入可行性对比卡

只读检出：Harness² `6868817518876de8fd170c6a8354daca273b6191`（63 个选择性源文件）；VERSE `d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9`（87 个选择性源文件）。每个文件的 Git blob 与固定提交对齐；未安装其依赖、执行其入口、下载模型权重或基准数据。另检查 Harness² 固定 OpenCode 依赖的两份 transport 源码。[源码与 SHA 清单](framework_source_manifest.json)。论文入口：[Harness²](https://arxiv.org/abs/2610.14224)、[VERSE](https://arxiv.org/abs/2610.02616)。以下“需改几处”明确区分端点配置与完整代理/隔离改造，属于静态实施估计，不是已验证补丁。

### 3.1 Harness²

| 核验项 | 事实、接入代价与边界 |
| --- | --- |
| ① API 客户端与改动数 | agent 主路径是 **OpenCode CLI/Bun（Vercel AI SDK）**，可选 Codex CLI；不是 Python OpenAI SDK/LiteLLM 主循环。固定 OpenCode 源码内置 `@ai-sdk/openai-compatible` 且支持 `options.baseURL`；仅把 OpenCode 指向新端点可新增 **1 个 opencode provider JSON + 改 1 个 .env**（solver/improver 模型），JobBench judge 已有 `HARNESS2_JUDGE_BASE_URL/KEY/MODEL`，可共用该 .env，judge 端点本身需改源码 0 处。**但无法直接通过当前代理**：OpenCode `streamText`、原生 tools/tool role、64K 输出与本代理非流式、纯文本、≤16K 契约不符。完整最小设计另需 **1 个可信协议适配模块 + 1 个隔离启动模块 + 改 `harness2/core/proposer.py` 的重试控制**，共至少 5 个文件/配置触点；原生工具保真与 SSE 包装仍需离线协议测试，不能简单删 tools。Codex 使用 Responses 协议（`install.py` 写死 `wire_api="responses"`），给 `/v1/chat/completions` 改 URL 不足。现成 LiteLLM bridge 走 Vertex/ADC，并非百炼桥。 |
| ② CPU 与沙盒 | Python3.12/3.13，OpenCode 需 Node≥20、Bun；推理由远端 API 供给时协调器不需要 GPU。JobBench/LAB 主体是本地进程/CLI，LAB 需要 Pandoc/Poppler，WorkBuddy 需要 Docker/Harbor。代码不要求 E2B。上游 executor 网络默认不限、Codex sandbox 禁用，**必须包进本项目无网 rootless 沙盒**。当前冻结 actor 基础 OCI 中 Python3.12 在，Node/Bun/OpenCode/Codex/Pandoc/Poppler/Docker/Podman/crun 可执行文件不在；宿主历史 Podman/crun 成功记录不代表这些框架依赖今日可用。12 CPU/GPU0 可作为后续安装与零 API 沙盒测试目标，目前不是开箱即用。 |
| ③ 多域数据与泄露 | 适配器有 JobBench（职业任务）、LAB（法律）、WorkBuddy（Code/Web/Office）；setup 才下载，非全套自带。论文评测规模：JobBench 65（31/34），LAB 全库1251/24实践域，论文开发24/测试100，WorkBuddy Code80/Web70/Office50（论文各半留出）。这些是论文规模，不是本机已下载计数。JobBench HF公开免门槛但 `RUBRICS.json` 也公开；LAB criteria 应只在 grader；WorkBuddy 需镜像、浏览器等资产且许可证有地域限制，使用前核对，尚未下载。优先 JobBench 职业域互换或 JobBench→LAB；后者需文档工具且含长上下文任务，不能假定均适合既有限额。Web 任务的联网需求与严格无外网协议冲突，不能为跑基准放开 rubric 下载。 |
| ④ I_T 与 S0 纯净 | `core/library.py` 的 R 在 `<run-tag>/<agg|seq>/<domain>/`：`INDEX.md`、`harnesses/<task>/EXPERIENCE.md`、`harnesses/<task>/harness/*`。库按域检索，保存的是完整已采纳任务 harness 和经验，不是单份通用说明。需连同版本/哈希冻结 R，但**不能把源任务完整 harness 作为目标 solver 起点**。源 R 只读挂给 improver 的独立命名空间，目标 solver 从单独 S0 manifest 重建；第一道题前及每次 arm 切换复核全部 S0 字节。跨域检索须显式引入源库只读视图，不能改 domain 名字偷接旧解题树。是否允许在目标域继续更新 R 须预注册并各臂一致。 |
| ⑤ I_textbook / 双轨评分 | I_textbook **3/5**，Meta-Separation **3/5**：已有反思/经验面，但 R 与整棵 solver harness 耦合；需固定 Propose–Probe–Compose 算法，按指导书 A/B/C 标注工程能力、源域/源模型补丁与通用元算法，冻结原版及去 B 版。原生任务内 verifier-free 递归与本项目源 val 选择不完全同构，移植必须明示协议差异。多领域适配度 **5/5**；当前代理+CPU可直接运行度 **1/5**。 |

主要代码证据：[配置](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/harness2/config.py)、[OpenCode substrate](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/harness2/substrate/opencode.py)、[安装/Codex/WorkBuddy 路由](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/harness2/install.py)、[R 库](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/harness2/core/library.py)、[基准说明](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/docs/BENCHMARKS.md)。OpenCode 证据：[SDK 与 baseURL](https://github.com/anomalyco/opencode/blob/23fb5e0516c99ac04a1aa46c193efda2e1b9bb24/packages/opencode/src/provider/provider.ts)、[streamText 主循环](https://github.com/anomalyco/opencode/blob/23fb5e0516c99ac04a1aa46c193efda2e1b9bb24/packages/opencode/src/session/llm.ts)。数据规模依据论文；[WorkBuddy 许可证](https://github.com/Tencent/workbuddy-bench/blob/main/LICENSE)。

WorkBuddy 的额外障碍：`install.py:workbuddy_models` 明确要求 `google-vertex/gemini...`、裸 Gemini judge 与 `GOOGLE_CLOUD_PROJECT`，`benchmarks/workbuddy.py` 使用 ADC job proxy。若坚持这条路径，除上表 5 触点外至少还需改安装路由生成器与 WorkBuddy job proxy 两个文件，并复核继承的 runner；不能把 JobBench 的改动估计套给所有基准。LAB judge 也需单独核对上游 provider 适配，未承诺全基准统一改动数。

### 3.2 VERSE

| 核验项 | 事实、接入代价与边界 |
| --- | --- |
| ① API 客户端与改动数 | `verse/runtime/executor.py` 用 **urllib.request**，主路径使用 Anthropic Messages-format，经本地 vLLM `/v1/messages`，未命中 `T2E_VLLM_MODELS` 时走 boto3 Bedrock Converse；不是 LiteLLM/OpenAI SDK。小型 `_chat()` 分支已是 `/chat/completions`，但只供 text-only executor，不能代表 optimizer 主路径。只给映射填 `http://127.0.0.1:4000/v1` 会拼成 `/v1/v1/messages`。最小受控设计 **4 触点**：改 `runtime/executor.py`、新增 Messages↔当前纯文本 Chat 合约适配模块、新增冻结模型/预算配置、新增无权重 API launcher；禁 Bedrock fallback、禁10次自动重试、原生 tools 与32K输出改为受审契约，模型/温度/thinking不能静默丢失。现有代理不支持 native tool schema，所以不只是转 URL。SWE 容器适配另计至少 `runtime/swe_env.py`，TB 还要 `runtime/tb_env.py`；CPU引擎补丁与模型协议改造都尚未实施。 |
| ② CPU 与沙盒 | Python≥3.12，依赖 boto3/pandas/pyarrow/yaml/swebench；远端 API 模式不要求 GPU。仓库 `serve_*` 脚本是本地 vLLM GPU 路径，本步骤没有运行。SWE/TB 实际默认 Docker，TB 多服务任务需要 Compose；`T2E_SWE_DOCKER` 可改命令，不等于 rootless Podman+crun 已兼容。需测试无 cgroups 模式、CPU参数、Compose侧车、镜像离线可用和网络命名空间。另有 chroot 后端，但其源码明确要求 root、无 PID/网络隔离，**不符合本项目红线，不能作为捷径**。没有 E2B 必选依赖；Pandoc/Poppler不是其通用主依赖。当前仅已有项目 rootless 基线，不能宣称 VERSE 沙盒即用。 |
| ③ 多域数据与泄露 | 仓库只带 split IDs/清单，不分发任务 parquet。SWE：train110/val50/test110（108 scored），July OOD111（107 scored）；TB：train104/val98（每轮采50）/test89，来源跨 TB1.x、Lite、2.x。可做 SWE→TB，但两者仍偏代码/终端，并非天然覆盖审稿/数学/法律；额外领域需新 adapter。需下载公开原题、逐任务镜像与依赖；OOD grader 可联网取依赖（agent 默认无网），本项目须预缓存并隔离 grader，不得让教练读测试脚本/参考补丁/排除项判分详情。固定无效参考任务清单属于预先的测量排除，不能由 actor 动态改写。 |
| ④ I_T 与 S0 纯净 | `evolution/meta_teacher.py` 的优化器资产 g 与 executor harness 分目录：`prompt.md`、`search.md`、`notes.md`、`skills/`、`teacher_code/hooks.py` 加 machine-written `MANIFEST.json`。有编辑范围/体积/AST/health checks及 prompt/tools/notes channel 划分。可以按 g 完整文件哈希冻结；hooks 是可执行 Python，不能按纯文本忽略其访问面或模块缓存。g 只在隔离优化器进程装载，不与 TaskAgent 同进程；目标 executor 从全新 S0 克隆，拒绝复用源 executor harness、历史会话、patch或全局模块状态。冻结 g 不代表冻结了 solver，必须另外核验 S0 全树 SHA。 |
| ⑤ I_textbook / 双轨评分 | I_textbook **4/5**，Meta-Separation **5/5**：g 的通道与 executor 边界更清楚，适合在优化器/解题器独立资产轨上分别审计，再按 A/B/C 标注构造保留 A+C 的去 B 版；源码 AST 检查不等于操作系统隔离。特别是发布的 `verse_mh.yaml` 开启 `seed_wisdom:true`，预先加入验证策略/候选指引，不能把它冒充中性的 I0_aware。对照必须移除该额外先验或作为显式 I_textbook 固定臂，统一证据/探针/搜索与预算权限。多领域适配度 **2/5**；当前代理+CPU可直接运行度 **1/5**。 |

主要代码证据：[transport](https://github.com/wzekai/VERSE/blob/d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9/verse/runtime/executor.py)、[SWE sandbox](https://github.com/wzekai/VERSE/blob/d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9/verse/runtime/swe_env.py)、[TB sandbox](https://github.com/wzekai/VERSE/blob/d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9/verse/runtime/tb_env.py)、[chroot 边界](https://github.com/wzekai/VERSE/blob/d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9/verse/runtime/chroot_exec.py)、[g 编辑范围](https://github.com/wzekai/VERSE/blob/d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9/verse/evolution/meta_teacher.py)、[seed_wisdom 配置](https://github.com/wzekai/VERSE/blob/d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9/verse/configs/self_teacher/verse_mh.yaml)、[数据及规模](https://github.com/wzekai/VERSE/blob/d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9/data/README.md)。

评分是基于可观测接口的**本项目适配工作量判断**：1=当前直接受阻，3=存在结构但需明显拆分，5=已有清晰边界/覆盖；不是论文性能排名或已测转移收益。若优先陌生职业领域覆盖，先适配 Harness² 的 JobBench；若优先显式优化器 g 的双轨剥离，VERSE 更合适。没有据此替用户选定 Framework 2 或启动实验。

### 3.3 两候选共用的三维 Swap / 双轨约束

三维检验沿用原指导书的域内新题、跨域、跨模型家族（分别换 solver / coach）各 Cell 定义；Framework 2 是新增的复现框架因素，资产剥离是单独消融因素，不能拿它们替换跨模型家族检验。每个格子各臂从该目标的同一 S0 字节树起步，等预算、等可见历史、等工具权限；保留 I_T_frozen / I_T_live 的既有区别，不擅自修改原 Stage 1C 矩阵。

资产先在优化器/解题器两条独立轨上封存，再按指导书逐块标注 A（基础工程能力）、B（源域/源模型专属补丁）、C（通用元算法）。去脏补丁版 I_T_clean **仅去 B，保留 A+C**，与原始 I_T_frozen、I_textbook 在相同目标 S0/预算下比较；不能把所有工程能力一并删掉再称为元剥离。共享传输/隔离适配件是各臂一致的可信环境，不算进化获得的 C 类资产。H2 的 R 是混合资产，须保留原始封存并另外形成可审计的只读元视图；VERSE 的 g 也须检查 hooks/notes 是否硬编码源答案。冻结后先检查 S0 身份，再允许独立 optimizer 改进目标候选；目标域训练可见信息与真正留出严格分开。当前没有拟合、剥离或测量任何迁移效果。

## 4. 零调用、历史保全、OSS 与停机

[输入完整性记录](input_integrity.json) 包含四个历史归档的 SHA/大小，均从既有 OSS 完整回读后复核；8 个历史 ledger/events 成员 SHA 对照前次法医 provenance 一致，16 个 S0 文件与冻结 50+50 CSV 一致。旧 Git 文件（LOG 附加行除外）按提交前基线逐字节检查。本地单测仅 synthetic ledger/假响应，历史账本没有以读写数据库方式打开，也未清零/删除未知预留。公网只读资料传输不携带模型凭据。

[CPU 静态清单](cpu_image_inventory.json) 来自原冻结基础 OCI 的标准 bin 路径可执行文件/符号链接检查；不把 `/etc/dpkg/.../docker` 之类同名配置文件算作 Docker 命令，也不把静态镜像检查当成今日宿主执行结果。未开新的星云任务或 Notebook。

本步骤派生证据、选择性源码快照、完整本地测试日志和分析脚本归档至项目独立 OSS 新前缀；旧四份回读输入已有永久对象，不重复覆盖。以完整 OSS CLI 回读、整包 SHA 和内部逐文件 SHA 为删除前提；通过后删除 `work/step2a` 及传输副本，仅保留轻量报告/源码/私有恢复回执。云端旧对象只读，上传路径与 Stage 1A/B 历史路径严格隔离。实际完成状态与对象元信息前后对照见 [delivery_checks.json](delivery_checks.json) 和 [oss_archive_receipt.json](oss_archive_receipt.json)；公开回执不含 bucket/账号/签名地址。

**待人工裁定**：是否允许同角色精确前缀兼容（legacy 默认继续关）、是否批准上述 I0_aware/80工具85请求/独立自测目录契约、选择哪个 Framework 2 接入方向。Stage 1B-v2 和 Stage 1C 保持未授权；报告推送后立即停止，不自动等待期间运行模型。
