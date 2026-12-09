# Stage 1B 零成本归档法医核查

Stage 1B 已按用户本次裁定获人工验收通过，豁免项仅为 `expected_zero_unknown_usage`。原自动审计的 false、21笔未知用量及6.3M预留均永久保留；不核销、不退款、不改写。全部21笔明确替补均在原账本中找到唯一的同请求体、已结算记录，详见 [人工裁定回执](human_acceptance.json)。

本次分析只读本地已回收归档，没有访问OSS、平台或模型服务，没有执行任何候选代码。48个封存检查点、Stage 1A/B账本及旧结果在分析前后逐文件核对哈希一致。网络与子进程禁止钩子在分析入口启用；后续唯一网络操作是用户明确要求的GitHub发布。**未启动 Stage 1B-v2 或 Stage 1C。**

| 核查项 | 结论 | 详细证据 |
| --- | --- | --- |
| 三个被拒元侧候补 | 都只补齐 `forward` 返回对话历史，无元记忆或追踪机制。s1 G3同时触发请求上限和tests白名单；s1 G10撞请求上限；s3 G7只有tests白名单拒收 | [完整尸检](01_rejected_meta.md)、[三个完整Diff](rejected_meta_diffs/) |
| 四份高分任务补丁 | 主要是审稿准则、输入整理/长度处理、两步审稿和输出修复。存在通用固定规则与回退，但未发现题目ID查表、标签文件读取或按格式直接决定标签 | [任务补丁审阅](02_top_tasks.md)、[四份累积Diff](top_task_diffs/) |
| 共享工具层演化 | 三种子都出现工具工程改动。s1 G2从Gen0独立分叉，**没有继承**G1的上限后额外请求；最高分G11沿G2分支。已加载组的返回错误标记率较低，但有效补丁率也较低，不能声称因果改善 | [跨种子工具层对比](03_shared_runtime.md)、[28份清单](shared_patch_inventory.json) |
| 24/46历史读取 | s1为3/16，s2为11/15，s3为10/15；未读主要集中s1。录取与否的读取率无明显差别；失败模式关联仅具探索性，不能说明读取造成提分 | [交叉表与边界](04_history_reads.md)、[逐窗口CSV](coach_windows.csv) |

本轮的0/3合格 I_T结论保持不变。共享工具层确有改动；三份被拒meta改动也不等于“形成了持久元记忆但被误杀”。原实验没有冻结干预对照，现有归档不能识别工具修复、审稿提示、父代选择及历史读取各自的因果贡献。

复算入口为 `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m experiments.round1_hyperagents.stage1b_forensics`。脚本只写本目录，SQLite以 `mode=ro&immutable=1` 打开；仅静态解析源码和历史日志，不导入actor。原始长轨迹、论文、凭据和平台环境日志均未发布。输入文件哈希及零调用声明见 [provenance.json](provenance.json)。

[最终独立验证](verification.json)已在内存中逐一应用七份Diff，核对目标源码或重建SHA；另有五项离线解析/保护检查通过。可发布文件哈希见 [artifact_manifest.json](artifact_manifest.json)。
