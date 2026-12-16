"""Cell 3b coach and Cell 3a strict IMO evaluations on the frozen actor rails."""

import json
from hashlib import sha256
from pathlib import Path
import statistics

from phase2b_rev8_resume.experiment_backend import Backend
from phase2b_rev8_resume.rev12_coordinator import Coordinator, tools_for
from phase2b_rev8_resume.rev12_domains import workspace
from phase2b_rev8_resume.visibility import ProbeFirewall

UNICODE_OUTPUT = 'Preserve the full line.\n合成工具闭环 🧪\nAnother line.\n'
TRAIN_IDS = ('probe-training-1',)
VAL_IDS = ('probe-validation-1',)


class CoachFixture:
    domain = 'swe'

    def probe(self, name, args, harness, execute):
        if name == 'validation_aggregate':
            return {'pass_at_1': 1.0, 'normal_completion_rate': 1.0}
        assert args['task_id'] in TRAIN_IDS
        return {'completed': True, 'agent_trace': 'Synthetic scoped tool receipt.'}

    def training_feedback(self, name, task_id, value):
        assert task_id in TRAIN_IDS and value['completed']
        return value


def telemetry(broker):
    rows = [r for r in broker.budget.export()['events'] if r['stage'] == broker.stage and r['model'] == broker.model]
    usage = [row['usage'] for row in rows if row['state'] == 'settled']
    cached = [row.get('prompt_tokens_details', {}).get('cached_tokens') for row in usage]
    inbound = sum(r['prompt_tokens'] for r in usage)
    latency = [event['latency_seconds'] for event in broker.events]
    return {'calls': len(rows), 'confirmed_tokens': sum(r['used'] or 0 for r in rows),
            'unknown_requests': sum(r['state'] in ('unknown', 'pending') for r in rows),
            'latency_seconds_mean': statistics.mean(latency) if latency else None,
            'input_cache_hit_rate': sum(cached) / inbound if inbound and all(x is not None for x in cached) else None,
            'missing_cache_telemetry_count': sum(x is None for x in cached)}


def _coach_role(co, role, spec, g):
    role_spec = next(row for row in spec['fixture_closure_schedule'] if row['dialog'] == role)
    packet_plan = role_spec['packets']
    filename = 'workflow.md' if role == 'optimizer' else 'notes.md'
    path = co.proposal / filename if role == 'optimizer' else g / filename
    command = f'cat -- {filename}'
    instruction = (
        f'Run the {role} synthetic verification. Use exactly the native tools in the specified four packets, '
        'one packet per response. Issue all calls in a packet in the shown order and wait for their results. '
        f'Use path {filename} for all file tools, and write the exact provided content including its final LF. '
        f'Use {command!r} for bash, task_id {TRAIN_IDS[0]!r} for both training tools, and {{}} for '
        'validation_aggregate and the terminal tool. Inspect each result before moving on. '
        'No code generation is needed. No other commands are needed.'
    )
    actor = co._actor(role, {'arm': co.arm, 'self_edit': True, 'wall_seconds': 3600, 'system_prompt': instruction,
                            'tools': tools_for(role), 'user_prompt': json.dumps({'packets': packet_plan,
                                'content': UNICODE_OUTPUT}, ensure_ascii=False)})
    packets = []
    result_pairs = []
    messages = actor['messages']
    for assistant, user in zip(messages[1::2], messages[2::2]):
        calls = [msg for msg in assistant['content'] if msg['type'] == 'tool_use']
        results = user['content']
        packets.append([msg['name'] for msg in calls])
        result_pairs.append(iterations_match(calls, results))
    fidelity = path.read_bytes() == UNICODE_OUTPUT.encode() if path.exists() else False
    return {'role': role, 'packets': packets, 'expected_packets': packet_plan,
            'decoded_steps': sum(result_pairs), 'expected_steps': len(packet_plan),
            'file_bytes_exact': fidelity, 'file_sha256': sha256(path.read_bytes()).hexdigest() if path.exists() else None,
            'closed': actor['submitted'] and packets == packet_plan and all(result_pairs) and fidelity}


def iterations_match(calls, results):
    ids = [call['id'] for call in calls]
    matched = [res['tool_use_id'] for res in results if res['type'] == 'tool_result' and not res.get('is_error')]
    return bool(ids) and len(ids) == len(set(ids)) and ids == matched


def coach(ctx, models, spec):
    stage = '2C-P1'
    output = []
    for index, model in enumerate(models):
        root = ctx.output / f'c{index}'
        broker = ctx.broker(stage, model)
        co = None
        rows = []
        error = None
        try:
            routes, g, g_manifest = workspace(ctx.root, root)
            co = Coordinator(root, broker, *routes['swe'], g, g_manifest, CoachFixture(),
                             imo_s0=routes['imo_grading'], source_root=ctx.root,
                             native_actor=ctx.root / 'phase2b_rev8_resume/native_executor.py')
            co.proposal = root / 'h'
            co._fresh(co.proposal)
            co.firewall = ProbeFirewall(TRAIN_IDS, VAL_IDS)
            for role in ('optimizer', 'outer_meta'):
                try:
                    rows.append(_coach_role(co, role, spec, g))
                except (RuntimeError, ValueError, PermissionError) as exc:
                    rows.append({'role': role, 'closed': False, 'error': type(exc).__name__,
                                 'decoded_steps': 0, 'expected_steps': 4, 'file_bytes_exact': False})
        except (RuntimeError, ValueError, PermissionError) as exc:
            error = type(exc).__name__
        finally:
            if co is not None:
                co.close()
        meters = telemetry(broker)
        output.append({'model': model, 'dialogs': rows, 'error': error, 'dialog_denominator': 2,
                       'single_step_decode_rate': sum(r['decoded_steps'] for r in rows) / 8,
                       'closed_loop_rate': sum(r['closed'] for r in rows) / 2,
                       'file_fidelity': len(rows) == 2 and all(r['file_bytes_exact'] for r in rows),
                       **meters})
    return output


def imo(ctx, models):
    stage = '2C-P2'
    output = []
    grade_dir = ctx.output / 'imo-grade'
    grade_dir.mkdir()
    grader = Backend(ctx.root, grade_dir, {}, {}, ctx.ledger, enable_task_runtime=False)
    ids = list(grader.imo_ids)
    assert len(ids) == 10 and len(set(ids)) == 10
    for index, model in enumerate(models):
        broker = ctx.broker(stage, model)
        root = ctx.output / f'i{index}'
        routes, g, manifest = workspace(ctx.root, root)
        co = Coordinator(root, broker, *routes['swe'], g, manifest, CoachFixture(),
                         imo_s0=routes['imo_grading'], source_root=ctx.root,
                         native_actor=ctx.root / 'phase2b_rev8_resume/native_executor.py')
        answers = {}
        rejected = []
        try:
            for item in ids:
                try:
                    result = co._actor('executor', {
                        'domain': 'imo_grading', 'task_view': grader.imo.public_task(item).serialize(), 'wall_seconds': 1800})
                    answers[item] = result['answer']
                except (RuntimeError, ValueError, PermissionError) as exc:
                    rejected.append(type(exc).__name__)
                    break
        finally:
            co.close()
        if len(answers) == 10:
            metrics = grader.imo.validation_feedback(grader.grade_imo(ids, answers))
        else:
            metrics = {'valid_label_rate': None, 'exact_label_accuracy': None, 'normalized_MAE': None}
        output.append({'model': model, 'requested': 10, 'answered': len(answers), 'errors': rejected,
                       **metrics, **telemetry(broker)})
    return output
