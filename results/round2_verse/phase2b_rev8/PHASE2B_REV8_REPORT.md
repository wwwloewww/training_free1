# Phase 2B-Rev8 验收简报

最终状态：**failed**。2B-0 passed；2B-1 passed；2B-2 failed；2B-3 not_run_failed_prior_gate。原因：[Errno 2] No such file or directory: '/checkpoint/binary/train_package/output/real-job/actors/0014-executor/output/actor_result.json'。

2B-2主因：第14角色的crun clone报Resource temporarily unavailable，未产生actor_result；具体宿主进程/线程/PID配额来源未被现有日志确认。SWE只完成3题受信判分（2过1未过，仅为已判子集），第4题中断不记模型0分；IMO生成9题全新答案但未判分，第10题启动失败。SWE的本地402是停止准入相关响应，不是百炼402，也不据此宣称Token耗尽。Stage2含历史6,460共确认3,641,470/5,000,000，全部214新请求已结算且0新增未知；停止后未重跑、未启动2B-3。详见 [calibration_failure_diagnostic.json](calibration_failure_diagnostic.json)。

Rev8 新增 **214次调用 / 3,635,010确认Token**。无损结转历史1,021次 / 2,205,699确认Token及1笔300,000永久预留后，累计 **1,235次 / 5,840,709确认Token**；确认加保守预留 **6,140,709/20,000,000**。新增未知 **0**，历史预留未释放。子阶段上限维持0/4M/5M/11M，旧2B-2的6,460 Token继续计入5M，未拼接旧IMO答案。

五核心文件与49dcb6f/eeab775字节相同，三项批准契约逐字冻结。2B-1完整结转实际应用：**True**；新增探针调用和Token均为0。Rev7教练原平台FAILED与归档后回传恢复事实完整保留，恢复回执SHA及人工新授权严格核对。结转Rev6 E1锁qwen3.7-plus-2026-05-26、三家诊断和Rev7 qwen4-max；三家继续fail_closed_pending_human_review。任一结转条件失败即停机，不静默重测。

2B-0计划150项（保留原137项，新增13项缓存/状态锁/完整结转合同），实际运行 **150项**、总结果 **True**。PID1/UID隔离、7对重叠、双域并发初始化和三类调用前篡改守卫均以真实回执为准。真实0-Token镜像生命周期结果：**passed**，见 [task_image_preflight.json](task_image_preflight.json)。该门控使用与2B-2一致的TwoDomainBackend/runtime_environment上下文，只下载冻结校准清单第一题的OSS缓存镜像；load、inspect、SWEContainerSession start/execute('true')/close、rmi/prune逐项验证，零模型调用且不读密钥。

ImageCache的TMPDIR由engine UID20001独占、0700；镜像tar显式移交该UID、0600，并在finally删除。受信宿主评估临时目录也核验为20001/0700；非受信UID10001角色权限与挂载未放宽。子进程失败/超时保留脱敏有界stdout/stderr、返回码及tar/TMPDIR/磁盘统计。工作进程采用独立status_lock与锁保护状态，模拟归档上传后终态回调及solver_lock字典的单测均纳入上述150项。

仅2B-0与完整结转通过后，才从头执行冻结SWE10+IMO10，双域并发2、episode独立记账；两域非0非饱和、IMO合法标签率100%、零新增基础设施/协议/防火墙错误方可进入2B-3。微冒烟仅1个h候选和1次g更新，SWE3训练+3验证；训练补选限首批全过触发。实际差异即使0字节亦保留；未执行的差异占位在JSON明确标注。真实标定/微冒烟未完成时，完整预算预测保持null，不将探针成本当进化成本。

预算适配保留新前缀累计账本中的全部1,021历史事件行，冻结预算器只管理Rev8活动行；每次准入仍计入全部历史确认、永久未知、本轮确认及在途预留，并在调用前持久化镜像到累计账本。未知不清零、模型ID不重命名、没有伪造占位调用。实际账本与成本见 [token_summary.json](token_summary.json)。

分层核验：**1094份旧Git文件、13218条旧OSS元数据**未漂移。884早期对象及Rev2–Rev5归档全量元数据比对和固定3样本CLI；Rev6结转两归档、Rev7四归档及全部Rev8新归档全量CLI回读、逐成员SHA。任一漂移触发全量字节回退并fail-closed。

全部任务只用Nebula CPU12/24GiB/GPU0；SWE217继续延后、无预取，TB16仅附录。Stage1C、完整VERSE进化、封存测试模型评测均未启动。重型产物验证后清理本地，LOG只追加；main推送并核验远端SHA后立即停止，等待人工审阅。

证据：[总验收](phase2b_acceptance.json)、[完整结转](carry_over_decision.json)、[镜像门控](task_image_preflight.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[完整g差异](smoke_g.diff)、[预算预测](phase2c_budget_projection.json)、[故障诊断](failure_diagnostic.json)、[归档](delivery_archive.json)、[清理](local_storage_cleanup.json)、[停机](final_process_shutdown.json)。
