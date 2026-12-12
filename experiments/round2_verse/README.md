# VERSE Phase 2A：离线接入与兼容预检

上游固定为 `wzekai/VERSE@d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9`，历史基线为 `e7a1f8872f08aedd48e7584c666f1e04051fa947`。本目录仅授权 Phase 2A；两个后续授权标志均为 false，当前真实模型调用预算为 0。所有测试、任务镜像导入和官方判分在 Nebula Linux 12 CPU / GPU=0 执行。

## 代码与信任边界

- `patch_upstream.py` 生成固定上游的受审补丁副本。保留原始文件 SHA、生成的 diff 和每次提交包的逐文件 SHA；不原地修改上游检出。
- `adapter.py`、`broker.py`、`api_runtime.py`、`frontend_bridge.py` 建立 Messages/纯文本 Chat 合约、角色能力与预算预留边界。本阶段 provider 只接受显式合成 fixture；真实 provider 在读取密钥前拒绝运行。
- `setup_rootless.py`、`engine_ns.py` 用受信 MDL 外层准备进程建立私有父命名空间和 UID 20001 rootless 引擎；角色容器由 Podman + crun 运行，网络关闭、capabilities 清空、no-new-privileges，PID/IPC/UTS 私有。当前内核不支持嵌套 cgroup 委派，使用 Nebula 作业资源边界与 CPU affinity，并明确记录该限制。
- `remote_tests.py` 在真实离线容器中运行合约单测、种子逐字核对及同时存活的 g/h 进程隔离测试。合成传输用量与真实 Token 分开记账。
- `compat_driver.py`、`compat_case.py`、`benchmark_runtime.py`、`engine.py` 仅在受信评估器执行原始 SWE/TB 生命周期与官方测试。g 不挂载这些文件、参考解、测试、切分或排除表。
- `isolation.py` 与 `abc.schema.json` 校验完整 S0 树、g SHA、静态审计和原子块标注。静态规则的覆盖以实际单测为准；语义化脏先验的裁定仍需要受审标注。
- `domain.py` 是非编程域接口规格，不加载 IMO 题目、标签或封存测试数据。

## 源码打包与远端执行

Mac 只用于源文件编辑、AST 解析、打包与存储校验。`prepare.py` 不导入上游、测试、适配器或模型客户端；签发的精确 OSS 能力保存在 Git 忽略的私有包中。使用当前项目 uv 环境，以项目根目录作为工作目录：

```sh
PYTHONPATH=. .venv/bin/python experiments/round2_verse/prepare.py --run-id verse-phase2a-tests-REVIEWEDID --mode tests
PYTHONPATH=. .venv/bin/python experiments/round2_verse/submit.py --run-dir work/round2_verse/phase2a/verse-phase2a-tests-REVIEWEDID
PYTHONPATH=. .venv/bin/python experiments/round2_verse/poll.py --run-dir work/round2_verse/phase2a/verse-phase2a-tests-REVIEWEDID
PYTHONPATH=. .venv/bin/python experiments/round2_verse/collect.py --run-dir work/round2_verse/phase2a/verse-phase2a-tests-REVIEWEDID
```

上述示例需要先填写经审阅的唯一 run ID。提交前查询队列，提交意图和 task ID 防止不确定状态下重复提交。平台显示的 e7a1f88 是基线；实际执行源码由包内 `source-manifest.json` 全量 SHA 约束，最终 Git 提交在本阶段验证结束后产生。

兼容筛选使用原始 train/validation ID，不加载原始 sealed-test ID。`--mode compat --compat-scope all --compat-domain swe|tb --shards 4 --shard 0..3` 只分配执行顺序，不改切分。分片函数的覆盖/无交集性质在远端单测核验；聚合器拒绝未全覆盖、缺少正式回读回执或无参考对照的最终冻结。

## 公共输入与 OSS

`cache_public_image.py` / `acquire_public_inputs.py` 仅流式搬运官方公共 Registry 的原始字节到 OSS：校验官方 manifest、config 与每层 SHA，然后以 OSS CLI 全量回读验证整个 OCI/Docker archive。镜像不在 Mac 落盘、展开或运行。Nebula 导入前再次检查全文件 SHA，导入后检查原始 config ID；已验证的原始 archive 直接复用，避免格式转换改变身份。

每段读取固定 16MiB；同一不可变 blob 的后续分段复用官方返回的临时 CDN 地址，地址只在内存中，过期时在相同六步上限内向 Registry 更新。Registry Bearer 不发送给 CDN，manifest 不缓存为可变标签。32MiB 实际字节对照验证了地址复用与 SHA；逐层、整个 archive 的校验和原有有限恢复次数保持不变，运行中的传输不热修改。

`plan_source_recovery.py` 只为原先源下载失败、后来同一镜像已完整验证的固定 ID 准备恢复批次。原分片归档未完成时保留失败及时间证据；归档完成后直接核对全部成员已验 SHA、原行仅源获取失败且没有官方判分结果。入选清单在提交前冻结并纳入执行源码清单；聚合仍须回到原完整归档核验，已获得官方对照结果的任务不进入该恢复分支。

宿主会话中断后，`recover_host_interruption.py` 要求新的进程核对证据及已消失的旧 PID：完整上传只续作 CLI 校验，未完成传输保留中断记录并沿用有限恢复计数，原远端任务不重提。`acquire_public_inputs.py` 用自动随进程退出释放的文件锁保护短暂元数据切换，避免普通预取进入恢复时的锁替换间隙；镜像 SHA、原 manifest 与次数上限保持原规则。

原始镜像、任务记录、判分长日志和实验归档保存在独立 Phase 2A OSS 前缀。`collect.py` 全量回读并验证所有成员后只保留轻量元数据，删除本地归档。`poll.py` 与 `watch_qualification.py` 在当前会话读取既有任务状态、处理独立镜像验 SHA 回执，不建立定时自动化。

各次整包、逐题和最终交付包的 CLI 回读使用独立检查点目录，避免共享默认目录的清理相互影响；CLI 退出 0、整包 SHA 和所有成员 SHA 仍须同时通过。读取失败的脱敏诊断保留在对应 run 中，原 OSS 归档不覆盖。

`evidence.py` 在内存生成归档，避免最终 gzip 再占用远端 scratch；显式记录不可移植的 socket/FIFO。新的兼容任务每题独立回传 OSS，`collect_cases.py` 可逐题全量验 SHA 并删除本机回读副本。只有镜像缓存已独立验证时才清理本轮镜像标签。失败尝试不覆盖：TB s1 原尝试归档时磁盘配额耗尽，保存失败诊断，以 4 个互不重叠的小批次重做全部冻结对照；`recover_environment_cache.py` 仅恢复已验证环境身份，不恢复判分结果。聚合时显式传入 `--replacements work/round2_verse/phase2a/qualification_replacements.json`，缺少任何原始 ID 或有效回读证据则拒绝冻结。

最终 `archive_delivery.py` 另行保存各次实际执行的源码版本、逐文件 SHA、脱敏作用域配置、失败诊断与 CLI 回执。签名能力配置不进入该包；最终报告在全部核验通过后才生成。

交付包内相同源码字节按 SHA256 只保存一份；每次运行的 `source-manifest.json` 和 `source_snapshot/FILE_BLOBS.json` 保留全部路径及其字节对象位置。恢复任一执行版本时按该索引复制字节，并逐文件与该次 manifest 验 SHA；去重不省略任何执行版本或文件。

`cleanup_worker_logs.py` 只清理已全量验证的 worker 归档所覆盖的生成日志副本。最终交付包还保存宿主协调/公开输入传输日志的脱敏副本、原始本地 SHA 和清理映射；`cleanup_delivery_logs.py` 须核对该包及映射的完整回读凭据、每个归档成员 SHA 和当前本地 SHA，并确认全部已提交任务结束后才删除副本。代码、轻量结果和恢复索引保留；历史封存文件不参与清理。

`history_audit.py` 对全部既有封存归档作不展开的全量 SHA 校验，`history_metadata_audit.py` 对既有对象元信息与 e7a1f88 Git 文件作只读比较；LOG 只允许追加。

## 停机边界

原生 `chroot_exec.py` 导入、实例化和直接运行均硬拒绝，Bedrock fallback 与自动重试关闭。原生单进程进化入口硬拒绝；`launch.py` 只接受配置验证。将来启用模型运行需要独立审阅的双进程调度实现、模型家族预算边界和原生参数探针，修改一个环境变量不能启动进化。本阶段提交推送后停止，等待人工审阅。
