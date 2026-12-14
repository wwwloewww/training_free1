"""Compute Phase 2C estimates from this attempt's verified observations."""
from ..phase2b_rev8_resume.budget_projection import stats, verified
from .prepare_gate import PUBLIC, write


def domains(rows, events):
    measured = {}
    for name in ('swe', 'imo_grading'):
        selected = [row for row in rows if row['domain'] == name]
        ids = {row['episode_id'] for row in selected}
        episodes = [row for row in selected if row.get('completed') and not row.get('error_type')]
        usage = stats([event for event in events if event.get('episode_id') in ids])
        used = usage['confirmed_tokens']
        wall = [row['wall_seconds'] for row in selected if row.get('wall_seconds') is not None]
        measured[name] = {**usage, 'attempted_episodes': len(selected), 'completed_episodes': len(episodes),
                          'mean_tokens_per_attempt': used / len(selected) if selected else None,
                          'mean_attempt_wall_seconds': sum(wall) / len(wall) if wall else None}
    return measured


def project(runs, acceptance):
    measurements = {}
    workload = None
    for stage, run in sorted(runs.items()):
        ledger = verified(run, 'ledger_export.json')
        if ledger is None:
            continue
        events = [event for event in ledger['events'][1235:] if event['stage'] == stage]
        summary = verified(run, 'worker_summary.json')
        episodes = verified(run, 'episode_telemetry.private.json')
        if episodes is None:
            episodes = ((verified(run, 'episode_telemetry-swe.private.json') or []) +
                        (verified(run, 'episode_telemetry-imo.private.json') or []))
        measurements[stage] = {'total': stats(events), 'by_domain': domains(episodes, events),
                               'by_role': {role: stats([e for e in events if e['role'] == role])
                                           for role in ('executor', 'optimizer', 'outer_meta')},
                               'worker_wall_seconds': (summary['finished_unix'] - summary['started_unix']
                                                       if summary else None)}
        if stage != '2B-3' or acceptance['substage_status']['2B-3'] != 'passed':
            continue
        selection = verified(run, 'micro_selection.private.json')
        assert selection and len(selection['validation3']) == 3
        baseline_count = len(selection['attempt_order']) + len(selection['validation3'])
        assert len(episodes) >= baseline_count
        assert [row['task_id'] for row in episodes[:baseline_count]] == selection['attempt_order'] + selection['validation3']
        baseline_ids = {row['episode_id'] for row in episodes[:baseline_count]}
        baseline = [event for event in events if event.get('episode_id') in baseline_ids]
        rounds = [event for event in events if event.get('episode_id') not in baseline_ids]
        lifetimes = verified(run, 'actual_role_lifetimes.private.json')
        observed_from = min(row['started_monotonic_ns'] for row in lifetimes if row['role'] == 'optimizer')
        observed_to = max(row['exited_monotonic_ns'] for row in lifetimes if row['role'] == 'outer_meta')
        seconds = (observed_to - observed_from) / 1e9
        assert seconds > 0
        baseline_usage, round_usage = stats(baseline), stats(rounds)
        estimate = baseline_usage['confirmed_tokens'] + 6 * round_usage['confirmed_tokens']
        workload = {'baseline': baseline_usage, 'observed_round': round_usage,
                    'observed_round_by_role': {role: stats([e for e in rounds if e['role'] == role])
                                               for role in ('executor', 'optimizer', 'outer_meta')},
                    'observed_round_seconds': seconds, 'one_seed_six_round_tokens': estimate,
                    'three_seed_six_round_tokens': 3 * estimate, 'six_serial_round_seconds': 6 * seconds,
                    'assumptions': ['Same measured 3+3 workload and probe counts in every round',
                                    'One baseline setup per seed',
                                    'Same model mix and empirically observed cache behavior']}
    result = {'status': 'conditional_same_workload_projection' if workload else 'incomplete_measurement',
              'measured_costs': measurements, 'six_round_same_workload': workload,
              'matrix_cost_formula': 'sum over arms, seeds, cells: baseline + 6 × per-round role costs + final evaluations',
              'full_matrix_estimate_tokens': None,
              'full_matrix_missing_inputs': ['frozen episode counts by arm and matrix cell',
                                             'pinned cross-family model choices and shared rate allocations',
                                             'multilingual compatibility and final splits'],
              'observed_job_resources': {'cpu': 12, 'gpu': 0, 'calibration_domain_workers': 2},
              'phase2c_launched': False}
    write(PUBLIC / 'phase2c_budget_projection.json', result)
    return result
