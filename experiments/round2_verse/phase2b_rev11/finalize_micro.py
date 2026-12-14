"""Publish only verified outcomes from the single Rev11 micro attempt."""
import argparse
import hashlib
import json
from pathlib import Path
import time

from ..phase2b_rev9.qualify import verified_member
from .common import CAPS, LIMIT, MICRO, PUBLIC, WORK, ZERO, read, write
from .qualify import evidence

HISTORICAL_CALLS = 1721
HISTORICAL_CONFIRMED = 14_585_042

REVIEW_CHECKS = ('h_and_g_changes_reviewed', 'nonempty_substantive_g', 'private_data_absent', 'frozen_contracts_preserved')


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--review', type=Path); args = parser.parse_args()
    status, official, proof, index = evidence(MICRO)
    gate2 = read(WORK / 'gates/2B-2.json')
    def observed(name):
        return verified_member(MICRO,index,name) if 'output/'+name in index else None
    ledger = observed('ledger_export.json')
    events = ledger['events'] if ledger else []
    fresh = events[HISTORICAL_CALLS + 10:]
    if ledger:
        migration = observed('ledger_policy_migration.json')
        history = observed('historical_ledger_rows_unchanged.json')
        assert history['prior_rows']==HISTORICAL_CALLS+10 and history['historical_rows_unchanged']
        tested = read(PUBLIC/'approved_budget_preflight.json')['migration']
        assert history['historical_rows_sha256']==migration['after_rows_sha256']==gate2['all_ledger_rows_sha256']
        assert migration['original_1721_row_sha256']==tested['before_rows_sha256']
        assert observed('ledger_carry_receipt.json')['source_archive_sha256']==gate2['worker_archive_sha256']
        assert sum(row['used'] or 0 for row in events[:HISTORICAL_CALLS])==HISTORICAL_CONFIRMED
        assert len(events)==status['model_api_calls'] and ledger['confirmed_tokens']==status['api_tokens']
        write(PUBLIC/'micro_ledger_migration.json',migration)
    else:
        assert status['exit_code']!=0 and status['model_api_calls']==status['api_tokens']==0
    assert read(MICRO/'credential-handoff-receipt.json')['encrypted_control_objects_deleted']
    summary = observed('stage_program_summary.private.json') or {}
    round_data = summary.get('round') or observed('smoke_round_summary.private.json') or {}
    swaps = summary.get('swaps',[])
    targets = {
        'swe': read(ZERO / 'bundle/frozen-s0-manifest.json')['tree_sha256'],
        'imo_grading': read(PUBLIC / 'frozen-s0-imo-manifest.json')['tree_sha256'],
    }
    selection = observed('micro_selection.private.json') or {}
    train, validation = selection.get('selected_train3', []), selection.get('validation3', [])

    abc = observed('smoke_abc_dryrun.private.json')
    candidate = next((name for name in ('output/smoke_g.diff','output/real-job/smoke_g.diff') if name in index),None)
    review = read(args.review) if args.review else None
    if review:
        assert args.review.resolve().is_relative_to(MICRO.resolve())
        assert review['worker_archive_sha256']==proof['sha256'] and review['diff_member']==candidate
        assert review['observations'] and all(type(review[key]) is bool for key in REVIEW_CHECKS)
    diff_safe = False
    diff_out = PUBLIC/'smoke_g.diff'
    if candidate:
        data = (MICRO/'verified_metadata'/candidate.removeprefix('output/')).read_bytes(); digest = hashlib.sha256(data).hexdigest()
        assert digest==index[candidate]['sha256'] and len(data)==index[candidate]['bytes']
        if review:
            assert review['g_diff_sha256']==digest
        diff_safe = not data or bool(review and review['private_data_absent'])
        if diff_safe:
            diff_out.write_bytes(data)
        else:
            diff_out.write_text(f'# Full verified private OSS member: {candidate}\n# SHA-256: {digest}\n')
        export = {'observed': True,'archive_member':candidate,'sha256':digest,'bytes':len(data),'published_full_diff':diff_safe}
    else:
        diff_out.write_bytes(b''); export = {'observed':False,'published_full_diff':False,'bytes':None}
    write(PUBLIC/'smoke_g_export.json',export)
    write(PUBLIC/'smoke_abc_dryrun.json',abc if abc and diff_safe else {'status':'not_complete_or_private','performed':bool(abc)})
    write(PUBLIC/'smoke_dual_rail_swap_check.json',{'swaps':swaps, 'models_called_in_swaps':sum(s['additional_model_calls'] for s in swaps)})
    dispatch = observed('client_dispatches.json') or []
    coach = [row for row in fresh if row['role'] in ('optimizer','outer_meta')]
    executor = [row for row in fresh if row['role']=='executor']
    charge = lambda rows: sum(row['used'] if row['state'] in ('settled','bound_violation') else row['reserved'] for row in rows)
    criteria = {
        'worker_completed_and_platform_succeeded': official['status']=='SUCCESS' and status['exit_code']==0 and summary.get('status')=='passed',
        'disjoint_three_by_three_frozen_slice': len(set(train)) == len(set(validation)) == 3 and not set(train) & set(validation),
        'single_round_single_candidate': round_data.get('rounds')==round_data.get('candidates')==1 and bool(round_data.get('outer_finished')),
        'probe_and_candidate_submission_passed': bool(round_data.get('inner_submitted')) and {'training_replay','training_fix_probe','validation_aggregate'}<=set(round_data.get('mandatory_probes',[])),
        'static_and_structural_g_check': bool(abc) and bool(round_data.get('abc_structural_passed')) and not round_data.get('static_issues'),
        'real_substantive_asset_review_complete': bool(review and all(review[key] for key in REVIEW_CHECKS) and diff_safe and export['bytes']),
        'two_isolated_zero_call_swaps': len(swaps)==2 and {s['domain'] for s in swaps}=={'swe','imo_grading'} and all(
            s['same_fresh_s0_bytes_and_modes'] and s['concurrent_alive_proof']['both_roles_alive'] and
            s['concurrent_alive_proof']['different_namespaces'] and s['disjoint_pid_and_module_caches'] and
            s['additional_model_calls']==0 and s['g_tree_sha256']==round_data.get('g_tree_sha256') and s['s0_tree_sha256']==targets[s['domain']] for s in swaps),
        'locked_models_and_one_second_pacing': bool(coach and executor) and len(coach)==len(dispatch) and
            all(e['model']=='qwen4-max' for e in coach) and all(e['model']=='qwen3.7-plus-2026-05-26' for e in executor) and
            all(d['previous_dispatch_gap_seconds']>=1 for d in dispatch[1:]),
        'within_50M_35M_and_zero_new_unknown': bool(events) and charge(events)<=LIMIT and charge(fresh)<=CAPS['2B-3'] and
            all(e['stage']=='2B-3' and e['state']=='settled' for e in fresh),
        'no_firewall_rejections': observed('rejections.json')==[],
    }
    if status['exit_code']==0 and not review:
        raise RuntimeError('Complete source review required for a successful micro workload')
    passed = all(criteria.values())
    verdict = 'passed' if passed else 'failed'
    result = {'status':verdict,'criteria':criteria,'worker_archive_sha256':proof['sha256'],
              'round':round_data if diff_safe else {k:round_data[k] for k in ('rounds','candidates','g_diff_bytes') if k in round_data},
              'asset_review':review,'new_model_calls':len(fresh),'new_confirmed_tokens':sum(e['used'] or 0 for e in fresh)}
    write(PUBLIC/'smoke_round_summary.json',result)
    acceptance = read(PUBLIC/'phase2b_acceptance.json'); acceptance['status']=verdict
    acceptance['substage_status']['2B-3']=verdict; acceptance['micro']=result
    if not passed:
        reason = 'Mandatory micro criteria failed'
        lives = observed('actual_role_lifetimes.private.json') or []
        timed_out_inner = [row for row in lives if row['role'] == 'optimizer' and row['status'] == 'failed_before_result']
        if status.get('error_type') == 'TimeoutExpired' and len(timed_out_inner) == 1:
            role = timed_out_inner[0]
            elapsed = (role['exited_monotonic_ns'] - role['started_monotonic_ns']) / 1e9
            if elapsed >= 1800 and role['container_exit_code'] is None:
                outer_started = any(row['role'] == 'outer_meta' for row in lives)
                episodes = observed('episode_telemetry.private.json') or []
                reason = 'Inner optimizer exceeded its 1,800-second role wall-clock limit before producing an actor result'
                diagnostic = {
                    'status': 'verified_stop_loss', 'failed_gate': '2B-3', 'stage': 'single_inner_outer_round',
                    'error_type': 'TimeoutExpired', 'cause': reason, 'role': 'optimizer',
                    'configured_wall_limit_seconds': 1800, 'observed_role_seconds_including_cleanup': elapsed,
                    'role_produced_result': False, 'outer_update_started': outer_started,
                    'completed_swe_episodes': sum(row['completed'] for row in episodes if row['domain'] == 'swe'),
                    'completed_train_baselines': len(selection.get('selected_train3', [])),
                    'completed_validation_baselines': len(selection.get('validation3', [])),
                    'g_diff_bytes': export['bytes'], 'g_diff_represents_completed_outer_update': False,
                    'new_model_calls': len(fresh), 'new_confirmed_tokens': sum(event['used'] or 0 for event in fresh),
                    'new_unknown_requests': sum(event['state'] in ('pending', 'unknown') for event in fresh),
                    'worker_archive_sha256': proof['sha256'],
                    'verified_role_lifetimes_member_sha256': index['output/actual_role_lifetimes.private.json']['sha256'],
                    'automatic_rerun': False,
                }
                write(PUBLIC/'failure_diagnostic.json',diagnostic)
        stop = {'status':'failed','failed_gate':'2B-3','reason':reason,
                'failed_criteria':[name for name,value in criteria.items() if not value],'no_rerun':True,'checked_unix':time.time()}
        write(WORK/'STOP_LOSS.json',stop); acceptance['stop_loss']=stop
    write(PUBLIC/'phase2b_acceptance.json',acceptance)
    print(json.dumps({key:result[key] for key in ('status','criteria','new_model_calls','new_confirmed_tokens')}))


if __name__=='__main__':
    main()
