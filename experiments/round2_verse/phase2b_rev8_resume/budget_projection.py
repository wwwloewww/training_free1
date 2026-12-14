"""Storage-only cost projection; never invent an unregistered Phase2C matrix."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def verified(run,name):
    p=run/'verified_metadata'/name
    if not p.exists():return None
    proof=json.loads((run/'cli_verified_receipt.json').read_text())
    index=json.loads((run/'verified_archive_member_sha256.json').read_text())
    data=p.read_bytes()
    assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    assert index['output/'+name]=={'type':'file','bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    return json.loads(data)


def stats(events):
    prompt=sum(e.get('usage',{}).get('prompt_tokens',0) for e in events)
    cached=sum((e.get('usage',{}).get('prompt_tokens_details') or {}).get('cached_tokens',0) or 0 for e in events)
    missing=sum('cached_tokens' not in (e.get('usage',{}).get('prompt_tokens_details') or {}) for e in events)
    unknown=sum(e['state'] in ('unknown','pending') for e in events)
    return {'calls':len(events),'confirmed_tokens':sum(e['used'] or 0 for e in events),
        'charged_tokens':sum(e['used'] if e['state'] in ('settled','bound_violation') else e['reserved'] for e in events),
        'unknown_requests':unknown,'prompt_tokens_reported':prompt,'cached_tokens_reported':cached,
        'cache_telemetry_missing_requests':missing,'cache_hit_rate_if_complete':cached/prompt if prompt and not missing and not unknown else None}


def main(acceptance_override=None):
    acceptance=acceptance_override or json.loads((PUBLIC/'phase2b_acceptance.json').read_text())
    assert acceptance['status'] in ('passed','failed')
    runs={}
    for run in WORK.glob('verse-phase2b-rev8-resume-*'):
        if not (run/'task.json').exists():continue
        stage=json.loads((run/'plan.json').read_text()).get('stage','2B-0');runs[stage]=run
    observed={}
    for stage in ('2B-2','2B-3'):
        if stage not in runs:continue
        run=runs[stage];ledger=verified(run,'ledger_export.json');summary=verified(run,'worker_summary.json')
        if not ledger:continue
        events=[e for e in ledger['events'] if e['stage']==stage]
        rows=verified(run,'episode_telemetry.private.json')
        if rows is None:rows=(verified(run,'episode_telemetry-swe.private.json') or [])+(verified(run,'episode_telemetry-imo.private.json') or [])
        domains={}
        for domain in ('swe','imo_grading'):
            selected=[r for r in rows if r['domain']==domain];ids={r['episode_id'] for r in selected}
            costs=stats([e for e in events if e.get('episode_id') in ids])
            costs.update(attempted_episodes=len(selected),completed_without_error=sum(bool(r.get('completed')) and not r.get('error_type') for r in selected),
                mean_tokens_per_attempt=costs['confirmed_tokens']/len(selected) if selected else None,
                mean_wall_seconds_per_attempt=sum(r['wall_seconds'] for r in selected)/len(selected) if selected else None)
            domains[domain]=costs
        observed[stage]={'total':stats(events),'by_role':{role:stats([e for e in events if e['role']==role]) for role in ('executor','optimizer','outer_meta')},
            'by_domain':domains,'worker_wall_seconds':summary['finished_unix']-summary['started_unix'] if summary else None,
            'archive_sha256':json.loads((run/'cli_verified_receipt.json').read_text())['sha256']}
    complete=acceptance['status']=='passed' and all(acceptance['substage_status'].get(s)=='passed' for s in ('2B-2','2B-3'))
    projections=None
    if complete:
        # Measured baseline setup and the single evolutionary round are kept
        # separate. Coach events have no task episode tag; h episodes are all
        # tagged. The one observed micro workload is the only frozen sample.
        run=runs['2B-3'];events=[e for e in verified(run,'ledger_export.json')['events'] if e['stage']=='2B-3']
        lifetimes=verified(run,'actual_role_lifetimes.private.json');start=min(r['started_monotonic_ns'] for r in lifetimes if r['role']=='optimizer')
        end=max(r['exited_monotonic_ns'] for r in lifetimes if r['role']=='outer_meta')
        # Ledger metadata has provider wall timestamps, not monotonic role
        # timestamps. Use host evaluation_number to select the baseline count.
        rows=verified(run,'episode_telemetry.private.json');selection=verified(run,'micro_selection.private.json')
        baseline_count=len(selection['attempt_order'])+3
        baseline_ids={r['episode_id'] for r in rows[:baseline_count]}
        round_events=[e for e in events if e.get('episode_id') not in baseline_ids]
        round_stats=stats(round_events);baseline_stats=stats([e for e in events if e.get('episode_id') in baseline_ids])
        roles={role:stats([e for e in round_events if e['role']==role]) for role in ('executor','optimizer','outer_meta')}
        wall=(end-start)/1e9
        projections={'scope':'conditional repetition of the measured 3-train/3-validation I0 micro workload; not a full-size matrix estimate',
            'one_time_training_and_validation_baselines':baseline_stats,'observed_single_round':round_stats,'observed_round_by_role':roles,'observed_round_wall_seconds':wall,
            'six_round_same_micro_shape':{'assumed_constant_cost_per_round':True,'baseline_once_plus_rounds':6,
                'confirmed_token_estimate':baseline_stats['confirmed_tokens']+6*round_stats['confirmed_tokens'],
                'rounds_only_wall_seconds_serial':6*wall,'population_and_probe_counts_assumed_equal_to_observed_micro':True},
            'three_seeds_same_I0_micro_shape':{'confirmed_token_estimate':3*(baseline_stats['confirmed_tokens']+6*round_stats['confirmed_tokens']),
                'parallel_wall_seconds_lower_bound_excluding_setup_and_rate_limits':6*wall,'simultaneous_provider_requests_must_still_be_bounded':True},
            'uncertainty':'One round and tiny task slices do not establish later-round cost, cache persistence, scaling or queue latency.'}
    cells=[{'cell':name,'estimated_tokens':None,'estimated_wall_seconds':None,'reason':reason} for name,reason in (
        ('1_in_domain_new_split','New unseen SWE population and per-arm evaluation/probe schedule are not frozen.'),
        ('2_cross_domain_imo','Full-size train/validation counts and per-arm evolution/probe schedules are not frozen.'),
        ('near_domain_multilingual','SWE217 compatibility and partitioning explicitly deferred; no image prefetch.'),
        ('3a_cross_executor','Optional models remain fail_closed_pending_human_review; no admitted replacement executor.'),
        ('3b_cross_coach','Optional models remain fail_closed_pending_human_review; no admitted replacement coach.'))]
    result={'schema':'verse-phase2b-rev8-resume-budget-projection/v1','status':'partial_conditional_projection' if complete else 'not_estimable_failed_mandatory_gate',
        'measured_costs':observed,'conditional_micro_projections':projections,'full_six_round_and_3D_matrix_estimated_tokens':None,
        'full_matrix_cells':cells,'missing_parameters':['final train/validation/test population per cell','candidate and probe schedule per round/arm','formal cross-family model admission','shared rate-limit allocation'],
        'formula':'sum over cells,seeds,arms: baseline_cost + 6*(coach_role_cost + executor_episode_count*domain_episode_cost) + final_evaluation_cost',
        'concurrency_recommendation':{'CPU_per_worker':12,'GPU_per_worker':0,'calibration_domain_pipelines':2,'coach_min_dispatch_seconds':1.0,
            'full_matrix_parallel_workers':None,'reason':'Future quota and rate-limit allocation require a fresh check; current in-flight bounds and caps remain binding.'},
        'unmeasured_scores_or_costs_fabricated':False,'phase2c_launched':False,'stage1c_launched':False}
    (PUBLIC/'phase2c_budget_projection.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'projection_status':result['status'],'observed_stages':list(observed),'phase2c_launched':False}))


if __name__=='__main__':main()
