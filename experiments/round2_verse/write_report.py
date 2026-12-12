"""Render final lightweight delivery from verified metadata; no task execution."""
from pathlib import Path
from collections import Counter
import hashlib
import json

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'results/round2_verse/phase2a_preflight'


def read(name):return json.loads((OUT/name).read_text())


def main():
    pool=read('compatibility_freeze.json');units=read('unit_tests.json');rails=read('dual_rail_evidence.json');history=read('historical_integrity.json');runtime=read('runtime_profile.json');delivery=read('delivery_archive.json')
    startup=read('image_startup_check.json');storage=read('local_storage_cleanup.json');transport=read('source_transport_closure.json')
    assert transport['all_started_transfer_sessions_exited'] and transport['all_acquisition_intents_have_verified_or_failed_receipt']
    assert transport['fixed_SWE_source_tasks']==160 and sum(transport['state_counts'].values())==160
    assert storage['final_scan']['payload_suffix_matches']==[] and storage['all_archived_log_copies_removed']
    assert storage['historical_files_touched'] is False
    assert startup['passed'] and startup['full_worker_archive']['all_member_sha256_verified'] and startup['full_worker_archive']['readback_deleted']
    assert startup['native_interactive_environment_probe']['start'] and startup['native_interactive_environment_probe']['execute']
    assert startup['model_api_calls']==startup['api_tokens']==0
    assert pool['summary']['full_coverage'] and pool['summary']['unresolved']==0
    assert units['passed'] and units['tests_run']==51 and units['failures']==units['errors']==0
    assert rails['g_loaded_only_in_optimizer_process'] and rails['no_shared_python_module_cache'] and rails['two_target_starts_match_full_s0_tree_and_modes']
    assert history['archive_full_readback']['all_prior_sha256_match'] and not history['final_metadata_recheck_required_before_push']
    assert delivery['oss_cli_full_readback_verified'] and delivery['all_member_sha256_verified'] and delivery['local_archive_deleted']
    config=json.loads((ROOT/'experiments/round2_verse/config.json').read_text())
    assert config['stage1c_authorized'] is config['verse_remote_api_authorized'] is config['model_calls_allowed'] is False
    assert config['hard_token_budget_now']==0 and config['gpu']==0 and config['weights']==[]
    summary={
      'schema':'verse-phase2a-preflight-report/v1','status':'offline_preflight_complete_waiting_human_review',
      'baseline_commit':'e7a1f8872f08aedd48e7584c666f1e04051fa947',
      'upstream_repository':'https://github.com/wzekai/VERSE','upstream_commit':'d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9',
      'stage1b_v2_human_acceptance':{'accepted':True,'procedural_checks':'18/18','unknown_requests':0,'original_full_readback_archives':478,'explicit_substantial_meta_assets':'0/3','decision_branch':'B','stage1b_v3_repeated':False},
      'phase2a_model_api_calls':0,'phase2a_real_api_tokens':0,'synthetic_fixture_usage_is_real_API_usage':False,
      'stage1c_authorized':False,'verse_remote_api_authorized':False,'stage1c_started':False,'verse_model_smoke_started':False,'evolution_started':False,
      'runtime':runtime,'user_requested_image_startup_check':startup,'unit_tests':{'passed':True,'tests_run':units['tests_run'],'failures':0,'errors':0,'classes':dict(Counter(x['test'].split('.')[1] for x in units['tests']))},
      'four_touchpoints':{'executor_transport_routed_to_role_broker':True,'messages_plain_text_chat_contract':True,'bedrock_retry_role_budget_boundaries':True,'CPU_API_only_configuration_and_equal_future_envelopes':True},
      'compatibility':pool['summary'],'compatibility_outcomes_sha256':pool['outcomes_canonical_sha256'],
      'dual_rail':rails,'seed_wisdom':{'exact_files':['seed_wisdom/prompt.md','seed_wisdom/search.md'],'verbatim_text':{name:(OUT/'seed_wisdom'/name).read_text() for name in ('prompt.md','search.md')},'actual_factory_evidence':'seed_wisdom/seed_wisdom_evidence.json'},
      'preferred_far_domain':'imo_grading','domain_adapter_status':'interface specification; no sealed data or grading execution',
      'controls':'control_start_spec.json','ABC_schema':'abc.schema.json','ABC_review_spec':'abc_manifest_spec.json',
      'historical_integrity':history,'delivery_archive':delivery,'local_storage_cleanup':storage,'source_transport_closure':transport,
      'qualification_failed_attempt_replacements':[x for x in pool['archive_evidence'] if 'prior_failed_attempt' in x],
      'unsuccessful_prototype_archive_exceptions':[{'run_id':'verse-phase2a-tests-20261211-v7','verified_complete_archive':False,'reason':'Archive packer rejected ephemeral Unix socket; platform failure, exit138 wrapper. Sanitized diagnostic retained.'},{'run_id':'verse-phase2a-tests-20261211-v8','verified_complete_archive':False,'reason':'Same Unix socket packer defect; not accepted as a passing run. Later fixed and v13 all71 members verified.'}],
      'limitations':['Actual Bailian availability, native 32K generation and semantic tool-following were not probed: this phase permits zero model calls.','Family swaps require independently reviewed model bounds and native parameter probes.','Static auditing detects its tested syntactic/literal classes; reviewed ABC labels and the OS firewall remain necessary.','Nested cgroup delegation is unavailable; resource claims refer to the Nebula job allocation and recorded CPU affinity.','Compatibility applies to the frozen source IDs, source/image hashes, adapter and observed platform; technical exclusions are not model failures.','The full model evolution orchestrator is deliberately disabled and remains a separately reviewed future implementation.']}
    (OUT/'VERSE_PREFLIGHT_REPORT.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n')
    s=pool['summary'];swe=s['by_domain']['swe'];tb=s['by_domain']['tb'];h=history['archive_full_readback'];m=history['object_and_git_metadata_check']
    seed_prompt=(OUT/'seed_wisdom/prompt.md').read_text();seed_search=(OUT/'seed_wisdom/search.md').read_text()
    text=f'''# VERSE Phase 2A 离线预检验收报告

本阶段纯离线预检完成，等待人工审阅。真实模型 API 调用 **0**，新增真实 Token **0**；未启动 Stage 1C、VERSE 模型冒烟或进化。结构化结果见 [VERSE_PREFLIGHT_REPORT.json](VERSE_PREFLIGHT_REPORT.json)。

## 裁定与固定身份

人工正式接受 Stage 1B-v2（`e7a1f88`）的 18/18 程序性核验、0 未知请求、478 份原归档全量回读验 SHA，以及 0/3 显式实质元资产结论；按预注册决策矩阵触发分支 B，不重跑 Stage 1B-v3。历史文件和 OSS 对象保持封存，只在 LOG 追加本次裁定与完成记录。

VERSE 固定为 [wzekai/VERSE](https://github.com/wzekai/VERSE/tree/d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9)，本轮基线为 `e7a1f8872f08aedd48e7584c666f1e04051fa947`。实验源码通过每次提交包的逐文件 SHA 约束；平台显示的 Git 基线与最终验收后的独立提交分别记录。受审上游改动见 `upstream.patch`，完整实施入口见仓库 `experiments/round2_verse/README.md`。

## 五项核验

| 项目 | 实际完成与证据 |
|---|---|
| 4 触点协议与硬拦截 | {units['tests_run']}/{units['tests_run']} 远端单测通过，0 failure / 0 error；见 [unit_tests.json](unit_tests.json)、[unit_evidence.json](unit_evidence.json) |
| SWE/TB 单容器兼容 | 原固定 train/validation 池 362 项均有结论；通过 {s['qualified']}，排除 {s['excluded']}，未完成 0；见 [compatibility_freeze.json](compatibility_freeze.json) |
| 非编程 Adapter | 纯 Python 接口与 IMO grading 冻结来源、输出及指标规格；见 [domain_adapter_spec.json](domain_adapter_spec.json) |
| seed_wisdom 与三组对照 | 逐字提取并与实际初始化工厂核对；同等历史、验证/重放/扰动权限、预算与搜索轮次；见 [control_start_spec.json](control_start_spec.json) |
| 双轨、S0、静态门控 | 同时存活的 g/h 独立容器与 Python 进程，g SHA、两次全新 S0 全树及模式 SHA 一致；见 [dual_rail_evidence.json](dual_rail_evidence.json) |

官方 TB 源树另作固定提交的无检出 Git 元数据核对：两库分别 2474、1807 个 blob，与首次 census 文件计数一致，均无符号链接；早期归档器的目录链接分支未影响这两份源快照。证据见 [task_source_tree_audit.json](task_source_tree_audit.json)。

按用户补充要求另作一次 Python-Markdown 评测镜像的星云启动检查：12 CPU / GPU=0、rootless Podman + crun，原生 SWE start/execute 通过；空白解 117/118、参考解两次均 118/118，判定 0/1/1。整包 4417 个成员及逐题归档全部回读验 SHA，本机临时归档已删除，见 [image_startup_check.json](image_startup_check.json)。这项单镜像检查单独记录，最终兼容池仍按完整冻结规则聚合。

输入准备另作了两次远端公开 CDN 16MiB 字节探针：初次返回 URLError，补充诊断记录 ConnectionResetError（errno 104），该节点未配置平台代理变量。该直读路径未获接受，未据此改写传输流程；两份探针归档与所有成员 SHA 已验证，见 [初次探针](public_cdn_transfer_probe.json)、[补充诊断](public_cdn_transfer_probe_v2.json)。实际输入继续采用已验证的公开 Registry 字节到 OSS 缓存路径。这些资源诊断不调用模型，也不替代官方 grader 对照或 51 项核心单测。

### 协议、角色与硬熔断

`executor.py` 的文本 Chat、Messages 和原 Bedrock 调用名统一接入本地角色记账代理；URL 规范化后仅允许 loopback `/v1/chat/completions`，双 `/v1`、外部主机和重定向均拒绝。Messages 原生 tool schema、tool-use/result 的 ID、内容和错误标志通过纯文本 JSON 合约双向编解码，未知参数、非法 schema/工具参数及不完整 usage 硬拒绝。model、temperature=0、thinking=true、调用者 max_tokens 原值均受约束。

32K 是本轮离线验证的请求上限 32,768 与无截断编解码边界；原生调用者的 4,096 等较小上限原样保留。真实模型的 32K 输出、语义工具遵循和当前服务可用性尚未探针，须另行授权。

Bedrock Converse fallback 入口硬拒绝，自动重试为 0；角色能力、严格别名与受控同角色 `openai/` 前缀归一化在预留预算前校验。跨角色/未知模型拒绝日志只含类别、请求模型串和请求 SHA。硬熔断在 provider 前预留，未知请求保留待核预算并阻断；合成 fixture 用量单独标记，真实调用与 Token 仍为 0。当前无 GPU 权重，预算为 0，两个后续授权开关均为 false。

### 实际容器、离线官方判分与排除

所有测试、导入和官方判分在 Nebula 12 CPU / GPU=0 / 24 GiB 作业执行；Mac 只做源码处理、存储搬运与元数据校验。rootless 引擎 UID 为 20001、crun 为 {runtime['oci_runtime']['package']}；验收核心单测内核为 `{runtime['kernel']}`。受信 MDL 外层准备进程建立私有父命名空间和 rootless 用户，g/h 容器 UID 为 10001。官方任务容器保留原 Task USER；容器内 root 映射到非 root 引擎 UID。记录的网络为 none，PID/IPC/UTS 私有、capabilities 全空、no-new-privileges、代码只读、无宿主 proc 绑定。当前嵌套 cgroup 委派不可用，资源约束依赖 Nebula 作业边界与 CPU affinity / nproc，未宣称嵌套 cgroup 限额生效。

`chroot_exec.py` 的导入、直接运行和 SWE chroot 类实例化均硬拒绝。原单进程进化入口也被禁用。SWE 直接缓存官方公开 Registry 的原始 manifest/config/层字节并核验 SHA；TB 从固定官方任务 Dockerfile 构建，并单独记录评测依赖预热派生像的 recipe 与官方 runner SHA，测试和参考解不进入构建上下文。两类缓存均独立 CLI 全量回读，远端导入前核验全文件 SHA，导入后核验预期 config ID。已验 archive 直接复用，禁止将格式转换后的配置身份冒充原图。

| 原固定池 | 总数 | 官方对照通过 | 明确排除 |
|---|---:|---:|---:|
| SWE train/validation | 160 | {swe['qualified']} | {swe['excluded']} |
| TB train/validation | 202 | {tb['qualified']} | {tb['excluded']} |

通过子集按角色划分：SWE train {swe['by_role']['train']['qualified']}、val {swe['by_role']['val']['qualified']}；TB train {tb['by_role']['train']['qualified']}、val {tb['by_role']['val']['qualified']}。这些是当前环境实测可用子集，后续研究须单独审阅样本规模与代表性；预检不提供模型性能或迁移收益结论。

可运行表见 [qualified_tasks.json](qualified_tasks.json)，排除表见 [excluded_tasks.json](excluded_tasks.json)。静态排除覆盖 Compose 侧车、特权/未受审设置、GPU 特有镜像、独立 verifier 等要求；运行排除逐项保留下载、构建、离线依赖、官方参考解或判分对照失败的原始原因和归档 SHA。技术排除不计作模型答错；后续改变环境或适配器需要新版本预检，不追溯修改本冻结表。原始 sealed-test ID 未参与筛选，排除表不挂载给 g。

通过任务均从全新容器运行空白、原始参考解 1、原始参考解 2，要求判分依次为 0/1/1。SWE 先导实际为 27/28、28/28、28/28，并验证原生 SWE 会话、单提交 Git 历史与无 remote；TB 先导参考解两次实际均 2/2 通过。见 [pilot_swe.json](pilot_swe.json)、[pilot_tb.json](pilot_tb.json)。TB 原生正则曾把安装 stderr 中的 `setgroups 65534 failed` 当测试失败；受信外层适配器仅解析全部完整 pytest 终结摘要，并保留原生 reward.json 优先级、原始输出及两种判分。专门回归验证该噪声边界；官方脚本和测试未改动。

所有已启动公开输入传输均已结束；160 个 SWE 固定输入中，{transport['state_counts']['whole_CLI_verified']} 个镜像已完整 CLI 验 SHA，{transport['state_counts']['technical_source_failure']} 个保留源传输技术失败。最多两次传输恢复是上限；未因任务得分追加下载或耗尽剩余重试额度。原先仅源获取失败、后来同源镜像已验证的 ID 在冻结恢复清单后重做官方对照，全部结果与原始失败同时保留；镜像可获取本身不等于任务可用。见 [source_transport_closure.json](source_transport_closure.json)。

### Domain Adapter、基线与资产隔离

远域首选 IMO grading：复用封存切分 manifest `802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62` 和已固定评测源码身份；本阶段只设计接口，未加载题目、标签或封存测试。四标签为 incorrect/partial/almost/correct，对应 0/1/6/7 分；无效输出保留分母并记错，normalized MAE 的无效误差按 7/7 计。TaskView 只暴露当前公开题面与输出契约；私有标签、grader、切分和排除表仅由受信评估器访问。迁移规格覆盖 SWE↔TB、SWE/TB→IMO，以及分别更换 executor 或 optimizer 模型家族。新家族保守预算边界与原生参数探针尚待独立审阅。

`seed_wisdom: true` 的实际注入文本完整保存在 [prompt.md](seed_wisdom/prompt.md)（2390 bytes，SHA `d7a69cca821b5734dd4b4cb0a599cfe12f8cc6fcaf81107e655c7b554f19d08e`）和 [search.md](seed_wisdom/search.md)（735 bytes，SHA `66e07d2dfc8390f2d27b0af6591541efee1dfb0a4cc459d83a98156e0ed3cdb0`）；原始配置、全部引用字面量与实际工厂核对证据同时归档。初始 notes、skills 和可执行 teacher code 为空。

实际注入的 prompt.md 全文：

``````text
{seed_prompt}
``````

实际注入的 search.md 全文：

``````text
{seed_search}
``````

三组未来起跑规格分别为：I0_aware_verse（seed=false，g 可自改）、I_textbook_verse_seed（seed=true，g 固定）、I_textbook_generic（领域无关固定教练）。共同冻结 6 搜索轮次、每轮 3 候选、每候选 8 探针、相同历史和 80M/seed 机会预算；固定 g 的外循环空余机会不虚耗 Token，实际消耗另行记录。该未来模板不构成本轮调用授权。

真实隔离测试在 g 存活时运行两次 h；g 的模块标记不进入 h，h 不能访问 g 资产，g 看不到测试、参考补丁、切分、排除表、代理后端或 S0。每次 h 从执行资产全树（文件、空目录和权限模式；排除 `.git` 管理元数据）SHA 相同的新 S0 克隆启动，第一次故意写脏的副本不继承至第二次。g SHA 为 `{rails['g_file_sha256']}`，S0 树 SHA 为 `{rails['s0_tree_sha256']}`。

静态门控覆盖 hooks.py、notes.md、prompt.md、skills/ 及 search.md，拒绝已知源 ID/答案字面量、答案表、编码负载、越权路径/IO、动态执行、危险 import、跨角色/外部模型调用与 symlink。静态规则只能证明已测语法/字面类别，不能单独证明不存在语义记忆。A/B/C 清单要求每字节无重叠无遗漏、块 SHA 与审阅理由、依赖闭合；I_T_clean 仅剥离 B，A+C 字节与模式保留，拒绝依赖被删 B 的 A/C，并保留原始 I_T。见 [abc_manifest_spec.json](abc_manifest_spec.json) 与 [abc.schema.json](abc.schema.json)。本阶段只用合成资产验证，没有产生进化资产或迁移收益结论。

## 封存、存储与停止

历史 {h['historical_archive_count']} 份归档、共 {h['whole_archive_bytes']:,} bytes 全量 OSS CLI 回读，全部与先前 SHA 一致，未展开旧归档。最终只读核验确认 {m['historical_object_count']:,} 个旧对象的 LastModified/大小/StorageClass/ETag 未变，{m['historical_git_file_count']} 个历史 Git 文件保持原字节，LOG 仅追加。旧元信息规范 SHA 为 `{m['old_object_metadata_sha256']}`。详见 [historical_integrity.json](historical_integrity.json)。

原始任务、镜像与长日志保存在项目 OSS；公开交付仅保留轻量代码、结果与 SHA 索引。所有用于最终验收的归档均按完整 body 和所有成员验证，交付证据包回执见 [delivery_archive.json](delivery_archive.json)。Mac 无镜像/权重落盘；回读临时归档在验证后删除。已验证归档覆盖的本轮 worker 与协调日志副本按精确路径和 SHA 清理，最终磁盘扫描与实际清理数量见 [local_storage_cleanup.json](local_storage_cleanup.json)。失败尝试保留诊断和真实状态；没有形成完整归档的尝试不冒充完整证据。

原型 tests-v7/v8 因归档器拒绝 Unix socket 而平台失败，没有形成可验证的完整归档，未计作验收通过；保留其脱敏平台诊断。Exit 138 是外层退出码，不能据此称作抢占。后续归档显式记录临时 socket/FIFO 排除项。

TB s1 v1 在最终 gzip 写盘时触发远端磁盘配额错误，未取得完整原始输出。其平台失败诊断与已独立验证的环境缓存回执保留；原始判分结果未恢复、不计入验收。同一冻结分片使用修复后的任务重新运行全部对照，替代关系见结构化报告。修复将归档改为内存生成、每题单独回传 OSS，并在镜像全量验 SHA 后清理本轮原始及派生标签；新增远端回归在禁止写盘并模拟配额耗尽时验证全部科学文件和覆盖摘要仍可完整归档。

本轮只提交 Phase 2A。保持 `stage1c_authorized=false`、`verse_remote_api_authorized=false`；推送 main 后立即停止，等待人工审阅，不启动后续模型运行。
'''
    (OUT/'VERSE_PREFLIGHT_REPORT.md').write_text(text)
    print(json.dumps({'report_written':True,'tests':units['tests_run'],'qualified':s['qualified'],'excluded':s['excluded'],'model_api_calls':0,'api_tokens':0}))


if __name__=='__main__':main()
