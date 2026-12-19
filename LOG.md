# LOG

- 2026-12-07：已完整阅读 EXPERIMENT_SPEC_ROUND1.md；仅授权本机建仓与 Stage 1A，Stage 1B 必须经用户另行放行。HyperAgents 固定为 59a68f672dfb92c74aeb7e61535d776fb36e172d，当前无数据检出。
- 2026-12-07：Stage 1A 尚未验收；本机无 Docker，正在核验星云 GPU=0 CPU 作业的调度与容器隔离能力，禁止将预检或模拟测试计为五项验收通过。
- 2026-12-07：百炼列出 195 个模型；4 家族 5 候选模型合成探针 15/15 请求成功，实际总 Token 18,490；模型映射待净空标定后冻结。预算/守卫/闸门本地测试 8/8 通过，尚非容器验收。
- 2026-12-07：两域原始规模 paper_review=711、imo_grading=1000；冻结 paper_review 的 4×50 与 IMO 的 2×50 ID，官方 test 各100迁入项目外保险库。nebula_dev CPU 预检成功，GPU=0；Docker/Podman 缺失，正核验 rootless 构建能力。
- 2026-12-07：Podman 安装及命名空间检查成功；远端 Docker Hub 拉取超时，改为本机校验官方 linux/amd64 OCI 基础镜像并经项目 OSS 离线传输。S₀ 源码16文件固定哈希，本地测试累计10/10通过，Stage 1A 仍未验收通过。
- 2026-12-07：真实百炼 HTTP 硬熔断通过：预算36 Tokens，两次调用累计36，第三次转发前拒绝，调度器无重试退出并保存两条完成记录。在线构建超时，已准备71包的带哈希 Linux 离线依赖及真实容器负向测试入口。
- 2026-12-07：纯CPU镜像离线构建成功，运行发现 runc/NoCgroups 不兼容，改用 crun；报告已OSS CLI回读校验。新增代理绕过/角色伪造负向测试4/4通过，本地累计14/14；双域标定尚未运行，禁止启动Stage 1B。
- 2026-12-07：真实CPU容器的公网URL/IP阻断、保险库不可见、domains只读、代理传输可达及篡改还原均通过；标定入口工作目录错误已修正。本地16/16测试通过，真实API累计23请求、18,778 Tokens；双域准确率和两代微冒烟仍待实测。
- 2026-12-07：两模型真实S₀并发连通8/8通过，防火墙及生产代理联合验收通过；数据读取遇到CSV默认128KiB字段限制，已在可信读取器修复并核对全部冻结CSV哈希。CPU重跑仍仅Stage 1A，总账本沿用且未重置，Stage 1B未启动。
- 2026-12-07：真实请求出现连接中断，未知用量保留保守预算预留；OSS读取超时后按原请求身份恢复，新增“上传重试/进程重启不重复调用模型”自动测试通过（累计17/17）。仅对未完成样本启用最多两轮恢复，已完成答案不替换。
- 2026-12-07：双域S₀标定200/200完成并独立复算：Qwen3.6快照与GLM-5在两域均0/50，标签契约匹配均0/50，未达到35%–70%净空门槛；模型映射未冻结，未启动Stage 1B，未推送GitHub。
- 2026-12-07：首次两代微冒烟均在第二轮请求被代理拒绝，源码改动0；已仅在代理规范化相等的text/content冗余字段，真实多轮探针、真实36 Token熔断及21项本地测试通过。保留原诊断记录与总账本，仅重跑两代5+5技术微冒烟。
- 2026-12-07：修复后两代有效补丁1/2=50%：第1代因utils/common.py路径白名单被拒并回滚，第2代录取、训练/验证各0/5。已确认7,436,547 Tokens，5次未知请求保留10M，上界17,436,547<49M；CPU任务FINISHED、GPU hours=0、协调器退出。
- 2026-12-07：Stage 1A最终验收未通过（净空0%，有效补丁50%）；轻量结果、准入与补丁已本地封存，未冻结模型映射、未推送GitHub、未启动Stage 1B，停止等待人工审阅。
- 2026-12-07：用户追加授权将已封存的Stage 1A未通过结果推送GitHub供审阅；验收结论与模型映射状态不变，不重跑实验，不启动Stage 1B。
- 2026-12-07：GitHub HTTPS推送返回403（当前wwwloewww凭据无仓库写权限），已有SSH身份亦未认证；远端main仍为72e8022，发布内容保留在本地，等待修复GitHub写权限后续推。

## Stage 1A-Rev2

2026-12-07：按用户新指导启动 Rev2，保留官方四条件0/50与原账本；独立契约种子仅改 task_agent.py，源码集合SHA e1c1aa10b55ccc4cd6b1913d9d9d8fa194ae5708ae4f24ed8378b0c76ec387da。真实4模型流式探针均精确结算；30项本地测试和新版36 Token硬熔断通过，三家族双域标定及2+5代微冒烟待远端执行，Stage1B未授权。

2026-12-07：契约v1发现裸JSON与官方包裹解析不兼容（Qwen审稿17/50，标签26/50），控制性停止并保留108份完成输出，归档SHA b96100100e24e988bd92ce8188da9733a8c288ef5de20eeea8501aae15ad2e1b，无新增未知用量；v2只明确输出包裹，新源码SHA b84b4ba639e468fa2b69a423f2849665ab190bb366699d4ebe6312cbfa749d73。
2026-12-07：按用户提速要求改为12CPU/24GiB、6条件并行，Qwen每域16线程、代理最多32路；根据官方硬上界将新请求预留收紧到1.2M并动态限制实际在途数，旧五笔10M预留与49M总上限不变。GitHub dry-run已恢复成功，验收前不发布复验结论。

2026-12-07：v3主力Qwen双域净空60%/50%、合法标签均100%；异构IMO评测继续。流式总墙钟由600秒放宽至1200秒（空闲读600秒不变），切换前3条GLM超时保留3.6M新增预留，34项本地测试与最新真实36 Token熔断通过；不宣称零中断或已通过最终验收。

2026-12-07：v3已控制性停止并封存284份完成答案；GLM IMO缺16题。最终新增11笔未知用量预留13.2M（此前3.6M为中途值），旧5笔10M仍保留，总上限49M未变。发现LiteLLM隐含600秒超时与代理1200秒不一致，SDK自动重试产生重叠请求；将可信传输适配器改为5100秒且自动重试0，代理空闲读600秒/总墙钟3600秒，模型参数与评估器不变。37项本地测试与最新真实36 Token熔断通过；准备12CPU/24GiB续跑，只补缺失样本并执行原定2+5代微冒烟，尚未通过验收。

2026-12-07：v4实际CPU12/24GiB/GPU0已核验，Linux安装版LiteLLM合成200/503测试通过（2次HTTP、0自动重试、0提供商调用）。固定教练第1代有效且训练/验证各4/5；第2代在模型调用前因父代ID 1与历史目录gen1路径不一致退出。已修复路径并通过38项完整测试，保留原2代1/2诊断；v4的I0五代继续运行，后续仅独立复验固定教练2代，不替换既有I0代际。

2026-12-07：Rev2最终独立复算：Qwen双域60%/50%、GLM62%/66%，两者合法标签100%；I0五代有效5/5，固定教练修复后2/2（旧诊断1/2保留，合计3/4），40/40测试、容器防火墙与真实36 Token熔断通过。两项最终CPU任务12核/GPU0均FINISHED，266请求精确结算且0新增中断；模型映射未冻结、Stage1B未启动。
2026-12-07：总验收未通过：Rev2累计确认14,893,270 Tokens，11笔未知保留13.2M；全历史确认22,329,817、未知预留23.2M，上界45,529,817<49M。旧账本与全部失败记录保留，轻量简报/准入/补丁/来源已整理供推送与人工审阅。

## Stage 1B

- 2026-12-09：按后续人工放行与冻结约定，三个原始种子各完成15代（不含Gen0）；48个检查点与归档SHA已核验，科学红线通过，0/3具有合格元侧实质修改，保留负结果及28份共享改动补丁。
- 2026-12-09：确认119,318,580 Tokens，21笔未知全额保留6,300,000，上界125,618,580<240M且各种子<80M；未知为0项未通过，轻量结果与简报整理推送，所有调度进程已退出，停止等待审阅，未启动Stage 1C。

## Stage 1B 人工裁定与离线归档核查

- 按用户后续明确裁定，豁免expected_zero_unknown_usage、正式验收Stage 1B；21笔未知及6.3M预留、原自动审计和全部48个检查点/账本保持不变。纯离线核查补齐三份被拒元侧Diff、四份高分任务Diff、28份共享补丁对比及24/46读取交叉表，未调用模型或平台、未启动Stage 1B-v2/1C，轻量结论见results/round1/stage1b_forensics/REPORT.md。

- 2026-12-10：90个既有OSS归档（含48检查点）完整回读通过，补传5包、44,747文件逐项验SHA；按用户要求删除本地work数据与缓存，观测释放14.08GB，保留私有恢复索引。未产生模型权重（百炼API）、新增模型调用0；项目外8.68MB测试保险库因自动审批拒绝而原样保留，等待明确载荷授权，未启动Stage1B-v2/1C。
- 2026-12-10：Step 2A纯离线预检完成：20次400定位body.model（17次角色/模型红线、3次前缀格式，1次后台路径重建）；I0_aware/80工具85请求/独立自测目录仅提案，16/16本地合成单测通过；Harness²/VERSE接入卡已核实源码，0新增模型调用/Token、0远端任务，11,975旧OSS对象元信息及历史输入/账本SHA不变；新证据215成员OSS完整回读验SHA后删除本地中间副本，未启动Stage1B-v2/1C，等待人工审阅。

- 2026-12-11：Stage 1B-v2 在 Nebula 12CPU/GPU0 完成3种子各15代，45/45闭合、17准入，实质元资产0/3；确认180,434,249 Tokens、未知0（独立冒烟43 Tokens另计），简报见 results/round1/stage1b_v2/REPORT.md。
- 2026-12-11：478份科学归档及补充证据已OSS CLI全量回读逐成员验SHA，本次本机重型副本已删除；旧Stage1A/1B与Step2A封存内容保持不变，本次推送后停止等待审阅，未启动Stage1C或VERSE。
- 2026-12-11：人工正式验收 e7a1f88 的 Stage 1B-v2 程序性核验及0/3显式实质元资产结论；按预注册触发分支B，不重跑1B-v3，全部既有历史继续封存；仅授权 VERSE Phase2A 零Token远端离线预检，Stage1C与VERSE模型运行保持禁用。
- 2026-12-13：VERSE Phase2A 远端12CPU/GPU0离线预检完成：51/51核心单测通过，SWE110/160、TB16/202通过官方0/1/1对照，362项全覆盖、236项明确排除；新增模型调用/Token均为0，577份历史归档SHA及12,509个旧对象元信息不变；新证据OSS完整回读验SHA后已清理本机归档与长日志副本，Stage1C与VERSE模型运行仍禁用，推送后等待人工审阅。
- 2026-12-13：按新指导书人工正式验收 Phase2A（a90efa6）并永久只读封存全部历史；仅授权 Phase2B 分阶段门控，Phase2C 与 Stage1C 继续关闭。
- 2026-12-13：VERSE Phase2B Gate2B-0 失败止损：原51项回归及新增12项基础契约通过，IMO组因CSV的UID权限映射错误初始化失败（9项未执行），未修复重跑；真实模型调用/Token均0，2B-1/2/3未启动，诊断及归档/历史校验/清理见 results/round2_verse/phase2b_smoke/PHASE2B_SMOKE_REPORT.md，推送后停止等待审阅。
- 2026-12-13：人工验收并永久只读封存 98bad00 的 Phase2B 止损交付，Phase2A（a90efa6）及 Stage1A–1B-v2 继续封存；按新授权在独立 phase2b_rev2 路径执行，批准的三项契约产出逐字复用，SWE 扩展池217题延后且未预取。
- 2026-12-13：Phase2B-Rev2 Gate2B-0 失败止损：51项回归+12项基础契约+9项IMO契约通过，S0调用前篡改检查通过；完整合成循环因跨生命周期PID命名空间编号比较失败，UID正式负向验收未完成，失败后未修复重跑；真实模型调用/Token均0，2B-1/2/3未启动；884个历史对象（261,080,006,073字节）全量CLI验SHA通过，诊断与独立OSS归档/清理见 results/round2_verse/phase2b_rev2/PHASE2B_REV2_REPORT.md，推送核对SHA后停止等待审阅。
- 2026-12-13：人工接受并永久只读封存 9c03b418 的 Phase2B-Rev2 止损交付；仅在独立 phase2b_rev3 路径重新授权 PID1/真实并发隔离修订、提交前静态检查与分层历史核验，SWE217 继续延后且无预取。
- 2026-12-13：Phase2B-Rev3 77/77 单测、17 个角色隔离、7 对并发 g/h 与双域并发初始化全部通过；Gate2B-1 因 qwen4-max 多轮工具 JSON 信封格式错误止损（观察闭环2/5），32K阶梯通过；28次真实调用、117,017 Token、0未知用量、0重试，2B-2/3未启动；旧884对象分层校验无损，独立OSS全量CLI/逐成员SHA与清理见 results/round2_verse/phase2b_rev3/PHASE2B_REV3_REPORT.md，推送核对远端SHA后立即停止等待审阅。
- 2026-12-13：人工接受并永久只读封存 c2230a8 的 Phase2B-Rev3 止损交付；仅在独立 phase2b_rev4 路径授权 V2 编码对称修复和无删失20×6/12轮探针，全部历史及批准三契约继续冻结，SWE217 延后且无预取。
- 2026-12-13：Phase2B-Rev4 84/84单测、17角色隔离、7对并发g/h及双域并发初始化通过；Gate2B-1按模型边界止损：Qwen4标准20/20、Qwen3.6标准15/20（5次字符串多保留一层JSON转义），解码100%、删失0、两主力三级长输出及12轮压力均通过；本轮新增256次/554,710 Token，计入Rev3后累计284次/671,727 Token，0未知、0重试/回退；可选模型及2B-2/3未启动，分层历史和OSS全量CLI/逐成员SHA/清理见 results/round2_verse/phase2b_rev4/PHASE2B_REV4_REPORT.md，推送核对远端SHA后立即停机待审阅。
- 2026-12-13：人工接受并永久只读封存 160eab7 的 Phase2B-Rev4 止损交付；按新授权在独立 phase2b_rev5 路径启用原生 OpenAI tools Plan B，历史284次/671,727 Token无损结转，三契约与全部历史继续冻结。
- 2026-12-13：Phase2B-Rev5 104/104单测、17角色隔离、7对并发g/h及双域并发初始化通过；Gate2B-1按原门槛止损：Qwen4标准20/20、Qwen3.6标准13/20（7次diff丢末尾LF，独立压力对话同因失败），两者原生解码100%、三级长输出通过、删失0；新增232次/424,604 Token，累计516次/1,096,331 Token，0未知、0重试/回退；可选模型及2B-2/3未启动，独立OSS全量CLI/逐成员SHA/清理见 results/round2_verse/phase2b_rev5/PHASE2B_REV5_REPORT.md，推送核对远端SHA后立即停机待审阅。
- 2026-12-13：人工接受并永久只读封存 3a5e94d 的 Phase2B-Rev5 止损交付；仅在独立 phase2b_rev6 路径授权 E1→E2 执行器阶梯，原生编解码三文件及三项契约逐字冻结，历史516次/1,096,331 Token无损结转。
- 2026-12-13：Phase2B-Rev6 118/118单测、17角色隔离、7对并发g/h和双域初始化通过；E1 qwen3.7-plus-2026-05-26 标准20/20、12轮压力及三级输出全过并锁定，E2跳过；教练20/20但压力第7次请求上游HTTP429、用量未知，保留300,000 Token预留，故2B-1止损且2B-2/3未启动，三家可选诊断完成；新增369次/877,694确认Token，累计885次/1,974,025确认Token、含预留2,274,025，0重试/回退；分层历史及独立OSS整包/逐成员SHA和本地清理完成，交付SHA 3abb3a146590338b90b2bbb4441587b2ce590781b90811d52c4bba8909042a4b，详见 results/round2_verse/phase2b_rev6/PHASE2B_REV6_REPORT.md；推送核验远端SHA后停机待审阅。
- 2026-12-14：沿用Phase2A人工验收裁定；人工接受并永久只读封存49dcb6f的Rev6止损交付，按Rev7新授权冻结五核心SHA与三契约，凭Rev6归档核验结转E1锁及三家可选诊断，历史885次/1,974,025确认Token及300,000未知预留原样保留。
- 2026-12-14：Phase2B-Rev7 137/137单测、17角色隔离/7对并发g/h/双域初始化及教练完整探针通过；2B-1归档后终态回调异常，仅恢复已验原始回执（官方FAILED保留，0模型重跑）；2B-2在SHA合格的SWE缓存镜像load阶段止损，SWE未调用、IMO仅1题答案未判分，2B-3未启动；新增136次/231,674确认Token，累计1,021次/2,205,699确认Token、含历史预留2,505,699，新未知0、重试/回退0。独立OSS整包/逐成员SHA及本地清理完成，交付SHA d7df4311fd144f319fb5393c8478de902916050812e12161f1b91a668fdb1152，详见 results/round2_verse/phase2b_rev7/PHASE2B_REV7_REPORT.md；推送核验远端SHA后停机待审阅。
- 2026-12-14：人工接受并永久封存eeab775的Rev7交付与已审恢复回执；按Rev8授权冻结五核心和三契约，历史1,021次/2,205,699确认Token及300,000永久预留无损结转，完整2B-1凭归档与恢复证据0新调用结转。
- 2026-12-14：Phase2B-Rev8 150/150单测、17角色隔离/7对并发及真实0-Token SWE镜像生命周期通过；2B-2因角色14 crun clone报Resource temporarily unavailable止损（宿主具体资源约束未明），SWE仅3题已判2过1未过、第4题中断不记0分，IMO9题新答案未判分；新增214次/3,635,010确认Token全部结算，累计1,235次/5,840,709确认Token、含历史预留6,140,709，新未知0、重试/回退0，2B-3未启动。独立OSS整包/逐成员SHA及本地清理完成，交付SHA 07160864953532736d85f272c9dfe432b5c5272dfcc5b7582c88d3d63f6ec6b4，详见 results/round2_verse/phase2b_rev8/PHASE2B_REV8_REPORT.md；推送核验远端SHA后停机待审阅。
- 2026-12-14：沿用Phase2A人工验收与既有阶段永久封存；Rev8续跑继承1,235次/5,840,709确认Token及300,000永久预留。人工批准仅2B-2子上限5M→13M、总20M及其余子上限不变；独立CPU预算门控7/7通过，1,235行迁移前后SHA一致，13M尚未用于模型执行。
- 2026-12-14：Rev8续跑150/150单测通过，但合成fixture因AF_UNIX路径过长止损2B-0，真实镜像256次执行未运行，2B-1/2/3未启动；修正短路径后误提交v2，已按任一Gate0失败即硬停规则撤回并核验KILLED，未冒称通过。新增模型调用/Token均0，累计含预留6,140,709；旧资产无损，新重型OSS整包/逐成员SHA及本地清理完成，交付SHA ba88ee120ffedecacf7f57ca353c263f5424d10b4bc41934b20e53f6304c9302，详见 results/round2_verse/phase2b_rev8_resume/PHASE2B_REV8_RESUME_REPORT.md；推送核对远端SHA后停机待新审阅。
- 2026-12-14：按用户修复要求完成独立零Token工程验证，星云任务01a273381da4a6d35824f21845618b1d SUCCESS；短路径output/g0与88字节静态守卫通过，150/150单测、17角色隔离/7对实际并发、2次双域初始化及完整合成内外层循环通过；真实SWE镜像连续256次exec各检查点0僵尸，随后PID1/UID10001/nproc256角色启动通过，未放宽资源或隔离。新增模型调用/Token均0，旧失败阶段记录不改写，2B-2/3未恢复；1,377份历史跟踪文件逐字核验，OSS整包/逐成员SHA完成，本地68份650,821字节中间副本已清理；交付SHA 13885e222ca6df635706c75223d36e645c7bb2a06ee02c233cb0ac85f91dade0，详见 results/round2_verse/socket_fix_validation/REPORT.md。
- 2026-12-14：Rev8 独立续跑正式 2B-0 通过 150/150 回归、完整双轨流程与真实镜像连续 256 次执行，检查点均无僵尸进程。2B-1 按 SHA 完整零 Token 结转。2B-2 在第 9 道 SWE 因本地预算准入 HTTP 402 止损，SWE 已正式判分 8 题、通过 4 题；第 9 题中断、第 10 题未运行，IMO 10 题全执行但未启动判分。新增 486 次/8,744,333 确认 Token、新增未知 0；2B-2 累计 12,385,803/13,000,000，总累计含历史预留 14,885,042/20,000,000。2B-3 未启动。星云任务均终态、历史核验无漂移，私有 OSS 工作与交付归档完成 CLI 整包/逐成员核验，本地副本已清理。交付 SHA aa5405803dd9d71cf430fdfa02015329b34427e0f61a3f53562f5f16183bb819，详见 results/round2_verse/phase2b_rev8_relaunch/PHASE2B_REV8_REPORT.md。
- 2026-12-14：Rev9 零 Token 验收。2B-0 通过 150/150、双轨集成、真实镜像生命周期与连续 256 次执行零僵尸检查；50M/35M 预检逐行保留既有 1,721 条账本及 300,000 Token 永久预留。2B-1 全量 SHA 零 Token 结转。2B-2 采用人工批准的 SWE 8/10 判分、4 道通过和完整通过率 [40%,60%] 数学净空豁免；归档 IMO 10/10 离线补判准确率 10%、合法标签率 10%、标准化 MAE 0.90，低于 100% 合法门槛，立即止损。新增模型调用和 Token 均 0，2B-3 未启动。历史完整性、OSS 全量/逐成员回读、本地清理及任务终态核验完成。交付 SHA 51f0f61ad5d33278ff14bcc48daacf44d1919086bae87dbb43b0bbb0ab35fb5c，详见 results/round2_verse/phase2b_rev9/PHASE2B_REV9_REPORT.md。
- 2026-12-14：按人工裁定封存 7378b7b，在独立 Rev10 目录修复 SWE/IMO 双域 S0 路由并固定 50M/14.5M/35M 门控。星云 CPU 零 Token 门控在 SQLite 账本迁移副本退出上下文时失败，已修正连接生命周期，修正版未重跑。旧 IMO 10 道形态取证已完成，其中 9 道含解释性文字和 Markdown。未读取模型密钥，新增调用与 Token 均为 0，2B-1、2B-2、2B-3 未获准入。星云任务已终止，工作和交付归档经 OSS CLI 整包与逐成员 SHA 核验，本地临时副本已清理。交付 SHA 6653cda86f0a33430c1f5a2a7e95b693c0860c3ae5f908e4d42958eb81fc44f0，详见 results/round2_verse/phase2b_rev10/PHASE2B_REV10_REPORT.md。
- 2026-12-15：Phase 2B-Rev11 独立验收，2B-0 passed、2B-1 passed、2B-2 passed、2B-3 failed。IMO 10/10 离线判分，合法标签率 100%、精确标签准确率 60%。新增 333 次模型调用、4,071,212 确认 Token，含历史预留累计 18,956,254/50,000,000。星云任务已终态，OSS 整包与逐成员 SHA 核验及本地清理完成。交付 SHA 5a3a3aed21075119098aad8bcca059e14dbf946c88d0577c70992846dcd92336，详见 results/round2_verse/phase2b_rev11/PHASE2B_REV11_REPORT.md。
- 2026-12-15：Phase 2B-Rev12 独立验收，2B-0 passed、2B-1 passed、2B-2 passed、2B-3 failed。新增 458 次调用、5,938,043 确认 Token。星云任务已终态，OSS 整包与逐成员 SHA 核验及本地清理完成。交付 SHA 9c7a12f1ba0bddf0e411b4b29f5293b78b9b5435e4b1bd90fa00bfd6b12c7135，见 results/round2_verse/phase2b_rev12/PHASE2B_REV12_REPORT.md。
- 2026-12-16：按人工裁定，Phase 2B（`ee241d3`）正式验收结项并永久只读封存，启动并收口零 Token Phase 2C-0。按有限传输补充裁定，`test110` 实测 83 道，73 道通过官方 0/1/1 对照，10 道按对照规则排除。另有 27 道记为 `source_transfer_excluded`，保留原始尝试回执。Cell 1 切分草案为 36 道训练、14 道验证、23 道评估，与 Phase 2A 源域交集为 0。ROCK 独立预检验证了降权工作进程的公网阻断和 1 道 SWE 的对照一致性，正式准入待审阅，活动实例为 0。星云任务已终态，模型调用、Token 和模型密钥读取均为 0。OSS 交付包已全量回读并核验 721 个成员，SHA-256 为 `cb6602ecc5dfd927899a97bd045ccccd9016ba839a79b070d77f4b7a429877e1`，本机镜像及归档副本为 0。见 [Phase 2C-0 验收报告](results/round2_verse/phase2c_0/PHASE2C_0_REPORT.md)。
- 2026-12-16 在 ROCK `my_project` 独立补测第 2、3 题，耗时 392 秒。两台实例均在客户端等待 130 秒超时后确认就绪。两题的固定镜像引用和 /testbed HEAD 均匹配，降权断网执行的六份日志经两端 SHA-256 核验和复判，结果均为 0/1/1。连同原预检，3/3 题与星云判分一致。平台未返回运行时 Digest，正式准入仍待审阅。补测活动实例、模型调用和新增模型 Token 均为 0。私有 OSS 整包及 19 个成员已回读验 SHA，本机临时副本已清除。见 [ROCK 补测回执](results/round2_verse/phase2c_0/rock_retest.json)。
- 2026-12-16 按人工裁定，Phase 2C-0 (9f81607 + 84a878a) 正式验收并永久只读封存。Phase 2C-Probes 清除 32 个未完成 OSS multipart 会话，复查为 0。星云控制面直连 ROCK 成功，三实例门控未过，SWE 裁定回退星云 Podman 与 OSS 缓存镜像。P0 历史回归 162/162 通过，六轮干跑第 1 轮的 h/g 挂载被既有角色边界拦截，完成 0/6，按裁定停机。P1、P2、P3 均未启动，新增模型调用和 Token 均为 0。星云均已终态，ROCK 活动实例和临时凭据为 0，本机临时副本已清除。私有 OSS 整包及逐成员校验通过，交付 SHA-256 为 `5743cb3692de99cfcce5cf6fd38565a54a5f37b76f1da1c9b1a10369d2071ade`。见 [Phase 2C-Probes 验收简报](results/round2_verse/phase2c_probes/PHASE2C_PROBES_REPORT.md)。
- 2026-12-16 按人工批准仅复验 P0。修复候选挂载、Git 元数据触发的内部 503 和串行 PID 命名空间复用误判。星云 v6 通过 162/162 历史回归、12/12 新增检查、6/6 轮合成双轨干跑，84 个角色正常退出，42 对重叠角色隔离通过，准入与回滚各 3 次，重算 0 轮。ROCK 三并发及独立读写、补丁、日志验 SHA 和清零通过，SWE 单后端选定 rock_sandbox。保留前次失败记录，付费探针和正式进化均未启动，真实模型调用及 Token 均为 0。OSS 整包和 34 个成员已全量回读，SHA-256 为 `c8768683f6613fe1cc5e45a6212cccb313deb6e5bd0af29dcaadeaab9686940b`，本地临时副本和远端活动实例均为 0。见 [P0 复验](results/round2_verse/phase2c_probes/PHASE2C_PROBES_REPORT.md)。
- 2026-12-16 Phase 2C-Probes Paid 单作业 SUCCESS，P1 无教练达标。P2 的 glm-5 和 deepseek-v4-pro 标签均合法，均答对 7/10，列为 IMO 执行器候选。P3 合成闭环 8/10，两局 ROCK 未就绪且未调模型，三道源域验证题未启动。独立账本 76 次调用，确认 182,390 Token，含预留 182,390/6,000,000，未知 0。星云终态、ROCK 与密文清零、历史冻结、OSS 回读及本机清理均已核验。交付 SHA `e21d7aef04898931dca12142dab0c99a7b3ea8c7e3926a93c398fbdfac6b4eab`。Phase 2C-1 未启动，等待人工审阅。
- 2026-12-16 Phase 2C-P3 ROCK 加固，星云作业 FAILED，12 并发门控 failed，MiniMax-M2.5 官方判分 0/3，Pass@1 未取得，共 0 次调用，确认 0 Token，未结算预留 0 Token。 ROCK 与密文已清零。交付 SHA-256 `da0c0ed9ac5759542045443169ab7b32217a0e48de3743bcb309541fc7d8e9a6`。
- 2026-12-16 Phase 2C-P3 ROCK 加固 v2，星云作业 `01a27e7a45c698777406204246fd8d8c` FAILED，两波六并发门控 failed。MiniMax-M2.5 官方判分 0/3，Pass@1 未取得，0 次调用，共 0 Token，未知请求 0 次。 ROCK 与密文已清零。交付 SHA-256 `ee3a82aa3ba379b4ab6899fa064fadb9c26365f6529006ad015f3aeceb7832f5`。
- 2026-12-16 Phase 2C-P3 ROCK 加固 v3，星云作业 `01a27e97b25bb857305e0a984c1394ce` FAILED，单波 12 并发门控 failed。MiniMax-M2.5 官方判分 0/3，Pass@1 未取得，0 次调用，共 0 Token，未知请求 0 次。 ROCK 与密文已清零。交付 SHA-256 `d703c05aeda52a630fd7f20af67c6110c245f7e684acb1b50f8f1aba9c43e833`。 24 次启动均返回 20g，6 个位置通过生命周期检查后等待其余实例，位置 0 缺少有效时长，另 5 个位置启动超时。按止损规则未重跑，四项授权均为 false。见 [v3 报告](results/round2_verse/phase2c_p3_rock_hardening_v3/PHASE2C_P3_HARDENING_V3_REPORT.md)。
- 2026-12-16 Phase 2C-P3 ROCK 加固 v4，星云作业 `01a27ece03f9f5b3e20f3204435ab7c4` FAILED。平台安装 `pip==24.0` 时退出，未执行 worker.py。两波 ROCK 门控及三题官方判分均未启动，模型调用和 Token 均为 0。未重跑，四项授权均为 false。 交付 SHA-256 `48f839a3a572047f715233b39e0e7c3caf1c9f752a8b5bb6e194dea9845605cb`。 已核验平台诊断包，无工作进程产物。见 [v4 报告](results/round2_verse/phase2c_p3_rock_hardening_v4/PHASE2C_P3_HARDENING_V4_REPORT.md)。
- 2026-12-16 Phase 2C-P3 ROCK 加固 v5，55/55 项离线测试通过。星云作业 `01a27eda75b7dd416891c03c47df9c9e` 成功安装平台指定的 pip 24.0，最终 FAILED。第 0 波 11 次启动均确认 20g，5 次 pending 超时均已回收，6 个位置均通过首次 HEAD 核验。集合后 4 个位置的自动清理时长超过 4,500 秒，门控失败。第 1 波和 MiniMax-M2.5 三题官方判分未启动，Pass@1 无观测值，调用、Token 和未知请求均为 0。未重跑，星云、ROCK、密文与本机工作目录均已清零，四项授权均为 false。交付 SHA-256 `bd7d8f90b384fcf7a88c483ba58083da080412c6c2d04ead160b56e30e4005f1`。见 [v5 报告](results/round2_verse/phase2c_p3_rock_hardening_v5/PHASE2C_P3_HARDENING_V5_REPORT.md)。
- 2026-12-16 Phase 2C-P3 ROCK 加固 v6，56/56 项离线测试通过。星云作业 `01a27f00145533a6a4b949d34a4f8008` 最终 FAILED。20g 两波门控均通过 6/6，时长观测 4,200 至 4,691 秒。MiniMax-M2.5 三题在求解阶段中止，未启动官方 pytest，Pass@1 无观测值，模型调用、Token 和未知请求均为 0。按止损规则未重跑。18 个 ROCK 实验的活动实例、星云活动作业、密文和本机工作文件均为 0。四项授权均为 false。交付 SHA-256 `8ef5fa21e6969753c72856436488e63faeec9245cdc7c4d5c438a88e89bf7dda`。见 [v6 报告](results/round2_verse/phase2c_p3_rock_hardening_v6/PHASE2C_P3_HARDENING_V6_REPORT.md)。
- 2026-12-16 Phase 2C-P3 ROCK 加固 v7，沿用 v6 两波各 6/6 门控，仅执行 Step 2。54/54 项离线测试通过。修复 SQLite 3.26 预留查询，分离角色错误与回收错误。星云作业 `01a27f3a53686ab1714176824d29a569` 最终 FAILED。MiniMax-M2.5 共 86 次调用、719,249 Token，未知请求 0。pyinaturalist-643 第五次启动判分环境成功并通过官方 pytest。另两题触发本地单请求输入估值上限，未判分。Pass@1 与正常完成率均留空，MiniMax 未准入。未重跑，8 个 ROCK 实验、星云作业、密文和本机工作文件均清零，四项授权均为 false。交付 SHA-256 `461fa347bbe9d434299ea017d069f1e918be349ee32076c6bd1bc440c313e00b`。见 [v7 报告](results/round2_verse/phase2c_p3_rock_hardening_v7/PHASE2C_P3_HARDENING_V7_REPORT.md)。
- 2026-12-16 Phase 2C-P3 ROCK 加固 v8。59 项离线测试全部通过。v7 的 86 次真实请求校准无低估、无预留违规。沿用 v6 的 12/12 门控。星云首次提交 `01a27f7bc3eac8950a71d0f3424388ec` 和唯一重试 `01a27f8035cf95e72fb09966413dbf02` 均为 FAILED，调度器分别无法安装 pip 24.0 和 tornado 6.1。两次均未进入 worker.py。MiniMax-M2.5 未执行 Step 2，官方判分 0/3，Pass@1 与正常完成率无观测值，SWE 未准入。 模型调用及 Token 均为 0，星云、ROCK、密文与本机工作文件清零，四项授权均为 false。交付 SHA-256 `16bd5629a38503a1a211af0b226e41ba6743af4f45df1573422ba8eff1fddb51`。见 [v8 报告](results/round2_verse/phase2c_p3_rock_hardening_v8/PHASE2C_P3_HARDENING_V8_REPORT.md)。
- 2026-12-17 Phase 2C-P3 ROCK 加固 v9，65 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a27f92697635429a281e26491db5c7` 已安装 pip 24.0 和 tornado 6.1，进入 worker.py 后因 Podman 配置文件权限不足而停止，未交接凭据，未启动 Step 2，未重跑。终态为 FAILED。MiniMax-M2.5 官方判分 0/3，Pass@1 未取得，正常完成率 未取得，0 次调用，0 Token，未知请求 0 次，预留违规 0 次。SWE 结论为 `not_admitted`。 星云、ROCK、密文与本机工作文件均已清零，四项授权均为 false。交付 SHA-256 `dc0589c09a96f60e9c9af11d100b7a8f1a4d3d721447f026408c406c5b9a7ce1`。见 [v9 报告](results/round2_verse/phase2c_p3_rock_hardening_v9/PHASE2C_P3_HARDENING_V9_REPORT.md)。
- 2026-12-17 Phase 2C-P3 ROCK 加固 v10，72 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a27fa91c815e55c21168d34b308fa2` 终态为 FAILED，未重跑。两容器均成功安装 pip 24.0 和 tornado 6.1，工作容器核验配置权限 0644。stellarmesh-51 触发本地单请求输入上限，未判分。pyinaturalist-643 通过 317/317，pymovements-1408 通过 10/11。MiniMax-M2.5 官方判分 2/3，Pass@1 未取得，正常完成率未取得，118 次调用，1,445,832 Token，未知请求 0 次，预留违规 0 次。SWE 结论为 `not_admitted`。星云、ROCK、密文与本机工作文件均已清零，四项授权均为 false。交付 SHA-256 `910b5dc24c04ca6c65da83453668b1d8f4852f13759be7fce5b7868b61014d5f`。见 [v10 报告](results/round2_verse/phase2c_p3_rock_hardening_v10/PHASE2C_P3_HARDENING_V10_REPORT.md)。
- 2026-12-17 Phase 2C-P3 ROCK 加固 v11，79 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a281ec25d99de1f9bf182245c18cc9` 终态为 FAILED。Stage A 在 a-dialog-0 停止，HTTP 429。未启动 ROCK、Stage B 或官方 pytest，未重试。kimi-k3.1-pro 官方判分 0/3，Pass@1 未取得，正常完成率 未取得，2 次调用，确认 389 Token，未知请求 1 次，预留违规 0 次。SWE 结论为 `not_admitted`。 星云、ROCK、密文与本机工作文件均已清零，四项授权均为 false。交付 SHA-256 `45b6b5f977a28058418f42337365b52ed39ff6e0b7eedab6ebea9feb63076530`。见 [v11 报告](results/round2_verse/phase2c_p3_rock_hardening_v11/PHASE2C_P3_HARDENING_V11_REPORT.md)。
- 2026-12-17 Phase 2C-P3 ROCK 加固 v12，85 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a282066bae0bff75b90d8347a992fc` 终态为 FAILED。Stage A 在 a-check 停止，HTTP 400。百炼返回产品未开通，无法确认温度 0 是否受支持，未触发温度豁免。未启动 ROCK、Stage B 或官方 pytest，未重试。kimi/kimi-k3.1-pro-highspeed 官方判分 0/3，Pass@1 未取得，正常完成率 未取得，1 次调用，确认 0 Token，未知请求 1 次，预留违规 0 次。SWE 结论为 `not_admitted`。 星云、ROCK、密文与本机工作文件均已清零，四项授权均为 false。交付 SHA-256 `a4aa50f14163f8c88cea093ac75bee19b232db0c9a583517a5749826f33e1fdd`。见 [v12 报告](results/round2_verse/phase2c_p3_rock_hardening_v12/PHASE2C_P3_HARDENING_V12_REPORT.md)。
- 2026-12-17 Phase 2C-P3 ROCK 加固 v13，87 项离线测试通过。沿用 v6 的 12/12 门控与 v8 校准。星云作业 `01a282247fe85bbb955a63c449769496` 终态为 FAILED。kimi-k3 官方判分 1/3，Pass@1 未取得，正常完成率 未取得，49 次调用，确认 362,137 Token，未知请求 0 次，预留违规 0 次。SWE 结论为 `not_admitted`。 星云、ROCK、密文与本机工作文件均已清零，四项授权均为 false。交付 SHA-256 `7678dde2001ba5051209bde94b0674807662289d9159e42c6de2ddd5a1a21f76`。见 [v13 报告](results/round2_verse/phase2c_p3_rock_hardening_v13/PHASE2C_P3_HARDENING_V13_REPORT.md)。
- 2026-12-17 Phase 2C-P3 v14 两题补测，aeye-lab__pymovements-1408 未通过，stellarmesh__stellarmesh-51 未通过。新增 1,500,780 Token。第三题只重判，第二题未运行。不合并计算 Pass@1，未启动 Phase 2C-1。交付 `6069600c0d56be39d26669320fc5a3f3ec126f456984a4a3833ae5a68804ea5f`。见 [补测报告](results/round2_verse/phase2c_p3_rock_hardening_v14/PHASE2C_P3_HARDENING_V14_REPORT.md)。
- 2026-12-17 Phase 2C-1A，源域 25/32 通过，7 个替换草案待审。ROCK 目标并发 128，按实际可用数执行。离线、打包、复验 25/19/25 项全部通过。模型调用 0，Token 0。首次交接超时，第二次回收查询中断，第三次降档续接成功。五项清零，四项授权关闭。交付 `9f8eb48d9534698ef62b29a20dda87f58b4020fe16ba17e299b0236ca4f7ba81`。见 [预检报告](results/round2_verse/phase2c_1a_preflight/PHASE2C_1A_PREFLIGHT_REPORT.md)。
- 2026-12-17 Phase 2C-1B Seed 42 作业 `01a28365fbf910f11097f2b049079d44` FAILED。Gate 0 通过 3/3。S₀ 训练 2/5、共享验证 1/5，提交前 PID 命名空间编号冲突，基线隔离待审，未进入 R1–R3。558 次调用、16,168,060 Token。按人工裁定失败交付，不续跑。五项清零。交付 `da4667504886f5ed0044880bbd6dc173da420d80dd1cd56e28e587d8eb17bbc1`。见 [失败报告](results/round2_verse/phase2c_1b_seed42_r1_3/PHASE2C_1B_SEED42_R1_3_REPORT.md)。


## Phase 2C-1B · Seed 42 · R1 · 作业失败，未自动重跑

星云 `01a283ded3595630c49912a44a829199`，FAILED。隔离基线零重算，新增 6,181,221 Token。五项清零，未继续下一轮。[验收记录](results/round2_verse/phase2c_1b_seed42_r1/PHASE2C_1B_SEED42_R1_REPORT.md)


## Phase 2C-1B · Seed 42 · R1 v2 · 作业失败，未自动重跑

星云 `01a28475e30e3ec8f21295a54ff3ab7a`，FAILED。隔离基线零重算，Stage 0 首笔 qwen4-max 返回 HTTP 400，确认新增 0 Token，1 笔用量未知，保留 18,000 Token 预留。未启动 ROCK 和 R1。五项清零，未继续下一轮。[验收记录](results/round2_verse/phase2c_1b_seed42_r1_v2/PHASE2C_1B_SEED42_R1_V2_REPORT.md)


## Phase 2C-1B · Seed 42 · R1 v3 · 作业失败，未自动重跑

星云 `01a28494b42df6e0379d817d47949809`，FAILED。隔离基线零重算，新增 3,228,853 Token。执行器微核验通过，内层第 7 笔请求超过本地字节上限，未生成检查点。五项清零，未继续下一轮。[验收记录](results/round2_verse/phase2c_1b_seed42_r1_v3/PHASE2C_1B_SEED42_R1_V3_REPORT.md)


## Phase 2C-1B · Seed 42 · R1 v4 · 作业失败，未自动重跑

星云 `01a2850082ee61973e7bbcfe45b9b330`，FAILED。隔离基线零重算，新增 9,454,170 Token。校准 150 条历史请求，欠估 0 条。共享验证探针遇到上游重复工具调用错误，未提交 R1。五项清零，未继续下一轮。[验收记录](results/round2_verse/phase2c_1b_seed42_r1_v4/PHASE2C_1B_SEED42_R1_V4_REPORT.md)


## Phase 2C-1B · Seed 42 · R1 v5 · 检查点已提交并异目录恢复核验

星云 `01a286b3d549a6b566383b35411bb0a7`，SUCCESS。隔离基线零重算，新增 19,965,000 Token。本地循环截停 1 题。五项清零，未继续下一轮。[验收记录](results/round2_verse/phase2c_1b_seed42_r1_v5/PHASE2C_1B_SEED42_R1_V5_REPORT.md)


## Phase 2C-1B · Seed 42 · R2–R3 · 提前停止，未自动重跑

星云 `01a287444a6d08225e7bae624628b60d`，FAILED。新增 13,275,685 Token，本地循环截停 1 题。五项清零，未进入 R4。[验收记录](results/round2_verse/phase2c_1b_seed42_r2_3/PHASE2C_1B_SEED42_R2_3_REPORT.md)


## Phase 2C-1B · Seed 42 · R2–R3 v2 · 提前停止，未自动重跑

星云 `01a287ffbd1d43da12db26bd4fbeaf02`，FAILED。新增 22,325,084 Token，本地循环截停 3 题。五项清零，未进入 R4。[验收记录](results/round2_verse/phase2c_1b_seed42_r2_3_v2/PHASE2C_1B_SEED42_R2_3_V2_REPORT.md)

## Phase 2C-1B · Seed 42 · R2 外层恢复成功，R3 停机待审

星云 `01a289117ac36c366d7f1828408da5f1`，FAILED。R2 复用全部 24 份判分并完成外层更新，检查点已回读和异目录恢复。R3 生成的 Conversely 触发 converse 子串规则，候选未提交。8 份探针的云端 ACK 全部完成。本次新增 7,522,106 Token，累计子预算使用 29,847,190 / 55,000,000。五项清零，未重跑或进入 R4。[验收与取证](results/round2_verse/phase2c_1b_seed42_r2_3_v3/REPORT.md)

## Phase 2C-1B · Seed 42 · R3 v4 已提交，硬停待审

星云 `01a28963e87495ce3c53d6e84ac9a3ae`，SUCCESS。修复 Conversely 静态审计误判，复用 8 份探针和 7 次优化器响应。正式训练 1/5、验证 0/5，候选未采纳，保留 h₂，更新 g₃。新增 15,980,374 Token，累计子预算 45,827,564 / 55,000,000。检查点异目录恢复通过，五项清零，未进入 R4。[验收报告](results/round2_verse/phase2c_1b_seed42_r2_3_v4/REPORT.md)

## 2026-12-19 · Phase 2C-1B Seed 42 R1–R3 离线取证

九份私有归档复核，正式 40 份与探针 42 份分开计数。候选准入 0/3，保留树未变。修复探针 2/9 均来自已通过题，验证同树判分翻转 0/10。R3 最终提交树未验证。外层净内容 96.42% 属源域或环境特化。零模型调用、零新增算力，本阶段止于取证。[报告](results/round2_verse/phase2c_1b_seed42_r1_3_forensics/FORENSICS_REPORT.md) · [归档回执](results/round2_verse/phase2c_1b_seed42_r1_3_forensics/delivery_archive.json)

## 2026-12-19 · Phase 2C-2 Cell 2 Seed 42 失败止损

共享 IMO 基线训练 58%、验证 52%，合法率均为 100%。S₀ 可零重算恢复。G₀ R1 中断，最终包 PUT 因签名请求头缺失返回 403，无法核实首发异常及最终费用。账本确认 673,844 Token，最后心跳 778,609 Token。未重跑，暂无跨域结论。[失败报告](results/round2_verse/phase2c_2_cell2_imo_swap/CELL2_IMO_SWAP_REPORT.md)

## 2026-12-19 · Cell 2 Seed 42 从 S₀ 续跑，G₀ R3 止损

原微探针与 S₀ 的 102 笔原样恢复，零重算。旧 G₀ 按 7M 上界计入，三臂各限 5,775,385。G₀ R1 验证 72% 采纳，R2 为 70% 回滚。R3 容器等待预算后超时，未形成成绩。G₃ 与教材臂未启动，不作跨域推断。新增 484 笔共 5,423,687 Token，全额结算，原预算保守计入 13,097,531 / 25,000,000。终包与独立账本相符，未重跑。[续跑报告](results/round2_verse/phase2c_2_cell2_imo_swap/resume/CELL2_IMO_SWAP_REPORT.md)
