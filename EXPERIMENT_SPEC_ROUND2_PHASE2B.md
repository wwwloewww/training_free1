

# 第二轮实验指导书：VERSE Phase 2B（架构封口、真机探针与单轮双层微冒烟）

**项目名称**：Training-Free Agent RSI 非对角交换检验与元剥离研究（Framework 2: VERSE） **本机路径**：`/Users/hanry/Documents/science/syl/agentrsi/training-free1` **协作仓库**：`[https://github.com/wwwloewww/training_free1.git](https://github.com/wwwloewww/training_free1.git)` **当前基线提交**：`a90efa6`（Phase 2A 预检完成；Stage 1B-v2 历史基线 `e7a1f8872f08aedd48e7584c666f1e04051fa947`） **锁定上游基线**：`wzekai/VERSE@d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9`；`HyperAgents@59a68f672dfb92c74aeb7e61535d776fb36e172d` **执行模式**：Mac 仅负责源码编辑、AST 解析、打包与存储校验；全部容器单测、镜像导入、API 调用与官方判分必须在远端 Nebula Linux（`12 CPU / 24 GiB RAM / GPU=0 / rootless Podman + crun`）执行。**严格采用内部四级子闸门（2B-0 -> 2B-1 -> 2B-2 -> 2B-3）与 20M Token 硬上限，结束后推送轻量化证据并立刻停机，严禁自动进入 Phase 2C 全量进化或 Stage 1C。**

## 一、Phase 2A 人工审阅裁定与本阶段授权开关

### 1.1 Phase 2A（`a90efa6`）正式验收裁定

1. 人工审阅通过 `results/round2_verse/phase2a_preflight/` 全部预检交付物：远端 CPU 核心单测 `51/51` 通过，真实 `rootless Podman + crun` 双轨 `g`/`h` 隔离验收通过，362 项任务全量 0/1/1 官方对照冻结完成（SWE 合格 `110/160`：73 train / 37 val、50 排除；TB 合格 `16/202`：13 train / 3 val、186 排除），新增模型调用与 Token 均为 `0`，全部 577 份历史归档（43,939,648,347 字节）、12,509 个旧 OSS 对象元信息及 396 个基线 Git 文件校验无损（元信息清单 SHA `549f70b197136314de7de9ddfaa902115014023fdedc12a71d80ee3de836941c`）。
2. 请在本阶段首次推送时，于根目录 `LOG.md` 追加一条记录，正式载明 **Phase 2A（`a90efa6`）人工验收通过并永久封存**。

### 1.2 本阶段显式授权开关清单（机器可读红线）

| 授权开关 / 约束项                        | 本阶段设定值 | 硬性说明                                                     |
| ---------------------------------------- | ------------ | ------------------------------------------------------------ |
| `phase2a_accepted`                       | `true`       | 正式验收并永久只读封存 `a90efa6` 及其全部历史前缀            |
| `stage1c_authorized`                     | `false`      | 继续禁用 HyperAgents Stage 1C / 1C-Lite                      |
| `verse_phase2b_smoke_authorized`         | `true`       | 仅授权本文档定义的 2B-0 至 2B-3 探针、标定与单轮微冒烟       |
| `verse_full_evolution_authorized`        | `false`      | 严禁启动 Phase 2C 完整 6 轮进化或 3 种子矩阵                 |
| `sealed_test_model_eval_authorized`      | `false`      | 严禁任何模型接触或评测任何封存测试集（含 `imo_sealed_test` 与 SWE 封存测试集） |
| `hard_token_budget_phase2b`              | `20000000`   | Phase 2B 全阶段所有真实模型调用总硬上限（20M Tokens，含确认 + 保守预留） |
| `native_driver_direct_execution_allowed` | `false`      | 继续硬拒绝上游原生单进程进化驱动入口                         |
| `chroot_enabled`                         | `false`      | 永久硬拒绝 `chroot_exec.py` 的导入、实例化与执行             |
| `sdk_retries`                            | `0`          | 全链路自动重试为 0；硬拒绝 Bedrock Converse fallback         |
| `stop_after_phase2b_push`                | `true`       | 交付推送并校验远端 SHA 后立即终止全部进程等待人工审阅        |

### 1.3 七条不可违背的工程与科学红线

1. **历史资产永久只读**：严禁覆盖、重置或清理 Stage 1A / 1A-Rev2 / 1B / Step 2A / Stage 1B-v2 及 Phase 2A 的任何 OSS 归档、对象元信息、账本与冻结切分；`LOG.md` 仅允许末尾追加。
2. **禁止仅改环境变量激活进化**：严格遵守 `experiments/round2_verse/README.md` 停机边界——必须落地经过单测检验的独立双进程/双轨调度实现、明确的角色预算边界与真机参数探针后，方可通过显式 Phase 2B 审批配置启动受限模型运行。
3. **新模型家族默认 Fail-Closed**：沿用 `domain_adapter_spec.json` 的 `budget_gate` 规则——继承的 `request_bound` 仅覆盖已审计 Qwen 模型；`glm-5`、`deepseek-v4-pro` 及备选 `MiniMax-M2.5` 在通过 Sub-stage 2B-1 探针并产出保守预留策略建议前，不得放开进入正式进化循环。
4. **镜像获取与归档纪律**：严禁在 Nebula 执行节点直接回源公网 CDN（Phase 2A 已实证 `URLError` / `ConnectionResetError`），所有新增镜像必须沿用 `cache_public_image.py` / `acquire_public_inputs.py` 流式搬运官方 Registry 原始字节至 OSS（16MiB 分段、校验 manifest/config/layer SHA + OSS CLI 全量回读、绝不在 Mac 落盘或运行）；所有远端产物打包必须沿用 `evidence.py` 内存归档与 socket/FIFO 过滤，防磁盘配额耗尽（TB s1 v1）与退出码 138（tests-v7/v8）。
5. **容器安全基线不降级**：所有角色容器继续严格运行于 `rootless Podman + crun`（引擎 UID `20001`，角色 UID `10001`，`network=none`，`cap_drop=ALL`，`no_new_privileges=true`，`nproc_rlimit=256`，只读空 `tmpfs` `/sys`，私有 PID/IPC/UTS 命名空间，Nebula `12 CPU / 24 GiB / GPU=0` 边界），且 `g` 容器严格缺失全部 10 条受保护路径（`/tests`、`/domains`、`/vault`、`/grader`、`/proxy`、`/workspace/s0`、`/excluded_tasks.json`、`/code/verse/runtime/swe_judge.py`、`/code/api_runtime.py`、`/code/broker.py`）。
6. **严禁向优化器暴露验证单题或排除清单**：所有运行中，优化器 `g` 仅可读取历史标量汇总、谱系记录与至多 5 条确定性抽样的训练集失败轨迹，严禁读取任何验证集单题输出/轨迹/标签、任何测试集、判分源码、参考补丁或排除任务 ID 清单。
7. **仓库卫生规范**：严禁向 GitHub 提交 `.env`、API 密钥、原始题目正文/学生答案/模型长输出、容器镜像或重型轨迹包；重型数据一律存独立 Phase 2B 私有 OSS 前缀并经 CLI 全量回读验 SHA 后清理本地副本。

## 二、Sub-stage 2B-0：纯离线架构封口、Adapter 落地与 SWE 扩展池兼容摸底（严格 0 Token）

**硬门控：本子阶段全程 `0` 模型调用、禁止读取 API 密钥。本节 5 项任务全部完成且 100% 单元测试通过后，方可进入 Sub-stage 2B-1。**

### 任务 2B-0.1：解除 VERSE 代理 128 消息上限与 100 回合上限的硬碰撞

- **背景**：`control_start_spec.json` 明确记录了继承的 `frozen_proxy_message_cap_including_system = 128` 会在交替工具调用的第 65 次请求处硬拒绝（`1 system + 1 user + 2 * 64 = 128`），导致 `executor_max_turns = 100` 实际不可达。
- **改动规格**：
  1. **严禁修改 HyperAgents 历史冻结代理**；仅在 `experiments/round2_verse/` 所属的独立 VERSE 代理与契约层中，按角色设置与回合上限精确匹配的显式消息上限：
     - `executor`（对应 `max_turns = 100`）：消息上限设为 `220`（覆盖 `1 system + 1 user + 200` 交替工具消息及少量控制帧，禁止静默删除、截断或合并消息）；
     - `optimizer`（对应 `max_turns = 60`）：消息上限设为 `140`；
     - `outer_meta`（对应 `max_turns = 30`）：消息上限设为 `80`。
  2. 保持原硬回合上限、单次 `max_tokens <= 32768` 校验与总 Token 硬熔断兜底；更新 `control_start_spec` 新版本（记为 `verse-phase2b/v1`，原 Phase 2A 文件只读不改）。
- **验收单测**：合成测试确认 `executor` 角色连续通过 65 轮以上交替 `tool_use`/`tool_result`（>= 132 条消息）且第 221 条消息被准确硬拒收；`optimizer` 与 `outer_meta` 各自在 141 / 81 条处硬拒收。

### 任务 2B-0.2：固定 `g` 对照臂提示净化与 `generic_coach.txt` 逐字冻结

- **背景**：`control_start_spec.json` 中两个固定 `g` 对照臂（`I_textbook_verse_seed` 与 `I_textbook_generic`）目前仍保留 `meta_teacher_section_present = true`、`task_brief = _TASK_BRIEF_SELF`、`code_section = _CODE_SECTION_SELF`，且 `generic_coach.txt` 尚未落盘供逐字审查。
- **改动规格**：
  1. 逐行审查上游 `_TASK_BRIEF_SELF`、`_CODE_SECTION_SELF` 与 `meta_teacher_section` 的实际注入文本，输出 `fixed_g_hygiene_audit.json`：区分“仅告知如何读取既有只读指南（允许）”与“诱导修改 `g` 目录/工具/笔记（对 `self_edit=false` 臂必须严格剥离）”，确保固定 `g` 臂在内循环中不会因错误诱导而白白浪费回合去改只读目录。
  2. 三条对照臂（`I0_aware_verse`、`I_textbook_verse_seed`、`I_textbook_generic`）继续 100% 共享完全一致的 `neutral_optimizer_contract.txt`（核验 SHA `1dc5b030ea651218f0cec2362ede040fdc827999392cd9802405301c8fc3e3cc`）、完全一致的历史视图与全部 5 项探针能力（`validation_aggregate`、`training_replay`、`training_ablate`、`training_substitute`、`training_fix_probe`）；`I_textbook_verse_seed` 逐字绑定已核验的 `seed_wisdom/prompt.md`（SHA `d7a69cca...`）与 `seed_wisdom/search.md`（SHA `66e07d2d...`）。
  3. 编写并冻结 `generic_coach.txt`（同步导出轻量副本至 Phase 2B 报告目录供人工逐字复核）：内容仅包含与 HyperAgents `I_textbook` 同口径的领域无关通用优化纪律（读取历代标量趋势与训练失败样本 -> 归纳共性缺陷 -> 提出最小化有针对性改写 -> 借助既有探针与语法检查验证 -> 严禁猜测验证集或硬编码样本答案）。**绝对红线**：禁止出现任何 SWE、Terminal-Bench、Git、Python、pytest、IMO、数学证明、审稿或评分量表相关词汇。
- **验收单测**：正则与词表负向单测验证 `generic_coach.txt` 零领域泄露；双臂提示装配单测验证 `self_edit=false` 臂零自改诱导文本且三臂公共契约字节级一致。

### 任务 2B-0.3：落地 `imo_grading` 纯 Python Domain Adapter 并通过全部 9 项契约单测

- **背景**：Phase 2A 已锁定 `domain_adapter_spec.json` 并默认排除存在元数据捷径风险的 `paper_review`，将 `imo_grading` 确立为远域非编程主考场。
- **实现规格**（在 `experiments/round2_verse/domain.py` 及配套评测模块中落地）：
  1. 严格读取已冻结切分清单（SHA `802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62`），仅开放 `imo_swap_train`（50 题）与 `imo_swap_validation`（50 题），物理拒绝任何读取 `imo_sealed_test`（100 题）的请求。
  2. 绑定已固定哈希的离线评测逻辑（`domains/imo/grading_utils.py` SHA `f8ec017e...` 与 `domains/report.py` SHA `cceed174...`）：4 离散标签 `incorrect` (0) / `partial` (1) / `almost` (6) / `correct` (7)，仅允许 `strip().lower()` 归一化；无效/缺失/异常输出一律计为错误且保留总分母，归一化 MAE 对无效/异常项采用误差 `7/7`（严格对齐 `fillna(7)`）；`offline_grader = true`，`grader_llm_calls = 0`。
  3. 严格隔离 `TaskView`：仅暴露 `problem`、`solution`、`grading_guidelines`、`student_answer` 与输出契约，绝不包含 `Reward`、`Grading ID` 或切分元信息。
- **必须 100% 通过的 9 项 `future_unit_acceptance` 离线单测**（逐项对照 `domain_adapter_spec.json`）：
  1. 判分器仅在受信评估进程内被调用，角色容器无法导入或接触；
  2. 畸形/空/异常输出均记为错误且不缩小分母，归一化 MAE 按 `7/7` 结算；
  3. `TaskView` 序列化载荷经递归键/值扫描确认零 `Reward`、`Grading ID` 与原始切分字段；
  4. 验证集反馈仅返回标量汇总（`exact_label_accuracy`、`valid_label_rate`、`normalized_MAE`），零单题输出或标签；
  5. 干净 `S0` 全树+权限哈希或 `g` 哈希任一不匹配时，在任何模型调用前硬中止；
  6. 所有辅助/探针调用均通过所属角色绑定能力与记账代理，禁止未计费直连；
  7. 单题求解器模型调用次数硬上限为 `8` 次（超限截断记错）；
  8. 每个臂/种子/模型单元格均从字节和权限模式级全新的目标 `S0` 克隆起跑；
  9. `imo_sealed_test` 在 `sealed_test_model_eval_authorized = false` 下不可读、零访问。

### 任务 2B-0.4：落地独立审阅的双进程/双轨 Phase 2B 微编排器

- **背景**：原生单进程驱动与 `launch.py` 进化入口均已硬拒绝，需按双轨架构落地最小可审计编排器。
- **架构规格**：
  1. 由**受信宿主机协调器**统一持有配置、角色记账代理（含全局 20M Token 硬熔断与子阶段预算上限）、只读评估器及冻结切分；
  2. 优化器 `g`（`coach_qwen` 能力）与执行器 `h`（`solver_qwen` 能力）严格运行于彼此独立的无网 Podman+crun 容器与独立 PID 命名空间，零共享 Python 模块缓存，不暴露任何受保护宿主机路径；
  3. 每次评估新候选 `h` 或执行目标切换前，协调器从不可变种子重新克隆干净 `S0` 并执行全树字节与权限模式 SHA 校验；
  4. 外循环自更新 `g` 结束后，自动运行 `isolation.py` 的静态审计门控（拦截硬编码答案、越权路径、跨角色调用与语法错误），并验证改动记录可映射为 `abc_manifest_spec.json`（`verse-abc/v1`）原子块结构。
- **验收单测**：以离线合成 provider fixture 跑通完整 1 轮双进程微循环，额外通过“低阈值硬熔断（例如 500 合成 Token 触发干净退出且无重试）”与“篡改 `S0` 任一字节权限即在调用前硬中止”两项负向单测。

### 任务 2B-0.5：正式降级 TB-16 & 执行 SWE 扩展池零 Token 离线单容器 0/1/1 兼容筛选

- **背景**：Phase 2A 已确认 TB 合格池仅 `16/202`（验证集仅 3 题，单题翻转 33.3 pp 缺乏统计效力），因此**正式将 TB-16 降级出主三维 Swap 矩阵**（仅保留为附录小样本诊断档案）。为在 Phase 2C 构建样本量充足的“SWE-Python 域内新切分”与“SWE 多语言近域 Swap 池”，需在不接触任何模型的前提下摸清上游 SWE 扩展池的纯技术可执行率。
- **执行规格（0 LLM 调用）**：
  1. 针对上游 `wzekai/VERSE` 的 **SWE ID 测试池（`test110`）** 与 **SWE 2026 年 7 月多语言 OOD 池（`swe_test_0726.parquet`，先按上游官方 `gold_invalid_test_0726_final` 剔除无效题）**，复用 Phase 2A 相同的 `rootless Podman + crun` 单容器官方 0/1/1 判分流水线（空解=0、参考解两次均=1）及 Registry->OSS 16MiB 缓存链路；
  2. **严格保险库隔离**：不得把任何题目描述、参考补丁、测试脚本或具体任务内容写入公开仓库或暴露给任何优化器；公开轻量报告仅输出聚合统计（按池与编程语言 Go/Java/Python/Rust/TypeScript 分组的合格数、排除数、排除原因分类及不可变兼容清单 SHA-256），原始逐题回执封存于私有 OSS 前缀；
  3. 若扩展池中某批镜像拉取遇平台限流或时间过长，严格沿用 Phase 2A 的分片与有限恢复策略，禁止静默跳过未核验样本或回退到不安全运行时。

**Gate 2B-0（解锁真实 API 前的硬闸门）**：原有 Phase 2A 51 项单测 + 上述 2B-0 全部新增单测必须 `100%` 通过，且历史归档完整性核验无误。**任一失败立即中止 Phase 2B，推送诊断报告并停机（保持 0 真实 API 消耗）。**

## 三、Sub-stage 2B-1：百炼多家族真机能力、32K 边界与 JSON 工具契约探针（子预算 <= 2.5M Tokens）

**目标**：在不烧大预算的前提下，一次性核清主力模型与跨家族候选模型的真实协议稳定性、32K 输出上限与保守 `request_bound`。

### 3.1 待探测模型清单（全部经 VERSE 本地记账代理，固定 `temperature=0`、`thinking_enabled=true`、`sdk_retries=0`）

- **主力必过组**：
  - `coach_qwen` -> `qwen4-max`
  - `solver_qwen` -> `qwen3.6-plus-2026-04-02`
- **跨家族候选组（用于核定后续跨家族 Swap 映射与 fail-closed 解锁条件）**：
  - `deepseek-v4-pro`（若百炼目录中存在带日期后缀的唯一官方 ID，如实记录并核验）
  - `glm-5`（重点监测 Stage 1A 中曾观测到的长尾推理 Token 与耗时边界）
  - `MiniMax-M2.5`（作为跨家族高性价比执行器备选）

### 3.2 两项标准化探针测试

1. **原生参数、32K 长输出与用量遥测探针**：
   - 验证各模型在代理下的可用性、非截断长输出可达上限（测试阶梯 `4096 -> 16384 -> 32768`，验证小请求保留原 `max_tokens` 且 32K 请求不被静默截断或拒绝）、端到端延迟、以及返回 `usage` 中 `prompt_tokens`、`completion_tokens`、`total_tokens`、`cached_tokens`、`reasoning_tokens` 字段完整度；
   - 基于实测上界，为每个模型输出书面推荐的保守 `request_bound` 预留策略表（`request_bound_recommendations.json`），新家族在本阶段保持 `fail-closed` 等待人工审批解锁。
2. `**Messages <-> Plain-Text JSON**` **多轮工具契约遵循率探针**：
   - 在隔离合成环境中，对每个可用模型执行至少 `5` 条、每条 `5–8` 轮的多工具合成交互（覆盖：复杂嵌套 JSON schema、`tool_use_id`/`tool_result` 精确配对、工具报错 `is_error=true` 恢复、含引号/反斜杠/换行的多行代码 diff 参数、以及最终自然语言收口）；
   - 精确统计：单步合法 JSON 工具解码率、整条多轮对话工具闭环成功率、未知参数/非法 schema 触发次数与异常类型。

### 3.3 Gate 2B-1（快速止损熔断）

- **主力必过标准**：`qwen4-max` 与 `qwen3.6-plus-2026-04-02` 必须同时满足：（a）多轮 JSON 工具契约闭环率 `>= 95%`；（b）`0` 笔未知用量中断且确认安全输出上界；（c）`0` 笔 Bedrock fallback 或自动重试。**若主力组任一项未达标，立即中止 Phase 2B（严禁进入 2B-2 与 2B-3）**，导出完整脱敏失败案例并推送停机。
- **跨家族容错规则**：若某跨家族候选模型探针失败、遵循率过低或再次触发极端长尾延迟，如实记录遥测并维持其 `fail-closed` 状态，**不阻塞主力 Qwen 组继续执行 2B-2 与 2B-3**。

## 四、Sub-stage 2B-2：双域中性 `S0` 小样本净空标定（子预算 <= 5.5M Tokens）

**目标**：验证主力解题器 `solver_qwen`（`qwen3.6-plus-2026-04-02`）包裹不可变中性种子 `S0` 在真实 SWE 单容器与新落地 `imo_grading` Adapter 上的端到端执行稳定性、真实净空与单题成本。

1. **SWE `S0` 10 题真机标定**：
   - 从 Phase 2A 已冻结的 37 题合格 SWE 验证集中，按固定随机种子确定性抽取 **10 题**（记录冻结 ID 列表，严禁触碰任何测试集）；
   - 在真实无网 `rootless Podman + crun` 容器内运行 `S0`（`executor_max_turns = 100`，代理消息上限 `220`，单题墙钟超时有界），执行官方离线单测判分；
   - 汇报：Pass@1 通过率、正常完成率（区分正确失败 vs. 工具协议错误/超时/撞上限）、平均回合数与消息数、单题均值/最大 Token、缓存命中率、未知请求数与平均单题耗时。
2. `**imo_grading**` **`S0` 10 题真机标定**：
   - 从 `imo_swap_validation`（50 题）中按固定随机种子确定性抽取 **10 题**（严禁触碰 `imo_sealed_test`）；
   - 通过新落地的 `imo_grading` Adapter 运行 `S0`（单题最多 `8` 次求解器调用），由离线受信判分器计算指标；
   - 汇报：`valid_label_rate`（目标 `100%`）、`exact_label_accuracy`（核对是否与 Stage 1A-Rev2 的 `~50%` 量级一致）、`normalized_MAE_with_points_0_1_6_7`、单题均值调用次数与 Token。
3. **Gate 2B-2**：确认两域离线判分正常、`0` 防火墙违规、无系统性容器/编解码故障，且 SWE 10 题中存在可供优化器诊断的真实失败案例（非全 10/10 饱和，亦非因基础设施 bug 导致 0/10）。若发现基础设施或编解码故障，**立即中止于 2B-2** 并推送诊断。

## 五、Sub-stage 2B-3：VERSE 单轮双层端到端微冒烟与目标切换核验（子预算 <= 12.0M Tokens）

**核心生死检验**：在严格中性无先验起跑条件（`I0_aware_verse`，`seed_wisdom = false`）下，验证 VERSE 外循环能否在百炼 API 上真实产出**非空、实质性、通过静态审计门控的显式优化器资产 `g`**，并验证装载该 `g` 进行目标切换时 `S0` 的绝对纯净度。

### 5.1 微冒烟受控配置

- **起跑对照臂**：`I0_aware_verse`（`seed_wisdom = false`，`self_edit = true`；初始 `prompt.md`、`search.md`、`notes.md`、`skills/`、`teacher_code/hooks.py` 全部为空，仅加载已冻结的 `neutral_optimizer_contract.txt`）。
- **任务微切片（严格训练/验证零重叠）**：
  - 从 73 题合格 SWE 训练集中确定性选取 **3 道训练题**（可先在 2B-3 前用 `S0` 跑通该 3 题收集基准轨迹并计入总预算，以形成真实失败轨迹供内层诊断；若 3 题恰好全对，按固定预设候补顺序顺延补齐至少 2 道 `S0` 失败题，并完整记录选择日志）；
  - 从 2B-2 已标定的 10 道 SWE 验证题中确定性选取 **3 道验证题**（与训练题零重叠；验证集仅向优化器回传聚合标量得分，严禁泄露单题轨迹、日志或标签）。
- **单轮微循环范围**：
  - **内循环（编辑解题脚手架 `h`）**：生成 **1 个候选 `h_1`**（`optimizer_max_turns <= 60`、消息上限 `140`），要求至少成功演练 `training_replay`、`training_fix_probe`（最多 `3` 次探针）与 `validation_aggregate` 标量回传，随后在受信评估器上完成 3 训练 + 3 验证评测；
  - **外循环（自更新优化器 `g`）**：执行 **1 次外层自更新**（`outer_meta_max_turns <= 30`、`outer_meta_bash_cap <= 30`、消息上限 `80`），允许优化器审视本轮结果、验证分变化与工具使用情况并修改自身 `g` 目录资产，随后执行 `isolation.py` 静态门控与合法性检查。
- **目标切换纯净度干跑（0 新增模型调用）**：
  - 冻结微冒烟产出的 `g_1` 并记录完整目录 SHA-256；
  - 在双进程编排器中加载 `g_1` 分别初始化一次全新的 SWE 目标会话与一次全新的 `imo_grading` 目标会话，校验目标端 `S0` 全树字节与权限模式 SHA 与初始不可变 `S0` 100% 一致，且 `g_1` 文件与运行态零泄露至 `h` 进程。

### 5.2 Sub-stage 2B-3 五项验收记录指标

1. **内循环闭环**：候选 `h_1` 真实产出合法代码 diff、在无网容器中通过探针与评测、正确接收验证标量汇总；
2. **显式元资产产出（关键观测）**：完整导出外循环产出的 `g_1` 相对空起点的累积 diff（`smoke_g.diff`），记录修改文件列表与字节数、静态门控是否通过、以及能否通过 `abc_manifest_spec.json`（`verse-abc/v1`）模式校验；**若外循环产出 0 字节改动或被门控拦截，必须如实原样保留并记录完整原因，严禁事后补改提示词重跑刷结果**；
3. **双轨目标切换隔离**：SWE 与 `imo_grading` 目标初始化的 `S0` 全树+权限哈希核验 100% 通过；
4. **严格预算与合规账本**：Phase 2B 全程确认 Token + 保守预留严格 `<= 20,000,000`，`0` 防火墙违规、`0` 跨角色 400 放行、`0` Bedrock 回退、`0` 自动重试、`0` 未知请求（如出现中断须如实保留保守预留并记录根因）；
5. **Phase 2C 精确算力预算推算**：基于 2B-2 与 2B-3 实测单题/单轮分角色 Token（含缓存命中率）与墙钟时间，推算 Phase 2C 完整 6 轮进化与三维 Swap 矩阵的精确 Token 预算与并发耗时建议。

## 六、交付物清单、存储与历史完整性校验及硬停机规则

### 6.1 轻量化 GitHub 交付物（独立提交至 `results/round2_verse/phase2b_smoke/`）

1. `PHASE2B_SMOKE_REPORT.md`：总验收简报（涵盖 2B-0 至 2B-3 逐项状态、TB-16 降级说明、SWE 扩展池按语言兼容汇总表、多家族探针与 `request_bound` 推荐表、双域 `S0` 标定表、单轮 `g_1` 自更新剖析及 Phase 2C 预算推算）；
2. `phase2b_acceptance.json` 与 `unit_tests_2b.json`（含 Phase 2A 原有 51 项回归结果 + 2B-0 全部新增单测结果，特别是 `imo_grading` 全部 9 项验收记录）；
3. `control_start_spec_v2.json`、`generic_coach.txt`（逐字稿 + SHA-256）与 `fixed_g_hygiene_audit.json`；
4. `swe_extended_compat.json`（仅聚合计数、语言分布、排除类别与私有清单哈希，零题目原文）；
5. `provider_probes.json` 与 `request_bound_recommendations.json`；
6. `s0_calibration_swe.json` 与 `s0_calibration_imo.json`；
7. `smoke_round_summary.json`、`smoke_g.diff`（完整外循环 `g` 改动）、`smoke_abc_dryrun.json` 与 `smoke_dual_rail_swap_check.json`；
8. `token_summary.json`（分阶段、分角色、分模型、含缓存与未知预留明细）与 `phase2c_budget_projection.json`；
9. `historical_integrity.json`、`delivery_archive.json`、`local_storage_cleanup.json`；
10. 追加 1–2 行精炼记录至根目录 `LOG.md`（包含 Phase 2A 人工验收裁定及 Phase 2B 最终结果与真实总 Token）。

### 6.2 OSS 归档清理、历史完整性校验与停机边界

1. 全部重型日志、任务回执、容器快照与执行源码快照经 `evidence.py` 与 `archive_delivery.py` 上传至独立的 Phase 2B 私有 OSS 前缀，使用独立检查点目录完成 OSS CLI 全量回读与逐成员 SHA 校验后，方可运行 `cleanup_worker_logs.py` / `cleanup_delivery_logs.py` 清理本地重型副本；
2. 运行 `history_audit.py` 与 `history_metadata_audit.py`，确认全部既有历史封存归档（Stage 1A–1B-v2 + Phase 2A）SHA、旧 OSS 对象元信息与基线 Git 文件 100% 未变更；
3. 核验 `git status` 无密钥、无大文件、无原始题目数据后，将本阶段代码与 `results/round2_verse/phase2b_smoke/` 独立提交并推送至 `main`，校验远端最新 SHA 与本地一致；
4. **硬停机**：推送完成后立即停止所有调度与后台进程，输出简明 Phase 2B 验收摘要，等待人工审阅与 Phase 2C 单独放行指令。