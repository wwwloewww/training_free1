# Stage 1A 执行边界

完整指导书保留在仓库根目录 EXPERIMENT_SPEC_ROUND1.md。

1. 防火墙：不得直接使用上游 host 网络和整仓 RW 挂载。数据准备进程可信，进化进程不可信；可信进程生成的测试文件置于独立宿主机保险库，原始整库与 .git 不得挂载。必须做真实容器负向渗透测试和 domains 只读/还原检查才能通过。
2. S₀：task_agent.py、agent/、utils/ 与实际导入闭包必须固定。不得仅比较 task_agent.py；元侧共享代码变更须独立命名空间。
3. Token：真实调用仅走统一代理；发请求前持久化预算预留。未知结算保留额度，不无限重试。当前 probe.py 是受限的合成探针网关，不是可运行不可信智能体的正式代理。
4. 搜索：禁止 edit_select_parent，固定 score_child_prop；生成每代准入清单。不运行上游 setup_initial.sh，因为其默认会评估 test。
5. 种子：仅 Stage 1A 微冒烟允许单种子；后续条件必须三独立种子，终测三次重复。
6. 发布：仅代码、配置、ID、紧凑统计与补丁；凭据、数据原文、原始轨迹、镜像均不入 Git。

Dockerfile.cpu 是待构建配置，不代表镜像已构建或防火墙验收通过。星云宿主任务镜像可能含 CUDA，但请求 GPU=0；最终智能体镜像必须是独立纯 CPU 镜像。

当前 Stage 1A 验收闸门为 `python -m experiments.round1_hyperagents.gate`，缺少任一项验收证据立即返回非零。阶段通过也不授权自动执行 Stage 1B。
