"""Gate2/3 workloads: frozen slices, fresh S0 and one native two-level round."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import statistics
import time
from isolation import tree_manifest,audit_asset
from .coordinator import Coordinator
from .experiment_backend import Backend,TwoDomainBackend,metric_rows
from .scheduler import two_pipelines
from .schema_validation import validate_in_cpu
from .pid_isolation import overlapping_pairs
from .prompts import COMMON_SHA


def mean(values):return sum(values)/len(values) if values else None


def workspace(root,job):
    from remote_tests import offline
    root=Path(root);job=Path(job);job.mkdir(mode=0o755)
    shutil.copyfile(root/'engine-config.json',job/'engine-config.json')
    seed=job/'immutable-s0';seed.mkdir(mode=0o777);seed.chmod(0o777);engine=json.loads((root/'engine-config.json').read_text())
    os.chown(seed,engine['container_host_uid'],engine['container_host_gid'])
    program='from verse.workspace import HarnessWorkspace7;from verse.runtime.executor import BASE_PROMPT;HarnessWorkspace7("/s0").init_blank(BASE_PROMPT)'
    cp=offline(['-c',program],[(root,'/code','ro'),(seed,'/s0','rw')],env=['PYTHONPATH=/code/patched'],timeout=180)
    (job/'s0-init.stdout.txt').write_text(cp.stdout);(job/'s0-init.stderr.txt').write_text(cp.stderr)
    expected=json.loads((root/'frozen-s0-manifest.json').read_text())
    if cp.returncode or tree_manifest(seed)!=expected:raise PermissionError('Fresh native S0 byte/mode identity mismatch')
    assets=job/'g-assets';(assets/'teacher_code').mkdir(parents=True);(assets/'skills').mkdir()
    for name in ('prompt.md','search.md','notes.md','teacher_code/hooks.py'):(assets/name).write_text('')
    return seed,expected,assets,tree_manifest(assets)


def workload(root,private,broker,budget,state,status):
    root=Path(root);out=root/'output';stage=private['stage'];job=out/'real-job'
    seed,s0,g,g0=workspace(root,job)
    plan=json.loads((root/'swe_source_plan.json').read_text());slices=json.loads((root/'swe_slice_plan.json').read_text());imo_plan=json.loads((root/'imo_calibration_plan.json').read_text())
    backend=(TwoDomainBackend if stage=='2B-2' else Backend)(root,job,private,plan,budget)
    coordinator=Coordinator(job,broker,seed,s0,g,g0,backend,source_root=root,native_actor=root/'phase2b_rev8_resume/native_executor.py',schema_validator=lambda assets,manifest:validate_in_cpu(root,assets,manifest))
    summary={}
    try:
        if stage=='2B-2':
            swe_ids=slices['validation10_case_ids'];imo_ids=imo_plan['opaque_validation10_ids']
            assert len(swe_ids)==len(set(swe_ids))==len(imo_ids)==10 and set(imo_ids)<=set(backend.imo_ids)
            def pipeline(domain,ids):
                def execute(abort):
                    rows=[]
                    for i,item in enumerate(ids):
                        if abort.is_set():raise RuntimeError('Other domain failed; no new task or model request')
                        state.update(status='S0_calibration',domain=domain,completed_questions=i,total_questions=10,calibration_task_concurrency=2);status()
                        rows.append(coordinator.execute(domain,item))
                    return rows
                return execute
            observed=two_pipelines({'swe':pipeline('swe',swe_ids),'imo_grading':pipeline('imo_grading',imo_ids)},broker.halt_new_requests)
            swe=observed['swe'];imo=observed['imo_grading']
            swe_report={'n':10,**metric_rows(swe),'mean_turns':mean([x['turns'] for x in swe]),'mean_max_wire_messages_including_system':mean([x['max_wire_messages_including_system'] for x in swe]),
                 'mean_tokens':mean([x['confirmed_tokens'] for x in swe]),'max_tokens':max(x['confirmed_tokens'] for x in swe),'mean_wall_seconds':mean([x['wall_seconds'] for x in swe]),
                 'unknown_requests':sum(x['unknown_requests'] for x in swe),'cached_tokens':sum(x['cached_tokens'] for x in swe),'official_grading_infrastructure_faults':0,'firewall_violations':len(broker.rejections),
                 'all_new_fresh_S0':True,'source_role':'frozen Phase2A validation37','seed':42}
            (out/'s0_calibration_swe.private.json').write_text(json.dumps(swe_report,indent=2)+'\n')
            ids=imo_ids;answers={x['task_id']:x['agent_answer'] for x in imo}
            graded=backend.grade_imo(ids,answers)
            imo_report={**graded,'mean_calls':mean([x['calls'] for x in imo]),'max_calls':max(x['calls'] for x in imo),
                 'mean_tokens':mean([x['confirmed_tokens'] for x in imo]),'max_tokens':max(x['confirmed_tokens'] for x in imo),'mean_wall_seconds':mean([x['wall_seconds'] for x in imo]),
                 'unknown_requests':sum(x['unknown_requests'] for x in imo),'all_new_fresh_S0':True,'source_role':'imo_swap_validation','seed':42}
            (out/'s0_calibration_imo.private.json').write_text(json.dumps(imo_report,indent=2)+'\n')
            for rows,report in ((swe,swe_report),(imo,imo_report)):
                prompt=sum(x['prompt_tokens_reported'] for x in rows);cached=sum(x['cached_tokens'] for x in rows);missing=sum(x['cache_telemetry_missing_requests'] for x in rows)
                report.update(mean_calls=mean([x['calls'] for x in rows]),max_calls=max(x['calls'] for x in rows),cached_tokens=cached,prompt_tokens_reported=prompt,cache_telemetry_missing_requests=missing,input_cache_hit_rate_if_complete=cached/prompt if prompt and missing==0 and not any(x['unknown_requests'] for x in rows) else None,calibration_task_concurrency=2)
            for name,value in (('swe',swe_report),('imo',imo_report)):(out/('s0_calibration_'+name+'.private.json')).write_text(json.dumps(value,indent=2)+'\n')
            if not 0<sum(x['passed'] for x in swe)<10 or not 0<imo_report['exact_label_accuracy']<1 or imo_report['valid_label_rate']!=1:raise RuntimeError('Rev7 dual-domain headroom or valid-label criterion failed; preserve all20 observations without rerun')
            if broker.rejections or any(x['unknown_requests'] for x in swe+imo):raise RuntimeError('Role firewall or unknown usage fault')
            summary={'status':'passed','stage':stage,'swe':swe_report,'imo':imo_report,'official_graders_normal':True,'no_systemic_runtime_or_codec_fault':True}
        elif stage=='2B-3':
            initial=slices['initial_train3_case_ids'];val=slices['micro_validation3_case_ids'];assert len(initial)==len(val)==3 and not set(initial)&set(val)
            selected=[];attempts=[]
            for item in initial:
                state.update(status='micro_S0_training_baselines',completed_questions=len(attempts));status()
                row=coordinator.execute('swe',item);selected.append(item);attempts.append(row)
            # Only the preregistered all-correct trigger permits replacement.
            # Retain all attempts and charge every baseline toStage3.
            if all(x['passed'] for x in attempts):
                failures=[]
                for item in slices['fallback_order_case_ids']:
                    row=coordinator.execute('swe',item);attempts.append(row)
                    if not row['passed']:failures.append(item)
                    if len(failures)>=2:break
                if len(failures)<2:raise RuntimeError('Frozen fallback exhausted before two real S0 failures')
                selected=failures[:2]+[initial[0]]
            selection={'initial_train3':initial,'selected_train3':selected,'validation3':val,
                 'attempt_order':[x['task_id'] for x in attempts],'attempt_verdicts':[x['passed'] for x in attempts],
                 'fallback_triggered':all(x['passed'] for x in attempts[:3]),'selection_uses_only_training_S0_results':True}
            (out/'micro_selection.private.json').write_text(json.dumps(selection,indent=2)+'\n')
            baseline_val=[coordinator.execute('swe',x) for x in val]
            baseline_train=[next(r for r in attempts if r['task_id']==x) for x in selected]
            backend.history=[{'generation':0,'training_aggregate':metric_rows(baseline_train),'validation_aggregate':metric_rows(baseline_val)}]
            traces={x['task_id']:x['agent_trace'] for x in baseline_train if not x['passed']}
            prompts=json.loads((root/'micro_prompt_contracts.json').read_text())
            common=(root/'neutral_optimizer_contract.txt').read_bytes();assert hashlib.sha256(common).hexdigest()==COMMON_SHA
            state.update(status='single_inner_outer_round');status()
            result=coordinator.run_round(selected,val,common.decode()+prompts['inner_interface'],common.decode()+prompts['outer_interface'],traces)
            banned=list(selected)
            references=[]
            for item in selected:
                record=backend.records[item];instance=record.get('swe_instance',record);banned.append(instance['instance_id'])
                patch=instance.get('gold_patch') or instance.get('patch')
                if isinstance(patch,str) and len(patch)>16:references.append(patch)
            issues=audit_asset(g,banned_task_ids=banned,banned_answers=references)
            failed=bool(result['static_issues'] or issues or not result['outer_finished'] or result['g_diff_bytes']==0 or not result['abc_structural_passed'])
            # A legal empty update still receives the authorized zero-model
            # initialization dry run. Never load a rejected asset as g1.
            swaps=[]
            if not result['static_issues'] and not issues and result['abc_structural_passed']:
                state.update(status='dual_domain_concurrent_swap');status()
                swaps=[coordinator.swap_initialize(domain) for domain in ('swe','imo_grading')]
            if failed:
                result.update(strong_training_literal_audit_issues=issues,status='failed',no_rerun=True)
                (out/'smoke_round_summary.private.json').write_text(json.dumps(result,indent=2)+'\n')
                summary={'status':'failed','stage':stage,'round':result,'swaps':swaps,'one_attempt_only':True}
                (out/'stage_program_summary.private.json').write_text(json.dumps(summary,indent=2)+'\n')
                raise RuntimeError('One outer update is empty, unfinished or rejected; no repair/rerun')
            summary={'status':'passed','stage':stage,'round':result,'swaps':swaps,'g_tree_sha256':tree_manifest(g)['tree_sha256'],'seed_wisdom':False,
                     'initial_g_all_empty':all(r['sha256']==hashlib.sha256(b'').hexdigest() for r in g0['files'].values()),'initial_g_tree':g0,'selected_train_tasks':3,'selected_validation_tasks':3,
                     'all_baselines_charged_to_stage3':True,'literal_reference_gate_passed':True}
            shutil.copyfile(job/'smoke_g.diff',out/'smoke_g.diff')
            shutil.copyfile(job/'smoke_abc_dryrun.private.json',out/'smoke_abc_dryrun.private.json')
        else:raise PermissionError('Only2B2/2B3 workloads')
        pairs=overlapping_pairs(coordinator.records,coordinator.host_pid_namespace)
        summary.update(PID_private_and_concurrent_isolation_passed=True,roles=len(coordinator.records),actual_overlapping_g_h_pairs=len(pairs),
                       s0_tree_sha256=s0['tree_sha256'],firewall_model_rejections=broker.rejections)
        (out/'stage_program_summary.private.json').write_text(json.dumps(summary,indent=2)+'\n')
        return summary
    finally:
        try:
            coordinator.close();backend.close()
        finally:
            if stage=='2B-3':
                from .export_g import export
                export(g,g0,out/'smoke_g.diff')
        (out/'actual_role_lifetimes.private.json').write_text(json.dumps(coordinator.records,indent=2)+'\n')
        (out/'task_image_cache_receipts.json').write_text(json.dumps(backend.image.receipts,indent=2)+'\n')
        telemetry=[{k:v for k,v in row.items() if k not in ('agent_trace','agent_patch','agent_answer')} for row in backend.executions]
        (out/'episode_telemetry.private.json').write_text(json.dumps(telemetry,indent=2)+'\n')
        (out/'all_task_episode_receipts.private.json').write_text(json.dumps(backend.executions,ensure_ascii=False,indent=2)+'\n')
