"""Exactly one independently seeded pass through the frozen 10 IMO items."""
import json
import statistics

from .rev11_budget import SOLVER


def run(root, coordinator, backend, broker, budget, state, status):
    output = root / 'output'
    plan = json.loads((root / 'imo_calibration_plan.json').read_text())
    items = plan['opaque_validation10_ids']
    assert len(items) == len(set(items)) == 10 and set(items) <= set(backend.imo_ids)
    rows = []
    for ordinal, item in enumerate(items):
        state.update(status='S0_calibration', domain='imo_grading', completed_questions=ordinal,
                     total_questions=10, calibration_task_concurrency=1)
        status()
        rows.append(coordinator.execute('imo_grading', item))
    graded = backend.grade_imo(items, {row['task_id']: row['agent_answer'] for row in rows})
    ledger = budget.export()
    events = ledger['events'][ledger['historical_calls']:]
    attempted = [row['episode_id'] for row in rows]
    protocol_clean = (
        all(row['completed'] and row['normal_completion'] and row['calls'] == 1
            and not row.get('protocol_abort_detected') and not row.get('error_type') for row in rows)
        and [event.get('episode_id') for event in events] == attempted
        and all(event['role'] == 'executor' and event['stage'] == '2B-2'
                and event['state'] == 'settled' and event['model'] == SOLVER for event in events)
    )
    report = {key: graded[key] for key in (
        'n', 'valid_label_rate', 'exact_label_accuracy', 'normalized_MAE', 'grader_llm_calls', 'offline_grader',
    )}
    report.update(
        new_calls=len(events), unknown_requests=ledger['revision_unknown_requests'],
        confirmed_tokens=ledger['revision_confirmed_tokens'], firewall_violations=len(broker.rejections),
        protocol_violations=int(not protocol_clean), swe_model_calls=0, all_new_fresh_S0=True,
        calibration_task_concurrency=1, solver=SOLVER,
        mean_tokens=statistics.mean(row['confirmed_tokens'] for row in rows),
        max_tokens=max(row['confirmed_tokens'] for row in rows),
        mean_wall_seconds=statistics.mean(row['wall_seconds'] for row in rows),
    )
    report['passed'] = (
        report['n'] == report['new_calls'] == 10 and report['valid_label_rate'] == 1
        and 0 < report['exact_label_accuracy'] < 1 and report['offline_grader'] is True
        and report['grader_llm_calls'] == report['unknown_requests']
        == report['firewall_violations'] == report['protocol_violations'] == 0
    )
    (output / 's0_calibration_imo.private.json').write_text(json.dumps(report, indent=2) + '\n')
    if not report['passed']:
        raise RuntimeError('Rev11 IMO hard gate failed on the one frozen run')
    return {'status': 'passed', 'stage': '2B-2', 'imo': report}
