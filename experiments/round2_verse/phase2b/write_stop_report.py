"""Source/receipt-only diagnostic report. Never run a test or instantiate a model."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b';PUBLIC=ROOT/'results/round2_verse/phase2b_smoke'


def read(path):return json.loads(Path(path).read_text())


def main():
    stop=read(WORK/'STOP_LOSS.json')
    if stop['failed_gate']!='2B-0' or stop['new_experiment_or_test_run_authorized'] is not False:raise PermissionError('Original stop-loss receipt required')
    legacy=WORK/'verse-phase2b-zero-regression-20261213-v1';new=WORK/'verse-phase2b-zero-architecture-20261213-v1'
    original=read(legacy/'verified_metadata/unit_tests.json');current=read(new/'verified_metadata/unit_tests_2b.new.json')
    oldproof=read(legacy/'cli_verified_receipt.json');newproof=read(new/'cli_verified_receipt.json')
    for proof in (oldproof,newproof):
        if not proof['oss_cli_full_readback_verified'] or not proof['all_member_sha256_verified']:raise PermissionError('Full original evidence verification required')
    if original['tests_run']!=51 or original['passed'] is not True or current['passed'] is not False or current['errors']!=1:
        raise ValueError('Preserve observed acceptance, never tune or relabel')
    PUBLIC.mkdir(parents=True,exist_ok=True)
    def emit(name,value):(PUBLIC/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    units={'schema':'verse-phase2b-unit-evidence/v1','passed':False,
           'legacy_phase2a_51':{**original,'archive_sha256':oldproof['sha256']},
           'new_contracts':{**current,'planned_individual_tests':21,'individual_tests_executed':12,
                            'individual_tests_passed':12,'test_group_setup_errors':1,'archive_sha256':newproof['sha256']},
           'imo_nine_contracts':[{'index':i,'status':'not_run','reason':'IMO class setup PermissionError before first test'} for i in range(1,10)],
           'dual_rail_fixture_cycle':{'status':'not_run','reason':'Stopped immediately after new unit suite failure'},
           'real_model_api_calls':0,'real_api_tokens':0,'failed_run_source_unchanged_and_not_rerun':True}
    emit('unit_tests_2b.json',units)
    failure={'error_type':'PermissionError','operation':'IMOGradingAdapter.load_partition / IMONineContracts.setUpClass',
             'sanitized_error':"[Errno 13] Permission denied: '/output/imo-inputs/train.csv'",
             'root_cause':'Private CSV ownership set to engine UID20001; CPU image USER10001 maps to a different host UID.',
             'evidence_basis':['original private unittest traceback','frozen test_worker.py os.chown(engine_uid)',
                               'frozen Dockerfile.offline USER10001:10001','actual rootless setup UID maps'],
             'model_behavior_observation':False,'runtime_fix_applied':False,'acceptance_rerun':False}
    history_file=WORK/'historical_archive_audit.json';meta_file=WORK/'historical_metadata_audit.json'
    history=read(history_file) if history_file.exists() else None;metadata=read(meta_file) if meta_file.exists() else None
    history_ok=bool(history and metadata and history.get('all_prior_sha256_match') and metadata.get('all_old_object_metadata_unchanged'))
    criteria={'legacy_51_regression':True,'role_message_caps':True,'fixed_g_hygiene':True,
              'imo_nine_contracts':False,'dual_rail_fixture_cycle':False,'synthetic_budget_fuse':True,
              's0_integrity_pre_call':False,'extended_SWE_complete':False,'historical_integrity':history_ok}
    config_path=ROOT/'experiments/round2_verse/phase2b/config.json';config=read(config_path)
    acceptance={'schema':'verse-phase2b-acceptance/v1','status':'failed','failed_gate':'2B-0','stop_loss_executed':True,
                'phase2a_human_acceptance':'a90efa6 accepted and permanently sealed',
                'baseline_commit':'d8551e91946ae6cd19aa1c4d9bdb0e85c6bc3a2c',
                'config_sha256':hashlib.sha256(config_path.read_bytes()).hexdigest(),
                'substage_status':{'2B-0':'failed','2B-1':'not_started','2B-2':'not_started','2B-3':'not_started'},
                'criteria':criteria,'failure':failure,'legacy_tests_passed':51,'new_base_tests_passed':12,
                'new_suite_setup_errors':1,'imo_contracts_executed':0,'imo_contracts_passed':0,
                'model_api_calls':0,'api_tokens':0,'production_ledger_created':False,'model_API_key_read':False,
                'phase2c_started':False,'stage1c_started':False,'sealed_test_model_evaluations':0,
                'original_archives':[{'sha256':p['sha256'],'bytes':p['bytes'],'members':p['members'],
                                     'full_OSS_CLI_and_all_members_verified':True} for p in (oldproof,newproof)],
                'further_experiment_requires_new_explicit_human_review':True}
    emit('phase2b_acceptance.json',acceptance)
    private_pool=read(WORK/'extended_pool_source.json')
    extended={'schema':'verse-phase2b-extended-compat/v1','status':'stopped_before_official_controls',
              'fixed_scope':{'ID':110,'OOD_before_official_invalid_filter':111,'OOD_official_invalid_removed':4,'OOD_after_filter':107,'total':217},
              'private_scope_sha256':hashlib.sha256((WORK/'extended_pool_source.json').read_bytes()).hexdigest(),
              'qualified_count':None,'excluded_count':None,'official_controls_executed':0,'unexecuted_count':217,
              'OOD_pinned_metadata_language_counts':{'Go':21,'Java':17,'Python':20,'Rust':25,'TypeScript':24},
              'ID_declared_language':'Python','ID_record_level_language_verification':'not_run',
              'language_qualification_counts':{language:{'qualified':None,'excluded':None,'status':'not_run'} for language in ('Go','Java','Python','Rust','TypeScript')},
              'no_compatibility_exclusion_claims_from_interrupted_prefetch':True,
              'source_preparation':{'ID_official_Parquet_full_CLI_SHA_verified':True,
                 'OOD_official_API_host_blocked_HTTP403':True,'OOD_version_resolution_completed':False,
                 'prefetch_stopped_on_acceptance_failure':True},
              'TB16':'appendix diagnostics only; excluded from main swap matrix',
              'model_api_calls':0,'api_tokens':0,'public_task_IDs_bodies_patches_tests':False}
    emit('swe_extended_compat.json',extended)
    models=['qwen4-max','qwen3.6-plus-2026-04-02','deepseek-v4-pro','glm-5','MiniMax-M2.5']
    emit('provider_probes.json',{'status':'not_run','blocked_by':'failed Gate2B-0','model_API_key_read':False,
                                'models':[{'model':model,'status':'not_probed','calls':0} for model in models]})
    emit('request_bound_recommendations.json',{'status':'not_available','reason':'No real probes authorized after Gate2B-0 failure',
         'recommendations':{model:None for model in models},'all_real_provider_construction_gated_off':True,
         'candidate_families_formal_evolution':'fail_closed'})
    for domain in ('swe','imo'):
        emit('s0_calibration_'+domain+'.json',{'status':'not_run','reason':'Gate2B-0 failed; 2B-2 not started',
             'sampled_tasks':0,'model_api_calls':0,'metrics':None})
    emit('smoke_round_summary.json',{'status':'not_run','reason':'Gate2B-0 failed; 2B-3 not started','rounds':0,
         'candidate_h1':None,'g1':None,'outer_update_attempts':0,'empty_diff_is_delivery_placeholder_only':True,
         'cannot_infer_meta_asset_production_success_or_failure':True})
    (PUBLIC/'smoke_g.diff').write_bytes(b'')
    emit('smoke_abc_dryrun.json',{'status':'not_run_on_real_g1','g1':None,'semantic_approval':False,
         'synthetic_static_structure_unit_passed':True,'not_evidence_of_outer_loop_success':True})
    emit('smoke_dual_rail_swap_check.json',{'status':'not_run','reason':'New coordinator fixture never started after unit failure',
         'legacy_Phase2A_dual_rail_regression_passed':True,'actual_Phase2B_target_switches':0})
    emit('token_summary.json',{'schema':'verse-phase2b-token-summary/v1','hard_limit':20000000,
         'substage_hard_caps':config['substage_token_caps'],'model_api_calls':0,'confirmed_tokens':0,
         'retained_unknown_reservations':0,'confirmed_plus_retained_reservations':0,'real_unknown_requests':0,
         'by_substage':{stage:{'calls':0,'tokens':0} for stage in ('2B-0','2B-1','2B-2','2B-3')},
         'by_role':{role:{'calls':0,'tokens':0} for role in ('executor','optimizer','outer_meta','provider_probe')},
         'by_model':{model:{'calls':0,'tokens':0,'cached_tokens':0} for model in models},
         'production_ledger_created':False,'historical_ledgers_unchanged':True,
         'negative_test_synthetic_usage_excluded_from_real_usage':True,'automatic_provider_retries':0,'Bedrock_fallbacks':0})
    emit('phase2c_budget_projection.json',{'status':'not_estimable','reason':'2B-2/2B-3 never ran; no measured real per-task/per-role costs',
         'six_round_token_projection':None,'swap_matrix_token_projection':None,'concurrency_wall_time_recommendation':None,
         'phase2c_authorized':False,'phase2c_started':False})
    emit('historical_integrity.json',{'status':'passed' if history_ok else 'pending_mandatory_storage_audit',
         'archive_audit':history,'metadata_and_git_audit':metadata,'original_files_immutable_except_append_LOG':True})
    history_line=(f"历史全量回读 {history['historical_archive_count']}/878 个对象、{history['whole_archive_bytes']:,} 字节，原 SHA 全部一致；旧 OSS 元信息与基线 Git 文件校验通过。"
                  if history_ok else '历史 878 个对象全量 SHA 审计仍在进行；完成前不声称历史验收通过。')
    text=f'''# Phase 2B 验收简报：2B-0 失败止损

本阶段未通过验收，按指导书在 2B-0 立即止损。真实 API 调用 **0**、真实 Token **0 / 20,000,000**；未读取模型密钥，未启动 2B-1/2B-2/2B-3、Phase 2C 或 Stage 1C，未进行任何封存集模型评测。

| 项目 | 实际结果 |
| --- | --- |
| 原 Phase 2A 回归 | 星云重验 51/51 通过，原双轨隔离回归通过 |
| 新增基础契约 | 12/12 通过；覆盖 66 轮工具消息、220/140/80 消息边界、32K 上限、500 合成 Token 熔断、并发预留、未知预留保留、角色拒绝、提示净化及结构审计 |
| IMO 9 项契约 | 组初始化 PermissionError，0/9 执行，不能计作通过 |
| 新编排器完整双轨合成循环 | 未启动，代码仅完成源码准备与 AST 检查 |
| SWE 扩展池 | 固定范围 217，官方 0/1/1 对照执行 0；合格/排除均未知 |
| TB-16 | 降级为附录小样本诊断，移出主交换矩阵 |
| 多家族探针、双域标定、真实单轮微冒烟 | 全部未启动；无可据以推算 Phase 2C 的实测成本 |

失败发生在私有 IMO CSV 读取之前：文件以 0600 恢复后归属设为引擎 UID 20001，而离线 CPU 镜像默认运行容器 UID 10001，其宿主映射 UID 不同，导致受信验收进程没有读取权限。这是运行时权限缺陷，不能解释为模型或领域能力结果。失败源码和原始回执完整保留，未修复、未重跑；私有停止回执继续禁止新建仓、提交及模型访问。

所有实验均在星云 12 CPU / 24 GiB / GPU=0 边界内执行。失败后停止了 4 个预取父进程及其 16 个在途子进程；32 个已启动意图均保留止损注记。停止导致的传输错误不计作兼容性排除。ID 池官方 Parquet 已在 OSS 完整验 SHA，但没有执行扩展池判分；OOD 官方 API 另有云壳域名拦截，未改用其他路径绕过。

失败归档 SHA：`{newproof['sha256']}`（{newproof['bytes']:,} 字节、{newproof['members']} 成员）；原 51 项回归归档 SHA：`{oldproof['sha256']}`（{oldproof['members']} 成员）。两者均已 OSS CLI 全量回读、逐成员验 SHA，并删除本机 tar 副本。

{history_line}

详见 [逐项验收](phase2b_acceptance.json)、[完整单测记录](unit_tests_2b.json)、[扩展池状态](swe_extended_compat.json)、[Token 账本摘要](token_summary.json)、[历史完整性](historical_integrity.json)、[交付归档](delivery_archive.json) 与 [本地清理](local_storage_cleanup.json)。`smoke_g.diff` 是零字节未执行占位，不能据此声称外循环产出了空 g。公共产物无题目正文、学生答案、参考补丁、原始测试 ID 或模型长输出。

Phase 2A（a90efa6）按本轮指导书正式人工验收并永久封存。Phase 2B 推送 main 并核对 SHA 后停止全部后台进程，等待人工审阅；任何后续试验均需新的明确放行。
'''
    (PUBLIC/'PHASE2B_SMOKE_REPORT.md').write_text(text)
    print(json.dumps({'status':'failed','real_api_calls':0,'real_tokens':0,'new_base_tests_passed':12,'IMO_contracts_executed':0,'history_audit_complete':history_ok}))


if __name__=='__main__':main()
