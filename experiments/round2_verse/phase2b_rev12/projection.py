"""Compute reproducible projections from the Rev12 measurements."""
from ..phase2b_rev8_relaunch.projection import domains
from ..phase2b_rev8_resume.budget_projection import stats, verified
from .common import MICRO, PRIOR_SIZE, PUBLIC, read, write


def project():
    acceptance = read(PUBLIC/'phase2b_acceptance.json')
    result = {'status':'micro_not_measured_or_incomplete',
              'calibration_reference': {'swe_human_waiver': True, 'imo_archived_confirmed_tokens': 61520,
                                        'new_calibration_calls': 0, 'new_calibration_tokens': 0},
              'phase2c_launched':False, 'rounds':6,'seeds':3,'observed_micro':None,'conditional_projection':None,
              'three_dimension_matrix':{
                  'dimensions':{'new_split':['SWE-Python'], 'domain':['IMO','multilingual SWE if later admitted'],
                                'cross_model':['executor substitution','coach substitution']},
                  'tokens_formula':'sum over cells, arms and seeds of baseline_tokens + 6*(executor_episodes*mean_executor_episode_tokens + optimizer_calls*mean_optimizer_call_tokens + outer_calls*mean_outer_call_tokens) + final_eval_tokens',
                  'wall_formula':'sum of measured serial cell wall times, or critical path over independent workers under approved CPU and provider quotas; each cell uses baseline wall + 6*round_wall + final_eval wall',
                  'exact_full_matrix_total':None,
                  'unmeasured_inputs':['final frozen task counts by cell', 'alternate model costs', 'independent cell time under joint quotas'],
              }}
    if (MICRO/'cli_verified_receipt.json').exists():
        ledger=verified(MICRO,'ledger_export.json'); summary=verified(MICRO,'worker_summary.json')
        if ledger:
            events=ledger['events'][PRIOR_SIZE:]; episodes=verified(MICRO,'episode_telemetry.private.json') or []
            roles=('executor','optimizer','outer_meta')
            result['observed_micro']={'total':stats(events),'by_domain':domains(episodes,events),
                  'by_role':{role:stats([e for e in events if e['role']==role]) for role in roles},
                  'worker_wall_seconds':summary['finished_unix']-summary['started_unix']}
            round_summary = read(PUBLIC / 'smoke_round_summary.json')
            round_result = round_summary.get('round', {})
            complete_measured_round = (round_result.get('rounds') == 1 and round_result.get('inner_submitted')
                                       and round_result.get('outer_finished') and bool(round_summary.get('h1_scores'))
                                       and all(event['state'] == 'settled' for event in events))
            if complete_measured_round:
                selection=verified(MICRO,'micro_selection.private.json')
                order=selection['attempt_order']+selection['validation3']
                baseline_episodes=episodes[:len(order)]
                assert [row['task_id'] for row in baseline_episodes]==order
                baseline_ids={row['episode_id'] for row in baseline_episodes}
                baseline=stats([e for e in events if e.get('episode_id') in baseline_ids])
                round_events=[e for e in events if e.get('episode_id') not in baseline_ids]
                one=stats(round_events)
                lives=verified(MICRO,'actual_role_lifetimes.private.json')
                start=min(r['started_monotonic_ns'] for r in lives if r['role']=='optimizer')
                end=max(r['exited_monotonic_ns'] for r in lives if r['role']=='outer_meta')
                seconds=(end-start)/1e9
                baseline_seconds=sum(row['wall_seconds'] for row in baseline_episodes)
                assert seconds>0 and baseline_seconds>0
                six=baseline['confirmed_tokens']+6*one['confirmed_tokens']
                serial=baseline_seconds+6*seconds
                model={'baseline':baseline,'baseline_wall_seconds':baseline_seconds,'one_round':one,'one_round_seconds':seconds,
                       'g1_admitted_for_transfer': acceptance['substage_status']['2B-3'] == 'passed',
                       'one_round_by_role':{role:stats([e for e in round_events if e['role']==role]) for role in roles},
                       'one_seed_six_round_tokens':six,'one_seed_six_round_wall_seconds':serial,
                       'three_seed_six_round_tokens':3*six,'three_seed_serial_wall_seconds':3*serial,
                       'matrix_reference':{'assumption':'One equivalent micro-shape cell per dimension, three seeds per cell, one arm; excludes target transfer and final held-out evaluation',
                                           'cells':3,'seeds_per_cell':3,'tokens':9*six,'serial_wall_seconds':9*serial,
                                           'parallel_cell_wall_lower_bound_seconds':serial},
                       'assumptions':['same per-round task counts and probe mix','same role models and cache telemetry','same baseline per seed']}
                result.update(status='conditional_projection_from_observed_round',conditional_projection=model)
    write(PUBLIC/'phase2c_budget_projection.json',result)
    return result
