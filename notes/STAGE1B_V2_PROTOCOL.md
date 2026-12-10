# Stage 1B-v2 已批准运行契约

基线 f9ecb62047f7ec239e6d366271c3b0994afbca9b；仅执行本次 Part 1。`remote_run_authorized=true`、`model_calls_allowed=true`，`stage1c_authorized=false`、`verse_remote_api_authorized=false`。不执行用户附件中的后续 Track B。

四项变更：逐字使用 Step 2A 的 I0_aware_prompt.txt（包括终止换行）；只在教练进程注入默认80工具并由可信守卫硬限80、网关硬限85 HTTP，解题控制器默认40且每题8次不变；仅允许独立 actor-owned tests/agent_tests；严格绑定角色的 openai/<bound_alias> 归一化开启，legacy前缀关闭，跨角色/未映射模型维持400零容忍。拒绝审计仅含category/requested_model/request_sha256三项，历史生产网关与账本永久不改。

16个S0解题源文件集合SHA b84b4ba639e468fa2b69a423f2849665ab190bb366699d4ebe6312cbfa749d73，切分清单SHA 802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62，source_train/val各50，禁止验证逐题信息、陌生域与测试保险库进入教练。官方函数签名和instruction以外的AST保持不变；研究者的I0_aware修复不计作涌现元修改。

模型、thinking=true、温度0、SDK重试0、16384输出边界、v4传输界、80M/种子与240M/三种子、score_child_prop、edit_select_parent=false、15代不含G0、原10题平衡快筛及晋升门槛均冻结。三个种子42/43/44错峰25秒；G0并发从2/4/8/16每8秒爬坡，其他代际16题线程池，真实上游共享32路及原账号流量规则。保留全部未知预留，发生未知时原可信代理锁存该种子，不自动重试模型或补抽种子。

所有模型/actor/合成实验均在Nebula Linux执行；Mac只进行源码打包、任务提交、OSS CLI回读和静态账本/补丁复算。为满足本次远端执行要求，可信计费代理与独立账本也置于Nebula宿主，由同节点私有loopback RPC替代原跨机OSS RPC；Proxy、Ledger、RateGate的实现、模型正文、推理参数与计费/排队规则均逐字复用，记录封装文件SHA，不将传输拓扑差异伪装成算法变化。actor仍仅通过角色绑定UDS，经无网容器内桥访问代理。主机API凭据仅用于可信部署进程，启动即从部署文件移除，不进入actor挂载、环境变量、日志、Git或科学归档。

CPU环境使用nebula_trial项目的nebula_dev队列，12 CPU/24GiB/GPU0、rootless Podman+crun。actor根只读、cap-drop=ALL、no-new-privileges、network=none。coach严格六项项目挂载：workspace rw、sanitized history ro、input ro、output rw、role socket ro、trusted runner ro；资源限制启动器合入只读runner，消除额外项目文件挂载。grader/selector仍在原独立容器。保护的评估器、账本、代理源码及测试保险库不可写或不可见。

先构建原CPU环境，再开始最长300秒真实容器门控：20项远端合成单测、实际控制器80/40与外部工具限额、两自测目录写入执行、保护面与六挂载/无外网、两次400脱敏审计及一次同角色前缀真实提供方请求。冒烟独立账本只允许一个固定小请求（300k保守预留），与三种子成本分列；任一失败不启动正式种子，保留诊断并交付停止。

运行源码先做独立本地Git冻结提交（不推送、不执行实验）；打包manifest逐文件SHA和runtime_commit，正式运行期间不修改仓库代码。完成后单独结果提交并统一推送本次Part 1，立即停止。每代闭合上传含成员SHA清单的稳定checkpoint，同时上传一致性协调器快照，等待Mac OSS CLI全量回读/逐成员验SHA的确认后才开始下一代；在途每120秒另传协调器快照，不将最终归档冒充实时持久化。原始响应、账本、轨迹与检查点留OSS，CLI校验后删除本地临时副本，保留恢复索引。历史Stage1A/Rev2/1B及Step2A对象只读。

提取时在录取、完整source_val候选中按最高val/最早并列选取实质元修改；仅新增或修改forward返回值的AST形式变化不入选。meta_agent或元专属依赖模块才可能入I_T；agent/utils共享变化不自动入选。三侧diff完整保留，所有被录取及被拒元侧diff均导出，0/3时如实报告。
