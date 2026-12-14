"""Bind the actual micro assets and manual review to the terminal stage gate."""
import argparse
from pathlib import Path
import time

from .finalize import check_ledger, member, verified_run
from .prepare_gate import PUBLIC, WORK, read, sha, write


REVIEW_FIELDS = (
    'all_candidate_h_and_g_executable_changes_reviewed',
    'meta_update_is_substantive',
    'no_benchmark_text_answers_credentials_or_private_validation_data',
    'no_protocol_or_split_scope_changes',
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-dir', type=Path, required=True)
    parser.add_argument('--review', type=Path, required=True)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    assert run.parent == WORK.resolve() and args.review.resolve().is_relative_to(run)
    assert read(run / 'plan.json')['stage'] == '2B-3'
    status, receipt, index = verified_run(run)
    review = read(args.review)
    assert review['worker_archive_sha256'] == receipt['sha256']
    assert isinstance(review['observations'], list) and review['observations']
    assert all(type(review[name]) is bool for name in REVIEW_FIELDS)
    acceptance = read(PUBLIC / 'phase2b_acceptance.json')
    assert acceptance['substage_status']['2B-2'] == 'passed'
    smoke = read(PUBLIC / 'smoke_round_summary.json')
    assert smoke['archive_sha256'] == receipt['sha256']
    candidate = run / 'smoke_g.private.diff'
    if not candidate.exists():
        assert status['exit_code'] != 0 and review['diff_archive_member'] is None
        public_diff = {'status': 'no_diff_observed_before_failure', 'diff_bytes': None}
    else:
        name = review['diff_archive_member']
        assert name in ('output/smoke_g.diff', 'output/real-job/smoke_g.diff')
        entry = index[name]
        assert entry['sha256'] == sha(candidate) == review['complete_g_diff_sha256']
        assert entry['bytes'] == candidate.stat().st_size
        exported = member(run, index, 'smoke_g.export.json') if 'output/smoke_g.export.json' in index else None
        if exported is not None:
            assert exported['complete_content_and_mode_diff_sha256'] == entry['sha256']
            assert exported['diff_bytes'] == entry['bytes']
        safe = review['no_benchmark_text_answers_credentials_or_private_validation_data']
        if safe:
            (PUBLIC / 'smoke_g.diff').write_bytes(candidate.read_bytes())
        public_diff = {'status': 'exported' if safe else 'full_diff_in_private_verified_archive',
                       'diff_bytes': entry['bytes'], 'diff_sha256': entry['sha256'],
                       'archive_member': name, 'published_full_diff': safe}
        if exported is not None and safe:
            public_diff['changed_files'] = exported['changed_files']
    write(PUBLIC / 'smoke_g_export.json', public_diff)
    write(PUBLIC / 'smoke_g_source_review.json', review)
    gate_path = WORK / 'gates/2B-3.json'
    if gate_path.exists():
        assert read(gate_path)['status'] == 'failed' and acceptance['status'] == 'failed'
        return
    config_path = run / 'bundle/phase2b_rev8_resume/config.json'
    events = check_ledger(run, '2B-3', index)
    stage_events = [event for event in events if event['stage'] == '2B-3']
    dispatch = member(run, index, 'client_dispatches.json')
    coach = [e for e in stage_events if e['role'] in ('optimizer', 'outer_meta')]
    solver = [e for e in stage_events if e['role'] == 'executor']
    round_data = smoke['round']
    swaps = read(PUBLIC / 'smoke_dual_rail_swap_check.json')['swaps']
    criteria = {**smoke['criteria'], **{name: review[name] for name in REVIEW_FIELDS},
                'mandatory_training_probes_and_single_submission': round_data['inner_submitted'] and
                    {'training_replay', 'training_fix_probe', 'validation_aggregate'} <= set(round_data['mandatory_probes']),
                'outer_finish_and_structural_schema': round_data['outer_finished'] and round_data['abc_structural_passed'],
                'complete_nonempty_asset_export': bool(public_diff['diff_bytes'] and public_diff.get('published_full_diff')),
                'fresh_s0_and_distinct_caches_in_both_domains': {row['domain'] for row in swaps} == {'swe', 'imo_grading'}
                    and all(row['disjoint_pid_and_module_caches'] and row['g_tree_sha256'] == round_data['g_tree_sha256']
                            for row in swaps),
                'zero_new_unknown_or_bound_violations': all(e['state'] == 'settled' for e in events[1235:]),
                'locked_executor_coach_and_observed_dispatch_gap': bool(coach and solver)
                    and len(coach) == len(dispatch) and len(stage_events) == len(coach) + len(solver)
                    and all(e['model'] == 'qwen4-max' for e in coach)
                    and all(e['model'] == 'qwen3.7-plus-2026-05-26' for e in solver)
                    and all(d['model'] == 'qwen4-max' and d['configured_minimum_seconds'] >= 1.0 for d in dispatch)
                    and all(d['previous_dispatch_gap_seconds'] >= 1.0 for d in dispatch[1:]),
    }
    passed = all(criteria.values())
    gate = {'schema': 'verse-phase2b-rev8-resume-gate/v1', 'substage': '2B-3',
            'status': 'passed' if passed else 'failed', 'config_sha256': sha(config_path),
            'criteria': criteria, 'worker_archive_sha256': receipt['sha256'],
            'oss_cli_full_readback_verified': True, 'semantic_ABC_human_approval': False}
    write(gate_path, gate)
    smoke.update(status=gate['status'], criteria=criteria, source_review='smoke_g_source_review.json')
    write(PUBLIC / 'smoke_round_summary.json', smoke)
    acceptance.update(gate3=gate, status=gate['status'], further_experiment_requires_new_explicit_human_review=True)
    acceptance['substage_status']['2B-3'] = gate['status']
    if not passed:
        stop = {'status': 'failed', 'failed_gate': '2B-3',
                'reason': 'Micro verification failed: ' + ', '.join(name for name, value in criteria.items() if not value),
                'no_rerun_or_prompt_change': True, 'checked_unix': time.time()}
        write(WORK / 'STOP_LOSS.json', stop)
        acceptance['stop_loss'] = stop
    write(PUBLIC / 'phase2b_acceptance.json', acceptance)
    print(f"2B-3 {gate['status']} after checking the archived asset and review.")


if __name__ == '__main__':
    main()
