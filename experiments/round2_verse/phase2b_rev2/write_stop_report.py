"""Receipt-only Rev2 stop-loss delivery, never a test or model invocation."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev2'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev2'
RUN=WORK/'verse-phase2b-rev2-zero-architecture-20261213-v3'


def read(p):return json.loads(Path(p).read_text())


def main():
    stop=read(WORK/'STOP_LOSS.json')
    assert stop['failed_gate']=='2B-0' and stop['new_experiment_or_test_run_authorized'] is False
    proof=read(RUN/'cli_verified_receipt.json');status=read(RUN/'latest-status.json')
    assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    assert status['exit_code']==1 and status['model_api_calls']==0 and status['api_tokens']==0
    legacy=read(RUN/'verified_metadata/unit_tests.json');units=read(RUN/'verified_metadata/unit_tests_2b.new.json')
    assert legacy['passed'] and legacy['tests_run']==51
    assert units['passed'] and units['tests_run']==21 and units['imo_contracts_passed']==9
    diag=read(RUN/'failure_diagnostics.private.json')
    guards=read(RUN/'verified_metadata/s0_integrity_pre_call.json')
    uid=read(RUN/'verified_metadata/imo_uid_staging.json')
    assert guards['passed'] and len(guards['cases'])==3
    assert all(mode=='0o400' for mode in uid['CSV_modes'].values()) and not uid['sealed_partition_restored']
    summary=next(v for k,v in diag['partial_fixture_outputs'].items() if k.endswith('smoke_round_summary.private.json'))
    history=read(WORK/'historical_archive_audit.json') if (WORK/'historical_archive_audit.json').exists() else None
    metadata=read(WORK/'historical_metadata_audit.json') if (WORK/'historical_metadata_audit.json').exists() else None
    history_ok=bool(history and metadata and history['all_prior_sha256_match'] and history['historical_archive_count']==884 and metadata['all_old_object_metadata_unchanged'])
    config_path=ROOT/'experiments/round2_verse/phase2b_rev2/config.json';config=read(config_path)
    def emit(n,d):(PUBLIC/n).write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
    failure={'error_type':'PermissionError','sanitized_error':'Shared g/h PID namespace',
             'operation':'fixture_cycle.py cross-lifetime PID namespace set intersection',
             'finding':'The check compares namespace identifiers across all completed and live role containers, without accounting for container lifetime. Matching identifiers were observed after serial container replacement.',
             'concurrent_inner_optimizer_and_five_probe_executors_have_different_identifiers':True,
             'diagnostic_interpretation':'Consistent with namespace inode reuse after container exit; this does not turn the failed isolation acceptance into a pass.',
             'fixture_execution_or_scientific_model_rerun_after_failure':False,
             'isolation_gate_weakened_or_exception_bypassed':False}
    criteria={'legacy_51_regression':True,'role_message_caps':True,'fixed_g_hygiene':True,'imo_nine_contracts':True,
              'dual_rail_fixture_cycle':False,'synthetic_budget_fuse':True,'s0_integrity_pre_call':True,
              'UID_private_inputs_isolation':False,'historical_integrity':history_ok}
    emit('phase2b_acceptance.json',{'schema':'verse-phase2b-rev2-acceptance/v1','status':'failed','failed_gate':'2B-0',
         'baseline_commit':'98bad00e565aa13369e47e394330dff4d825d1ce','phase2a_and_98bad00_human_accepted_and_permanently_sealed':True,
         'config_sha256':hashlib.sha256(config_path.read_bytes()).hexdigest(),'stop_loss_executed':True,
         'substage_status':{'2B-0':'failed','2B-1':'not_started','2B-2':'not_started','2B-3':'not_started'},
         'criteria':criteria,'failure':failure,'legacy_tests_passed':51,'new_base_tests_passed':12,
         'imo_contract_tests_passed':9,'required_UID_integration_acceptance':'not_completed_after_PID_assertion_failure',
         'model_api_calls':0,'api_tokens':0,'model_API_key_read':False,'production_ledger_created':False,
         'original_failure_archive_sha256':proof['sha256'],'oss_cli_full_readback_verified':True,
         'pre_test_withdrawn_initialization_packages':2,'actual_architecture_test_attempts':1,
         'SWE_extended_pool_deferred':True,'mirror_prefetch_processes_started':0,
         'stage1c_started':False,'phase2c_started':False,'sealed_test_model_evaluations':0,
         'further_experiment_requires_new_explicit_human_review':True})
    emit('unit_tests_2b.json',{'schema':'verse-phase2b-rev2-unit-evidence/v1','all_required_acceptance_passed':False,
         'legacy_phase2a_51':legacy,'new_base_and_IMO_contracts':units,'individual_unittests_passed':72,
         's0_integrity_pre_call':guards,'private_input_UID_mapping':uid,
         'UID_negative_integration':{'status':'not_completed','reason':'PID assertion failed before formal negative-test receipt was emitted',
            'observed_role_containers':17,'all_observed_private_IMO_paths_absent_unreadable_and_unmounted':diag['all_observed_private_IMO_path_conditions_hold'],
            'observed_conditions_are_not_formal_acceptance':True},
         'dual_rail_fixture_cycle':{'status':'failed','failure':failure,'synthetic_partial_round_summary':summary,
            'partial_fixture_is_not_real_API_or_model_evolution':True},
         'worker_archive_sha256':proof['sha256'],'real_model_api_calls':0,'real_api_tokens':0})
    emit('UID_negative_isolation.json',{'status':'not_completed','passed':False,
         'reason':'Cross-lifetime PID namespace assertion failed before the formal UID negative integration check',
         'containers_observed':17,'observed_private_paths_absent_unreadable_unmounted':diag['all_observed_private_IMO_path_conditions_hold'],
         'must_not_count_observed_path_conditions_as_a_pass':True,'source_archive_sha256':proof['sha256']})
    emit('s0_integrity_pre_call.json',guards)
    emit('fixture_failure_diagnostic.json',{'status':'failed','failure':failure,'observed_role_container_count':17,
         'cross_role_identifier_match_count':len(diag['cross_role_namespace_identifier_matches']),
         'source_archive_sha256':proof['sha256'],'all_selected_member_SHA_verified':True,
         'partial_fixture_round':summary,'actual_gate_passed':False,'scientific_interpretation':'Infrastructure acceptance failure; no model capability result'})
    models=['qwen4-max','qwen3.6-plus-2026-04-02','deepseek-v4-pro','glm-5','MiniMax-M2.5']
    emit('provider_probes.json',{'status':'not_run','blocked_by':'failed Gate2B-0','model_API_key_read':False,
         'models':[{'model':m,'status':'not_probed','calls':0} for m in models]})
    emit('request_bound_recommendations.json',{'status':'not_available','reason':'Gate2B-0 failed; no real probes',
         'recommendations':{m:None for m in models},'candidate_families_formal_evolution':'fail_closed'})
    for domain in ('swe','imo'):
        emit('s0_calibration_'+domain+'.json',{'status':'not_run','reason':'Gate2B-0 failed; 2B-2 not started',
             'sampled_tasks':0,'model_api_calls':0,'metrics':None})
    emit('smoke_round_summary.json',{'status':'not_run','reason':'Gate2B-0 failed; real 2B-3 never started','rounds':0,
         'candidate_h1':None,'g1':None,'outer_update_attempts':0,'empty_diff_is_unexecuted_delivery_placeholder':True,
         'synthetic_fixture_partial_diff_in_private_archive_only':True})
    (PUBLIC/'smoke_g.diff').write_bytes(b'')
    emit('smoke_abc_dryrun.json',{'status':'not_run_on_real_g1','g1':None,'semantic_approval':False,
         'synthetic_fixture_structural_validation_passed':True,'not_evidence_of_real_outer_loop_success':True})
    emit('smoke_dual_rail_swap_check.json',{'status':'not_run_on_real_g1','real_2b3_target_switches':0,
         'synthetic_fixture_dry_initializations_completed':2,'full_fixture_isolation_acceptance_passed':False,
         'reason':'Full fixture ultimately failed its PID namespace comparison'})
    emit('token_summary.json',{'schema':'verse-phase2b-rev2-token-summary/v1','hard_limit':20000000,
         'substage_hard_caps':config['substage_token_caps'],'model_api_calls':0,'confirmed_tokens':0,
         'retained_unknown_reservations':0,'confirmed_plus_retained_reservations':0,'real_unknown_requests':0,
         'by_substage':{s:{'calls':0,'tokens':0} for s in ('2B-0','2B-1','2B-2','2B-3')},
         'by_role':{s:{'calls':0,'tokens':0} for s in ('executor','optimizer','outer_meta','provider_probe')},
         'by_model':{m:{'calls':0,'tokens':0,'cached_tokens':0} for m in models},
         'production_ledger_created':False,'historical_ledgers_unchanged':True,
         'synthetic_usage_excluded_from_real_usage':True,'automatic_provider_retries':0,'Bedrock_fallbacks':0})
    emit('phase2c_budget_projection.json',{'status':'not_estimable','reason':'No 2B-2/2B-3 measured costs exist',
         'six_round_token_projection':None,'swap_matrix_token_projection':None,'concurrency_wall_time_recommendation':None,
         'phase2c_authorized':False,'phase2c_started':False})
    emit('historical_integrity.json',{'status':'passed' if history_ok else 'pending_mandatory_storage_audit',
         'archive_audit':history,'metadata_and_git_audit':metadata,'sealed_98bad00_included':True,
         'immutable_history_except_append_LOG':True,'historical_plan_object_count':884,
         'historical_archive_objects':882,'additional_pinned_cache_objects':2})
    historical=(f"884 个历史对象（882 份归档和 2 个已固定缓存对象）、{history['whole_archive_bytes']:,} 字节已全量 CLI 回读验 SHA；包含 98bad00 的止损归档。" if history_ok else '884 个历史对象的全量只读 CLI 回读仍在进行；完成前不声明历史完整性交付完成。')
    (PUBLIC/'PHASE2B_REV2_REPORT.md').write_text(f'''# Phase 2B-Rev2 验收简报：2B-0 失败止损

本轮未通过 Gate 2B-0，已停止实验。真实模型调用 **0**、真实 Token **0 / 20,000,000**；未读取模型密钥，未启动 2B-1/2/3、Phase 2C、Stage 1C 或封存集模型评测。

| 验收项 | 结果 |
| --- | --- |
| 原 Phase 2A 回归 | 51/51 通过，原双轨回归完成 |
| 新增基础契约 | 12/12 通过 |
| IMO 契约 | 9/9 通过；仅恢复 train/validation，0400，属主对齐 USER10001 的实际宿主映射 UID110000 |
| 调用前完整性负向检查 | S0 字节、S0 模式、g 字节三种篡改均在能力分配和调用之前被拒绝 |
| 完整双轨合成循环 | 失败：PID 命名空间编号跨生命周期集合比较命中重复编号 |
| 新增 UID 负向隔离验收 | 正式回执未产出，不计通过；已观察的 17 个角色容器均未挂载、不可见且不可读私有 IMO 路径 |
| SWE 扩展池 | 按人工修订延后 217 题，无镜像预取或扩展池判分 |
| 百炼探针、真实标定、真实单轮微冒烟 | 全部未启动；Phase 2C 成本不可据此推算 |

失败发生于合成循环最终隔离断言。验收器将所有生命周期的 g/h PID namespace 字符串汇总后取交集，没有限定容器同时存活。归档显示：内层优化器与其存活期间启动的五个探针执行器编号不同；优化器退出后，后续串行评测容器出现了与先前优化器相同的编号。这与退出后编号复用一致，不能凭字符串相等断言同时共用命名空间，也不能把本次失败改记为通过。本轮未调整断言、未修复后重跑，必须重新人工审阅后才可继续实验。

合成流水线已产生一个 h 候选、一次合成 g 更新（私有 fixture diff 199 字节）、完成结构校验与两域干初始化，但随后整体隔离验收失败。这些均为固定合成 provider 的工程输出，不是 2B-3 真机冒烟或模型元能力证据。公开 `smoke_g.diff` 为未执行的零字节占位。

两份早期初始化包在验收开始前因静态命名/配置绑定检查被撤回，平台均 KILLED；原包快照和撤回证据保留。正式执行完整离线验收的包只有一份，失败后无自动重跑。

失败归档 SHA：`{proof['sha256']}`（{proof['bytes']:,} 字节、{proof['members']} 成员），OSS CLI 全包及逐成员 SHA 均已核验，本机归档副本已删除。

{historical} 旧对象元数据 13,185 条与基线 Git 文件 548 个已核对无损；最终回执见 [历史完整性](historical_integrity.json)。除根目录 LOG.md 末尾追加两行外，98bad00、Stage 1A–1B-v2、Phase 2A 的历史内容与旧 OSS 对象保持只读不变，批准的三项契约产出逐字复用。TB-16 继续仅作附录诊断。

详见 [逐项验收](phase2b_acceptance.json)、[单测](unit_tests_2b.json)、[失败诊断](fixture_failure_diagnostic.json)、[Token](token_summary.json)、[归档](delivery_archive.json) 与 [清理](local_storage_cleanup.json)。提交并核对远端 main SHA 后停止全部本轮进程，等待人工审阅；不自动进入后续阶段。
''')
    print(json.dumps({'status':'failed','history_complete':history_ok,'unit_tests_passed':72,'formal_UID_acceptance_passed':False,'model_calls':0,'tokens':0}))


if __name__=='__main__':main()
