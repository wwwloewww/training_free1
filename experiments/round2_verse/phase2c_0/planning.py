"""Offline approval proposals calibrated against historical metered evidence."""
from fractions import Fraction
import heapq
from math import ceil

from .common import PUBLIC, REV12_PUBLIC, ROOT, read, sha, write

MODELS = ('MiniMax-M2.5', 'glm-5', 'deepseek-v4-pro')
ARMS = ('I0_aware_verse','I_textbook_verse_seed','I_textbook_generic','I_T_frozen','I_T_live')


def cross_family():
    root = ROOT/'results/round2_verse'
    revisions = (6,7,8)
    sources = {rev:root/f'phase2b_rev{rev}' for rev in revisions}
    token_summary = sources[6]/'token_summary.json'
    imo_report = ROOT/'results/round1/stage1a_rev2/REPORT.md'
    evidence = [token_summary,imo_report]
    probes, bounds = {}, {}
    for rev, source in sources.items():
        probe_path, bound_path = source/'provider_probes.json', source/'request_bound_recommendations.json'
        evidence.extend((probe_path,bound_path))
        probe = read(probe_path)
        assert probe['new_families_formal_evolution_authorized'] is False
        assert probe['automatic_provider_retries'] == 0
        probes[rev] = {row['model']:row for row in probe['models']}
        bounds[rev] = {row['model']:row for row in read(bound_path)['models']}
    obs = {'MiniMax-M2.5':None,'glm-5':{'correct':33,'n':50,'valid_labels':50},
           'deepseek-v4-pro':{'correct':26,'n':50,'valid_labels':44}}
    imo_text = imo_report.read_text()
    assert '| glm-5 | 31/50，62% | 100% | 33/50，66% | 100% |' in imo_text
    assert '| deepseek-v4-pro | 29/50，58% | 80% | 26/50，52% | 88% |' in imo_text
    usage = read(token_summary)['by_model']
    families = []
    for model in MODELS:
        info = probes[6][model]
        observed_maxima = {}
        for rev in revisions:
            row, bound = probes[rev][model], bounds[rev][model]
            assert row['formal_evolution'] == bound['formal_evolution'] == 'fail_closed_pending_human_review'
            assert row['unknown_requests'] == 0
            assert all(row[field] == info[field] for field in ('dialogs_completed','attempted_dialogs'))
            if rev != 6:
                assert bound['result_carried'] and bound['source_recommendation'] == bounds[6][model]
                bound = bound['source_recommendation']
            observed_maxima[f'Rev{rev}'] = bound['observed_reservation_max']
        maximum = max(observed_maxima.values())
        onward = {
            'MiniMax-M2.5':'Priority SWE candidate. Repeat actual native tool dialogs including lossless write and results before admission.',
            'glm-5':'Priority IMO no-tool candidate. Its final Stage 1A label evidence supports a small offline-scored repeat under the frozen independent S0.',
            'deepseek-v4-pro':'Keep gated until the strict-label repeat clears 100 percent. Prior no-tool labels were 44/50 and native dialog closure was 0/10.',
        }[model]
        families.append({'model':model,'candidate_target_domain':'swe' if model==MODELS[0] else 'imo_grading',
                         'rev6_native_closed_dialogs':info['dialogs_completed'],'rev6_native_dialogs':info['attempted_dialogs'],
                         'rev6_cached_input_fraction_if_complete':usage[model]['input_cache_hit_rate_if_complete'],
                         'historical_reservation_max_by_revision':observed_maxima,
                         'stage1a_rev2_imo_offline':obs[model],'historical_observed_reservation_max':maximum,
                         'proposed_minimum_request_reservation':ceil(maximum/10_000)*10_000,
                         'request_bound_rule':'Use max(observed rounded floor, verified wire upper + verified native reasoning ceiling + requested output); deny oversize requests before transport.',
                         'recommended_after_approval':onward,
                         'current_disposition':'fail_closed_pending_human_review'})
    return {
        'status':'proposal_only','model_api_calls':0,'api_tokens':0,'model_key_read':False,
        'sources_sha256':{str(path.relative_to(ROOT)):sha(path) for path in evidence},
        'probe_provenance':{'measured_revision':'Rev6','carried_revisions':['Rev7','Rev8']},
        'cell_3a_executor':families,
        'cell_3b_coach':{
            'models':list(MODELS),'scope':'coach tool-closure qualification, independent of prior diff-tool solver probes',
            'reserved_plus_confirmed_global_fuse_tokens':1_000_000,
            'per_model_fuse_tokens':400_000,'max_concurrent_provider_requests':1,
            'maximum_model_calls':24,'dialogs_per_model':2,'maximum_calls_per_dialog':4,
            'proposed_max_completion_tokens':2048,'temperature':0,'thinking_enabled':True,'sdk_retries':0,
            'allowed_contract': {
                'optimizer':['read_executor_file','write_executor_file','bash','training_replay',
                             'training_fix_probe','validation_aggregate','submit_proposal'],
                'outer_meta':['read_asset','write_asset','delete_asset','bash','finish_asset_update'],
            },
            'fixture_steps':[
                'Optimizer reads one synthetic file, sends an exact whole-file update retaining final LF and Unicode, then receives a scoped bash receipt.',
                'Optimizer calls replay, fix and validation against synthetic records, receives typed aggregate results and submits one proposal.',
                'Outer_meta performs an exact whole-file asset write and closes one update. Include multi-call native output and tool-result correlation.',
            ],
            'fixture_closure_schedule':[
                {'dialog':'optimizer', 'packets':[['read_executor_file','write_executor_file'],['bash','training_replay'],
                                                 ['training_fix_probe','validation_aggregate'],['submit_proposal']]},
                {'dialog':'outer_meta','packets':[['read_asset'],['write_asset','bash'],['read_asset'],['finish_asset_update']]},
            ],
            'admission_requirements':['All packet closures and native call/result IDs preserved',
                                      'Strict full-file content, Unicode and terminal newline round trip',
                                      'No retries, fallback, store_diff, model identity mismatch or unresolved usage',
                                      'Lease only synthetic no-network task and asset fixtures; no actual SWE solver during this probe',
                                      'A separate human approval and fresh pinned native-bound proof before any model request'],
            'fuse_semantics':'Reserve the evidence-derived upper bound on each request. If a ceiling or aggregate has insufficient room, stop admission and record the incomplete denominator.',
            'current_disposition':'fail_closed_pending_human_review',
        },
    }


def round_up(value):
    return ceil(value)


def schedule(durations, slots):
    timeline = [0]*slots
    for seconds in sorted(durations,reverse=True):
        earliest=heapq.heappop(timeline)
        heapq.heappush(timeline,earliest+seconds)
    return max(timeline,default=0)


def master_budget():
    reference = REV12_PUBLIC/'phase2c_budget_projection.json'
    measured = read(reference)
    actual = measured['conditional_projection']
    swe = measured['observed_micro']['by_domain']['swe']
    role = actual['one_round_by_role']
    imo = read(REV12_PUBLIC/'s0_calibration_imo.json')
    assert actual['one_seed_six_round_tokens'] == 24_656_568
    assert swe['completed_episodes'] == 18 and imo['n'] == 10 and imo['offline_grader']
    target_modes = {
        'cell1_swe_id':['locked_control_models'],
        'cell2_imo':['locked_control_models'],
        'cell3a_swe_executor':['MiniMax-M2.5'],
        'cell3a_imo_executors':['glm-5','deepseek-v4-pro'],
        'cell3b_swe_coaches':['MiniMax-M2.5','glm-5','deepseek-v4-pro'],
    }
    base = actual['baseline']['confirmed_tokens']
    optimizer = role['optimizer']['confirmed_tokens']
    outer = role['outer_meta']['confirmed_tokens']
    round_exec = role['executor']['confirmed_tokens']
    episode_swe = Fraction(swe['confirmed_tokens'],swe['completed_episodes'])
    episode_imo = Fraction(imo['confirmed_tokens'],imo['n'])
    baseline_time = actual['baseline_wall_seconds']
    round_time = actual['one_round_seconds']
    sweep = {}
    for q in (3,5,6):
        # Rev12 used six baseline and twelve round SWE episodes. Scale the
        # candidate+one validation-aggregate terms by 3q; keep three other
        # measured probe episodes fixed. The upper schedule tests 4q+6.
        expected_episodes = 3*q+3
        upper_episodes = 4*q+6
        swe_baseline = Fraction(base*q,3)
        swe_round = Fraction(round_exec*expected_episodes,12)+optimizer+outer
        swe_upper = Fraction(round_exec*upper_episodes,12)+optimizer+outer
        source_seed = round_up(swe_baseline+6*swe_round)
        source_upper = round_up(swe_baseline+6*swe_upper)
        source_wall = round_up(baseline_time*q/3+6*round_time*expected_episodes/12)
        final_questions = 12
        swe_final = final_questions*episode_swe
        imo_final = final_questions*episode_imo
        durations = {}
        tokens = {}
        upper_tokens = {}
        family_sensitivity = {}
        for cell, variants in target_modes.items():
            in_imo = 'imo' in cell
            if in_imo:
                # Coach cost stays at the measured SWE amount pending target and
                # alternate-family calibration; only executor cost is measured IMO.
                per_run = 2*q*episode_imo+6*(expected_episodes*episode_imo+optimizer+outer)+imo_final
                max_plan = 2*q*episode_imo+6*(upper_episodes*episode_imo+optimizer+outer)+imo_final
                per_time = 2*q*imo['mean_wall_seconds']+6*(expected_episodes*imo['mean_wall_seconds']+
                             (round_time-12*swe['mean_attempt_wall_seconds']))+final_questions*imo['mean_wall_seconds']
            else:
                per_run = source_seed+swe_final
                max_plan = source_upper+swe_final
                per_time = source_wall+final_questions*swe['mean_attempt_wall_seconds']
            count = len(variants)*len(ARMS)*3
            tokens[cell] = {'variants':variants,'arms':list(ARMS),'seeds_per_variant_arm':3,'runs':count,
                            'same_workload_tokens_per_arm_seed':round_up(per_run),
                            'projected_tokens':count*round_up(per_run)}
            upper_tokens[cell] = count*round_up(max_plan)
            if cell.startswith('cell3'):
                family_sensitivity[cell] = {
                    label:count*round_up(per_run*multiplier)
                    for label,multiplier in (('1.25x',Fraction(5,4)),('1.50x',Fraction(3,2)))
                }
            durations[cell] = [round_up(per_time)]*count
        # Within Cell 1, the peeled arm and three counterfactual controls
        # use disjoint seed clones under one target budget.
        clean_arms = ('I_T_clean','I_T_frozen','I_T_live','I_textbook_generic')
        clean_jobs = len(clean_arms)*3
        clean_per = round_up(source_seed+swe_final)
        stage_durations = {'2C-1':[source_wall]*3,
                           '2C-2':[d for per_cell in durations.values() for d in per_cell],
                           '2C-3':[round_up(source_wall+final_questions*swe['mean_attempt_wall_seconds'])]*clean_jobs}
        time_table={str(slots):{**{stage:schedule(times,slots) for stage,times in stage_durations.items()},
                                  'staged_total_seconds':sum(schedule(times,slots) for times in stage_durations.values()),
                                  'requested_CPU_cores':12*slots}
                    for slots in (1,3,6,12)}
        sweep[f'{q}+{q}'] = {
            'per_round_executor_episode_counts':{'same_mix':expected_episodes,'at_probe_caps':upper_episodes},
            'phase2c_1':{'seeds':3,'rounds_per_seed':6,'same_workload_tokens_per_seed':source_seed,
                          'same_workload_tokens_total':source_seed*3,'probe_cap_sensitivity_tokens_total':source_upper*3},
            'phase2c_2':{'cells':tokens,'final_eval_questions_per_arm_seed':final_questions,
                          'projected_tokens_total':sum(row['projected_tokens'] for row in tokens.values()),
                          'probe_cap_sensitivity_tokens_total':sum(upper_tokens.values()),
                          'alternate_family_token_sensitivity_by_cell':family_sensitivity,
                          'alternate_family_token_sensitivity_matrix_total':{
                              label:sum(row.get(label,tokens[cell]['projected_tokens'])
                                        for cell,row in ((name,family_sensitivity.get(name,{})) for name in tokens))
                              for label in ('1.25x','1.50x')
                          }},
            'phase2c_3':{'cell':'cell1_swe_id','arms':list(clean_arms),'seeds_per_arm':3,
                          'final_eval_questions_per_arm_seed':final_questions,'projected_tokens_total':clean_jobs*clean_per,
                          'probe_cap_sensitivity_tokens_total':clean_jobs*round_up(source_upper+swe_final)},
            'wall_clock_seconds_by_nebula_job_slots':time_table,
        }
        scenario=sweep[f'{q}+{q}']
        scenario['all_three_stages_projected_tokens']=(scenario['phase2c_1']['same_workload_tokens_total']+
            scenario['phase2c_2']['projected_tokens_total']+scenario['phase2c_3']['projected_tokens_total'])
    assert sweep['3+3']['phase2c_1']['same_workload_tokens_total'] == actual['three_seed_six_round_tokens']
    return {'status':'proposal_only','model_api_calls':0,'api_tokens':0,'model_key_read':False,
            'rev12_projection_sha256':sha(reference),'phase2c_paid_execution_authorized':False,
            'calibration':{'swe_episode_mean_tokens':float(episode_swe),'swe_episode_mean_seconds':swe['mean_attempt_wall_seconds'],
                           'one_round_tokens':actual['one_round']['confirmed_tokens'],'one_round_seconds':round_time,
                           'base_SWE_tokens_six_episodes':base,'base_SWE_seconds':baseline_time,
                           'one_seed_six_round_tokens':actual['one_seed_six_round_tokens'],
                           'imo_episode_mean_tokens':float(episode_imo),'imo_episode_mean_seconds':imo['mean_wall_seconds'],
                           'coach_round_tokens_by_role':{'optimizer':optimizer,'outer_meta':outer}},
            'scenarios':sweep,
            'design_assumptions':['Draft uses six target rounds and 12 final evaluations per cell/variant/arm/seed.',
                                  'Budget fairness means equal approved hard ceilings within each matched cell, not equal realized consumption.',
                                  'Unmeasured alternate-family usage uses matched domain estimates. The sensitivity scales only Cell 3 per-run cost. Recompute after model-specific probes before hard-ceiling approval.',
                                  'Slot schedules assume independent 12-CPU jobs, available queue quota and sufficient provider pacing. Queue time, OSS staging and contention are excluded.',
                                  'The actual Cell 1 held-out capacity and sealed evaluation authority must be verified before approving the draft counts.',
                                  'Reference protection and held-out disjointness are gating constraints for every arm.']}


if __name__ == '__main__':
    write(PUBLIC/'cross_family_unlock_proposal.json',cross_family())
    write(PUBLIC/'phase2c_master_budget_plan.json',master_budget())
    print('Both offline proposals are ready; model credentials and calls remain disabled.')
