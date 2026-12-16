"""Cell 3b coach and Cell 3a strict IMO evaluations on the frozen actor rails."""

import json
from hashlib import sha256
from pathlib import Path
import statistics
import time
from phase2b_rev8_resume.codec_core import decode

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
    cached = [(row.get('prompt_tokens_details') or {}).get('cached_tokens') for row in usage]
    inbound = sum(r['prompt_tokens'] for r in usage)
    latency = [event['latency_seconds'] for event in broker.events]
    return {'calls': len(rows), 'confirmed_tokens': sum(r['used'] or 0 for r in rows),
            'unknown_requests': sum(r['state'] in ('unknown', 'pending') for r in rows),
            'latency_seconds_mean': statistics.mean(latency) if latency else None,
            'input_cache_hit_rate': sum(cached) / inbound if inbound and all(x is not None for x in cached) else None,
            'missing_cache_telemetry_count': sum(x is None for x in cached)}


def coach_tools(role, spec):
    allowed = spec['allowed_contract'][role]
    tools = [tool for tool in tools_for(role) if tool['name'] in allowed]
    assert {t['name'] for t in tools} == set(allowed)
    return tools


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
                            'tools': coach_tools(role, spec), 'user_prompt': json.dumps({'packets': packet_plan,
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
            'paired_steps': sum(result_pairs), 'expected_steps': len(packet_plan),
            'file_bytes_exact': fidelity, 'file_sha256': sha256(path.read_bytes()).hexdigest() if path.exists() else None,
            'closed': actor['submitted'] and packets == packet_plan and all(result_pairs) and fidelity}


def iterations_match(calls, results):
    ids = [call['id'] for call in calls]
    matched = [res['tool_use_id'] for res in results if res['type'] == 'tool_result' and not res.get('is_error')]
    return bool(ids) and len(ids) == len(set(ids)) and ids == matched


def selection(root, grader):
    ids = json.loads((root / 'imo_calibration_plan.json').read_text())['opaque_validation10_ids']
    assert len(ids) == len(set(ids)) == 10 and set(ids) <= set(grader.imo_ids)
    return ids


def halted(broker):
    return (broker.budget.export()['stopped'] or broker.budget_stopped
            or telemetry(broker)['unknown_requests'] > 0)


def mark(broker):
    return len(broker.events), len(broker.failures), time.monotonic()


def diagnose(broker, start, error=None, co=None):
    first, offset, began = start
    events = broker.events[first:]
    issues = broker.failures[offset:]
    item = events[-1] if events else {}
    finish = (item.get('response') or {}).get('choices', [{}])[0].get('finish_reason')
    if finish not in (None, 'stop', 'tool_calls', 'length', 'content_filter', 'error'):
        finish = 'other'
    info = {'error_type': type(error).__name__ if error else None, 'broker_HTTP_status': 200 if events else None,
            'provider_HTTP_status': item.get('http_status'), 'finish_reason': finish,
            'budget_stopped': broker.budget_stopped or broker.budget.export()['stopped'],
            'calls_in_episode': len(events), 'elapsed_seconds': time.monotonic() - began}
    if co and error and co.records:
        path = co.root / co.records[-1]['run'] / 'output/actor_result.json'
        if path.is_file():
            actor = json.loads(path.read_text())
            if actor.get('status') == 'stopped':
                info['actor_error_type'] = actor.get('error_type')
                if 'broker_HTTP_status' in actor:
                    info['broker_HTTP_status'] = actor['broker_HTTP_status']
    if issues:
        info.update(issues[-1])
    return info


def summary(rows, broker):
    row = next((r for r in reversed(rows) if r.get('error_type')), rows[-1] if rows else {})
    return {**{k: row.get(k) for k in ('error_type','broker_HTTP_status','provider_HTTP_status','finish_reason')},
            'budget_stopped': broker.budget_stopped or broker.budget.export()['stopped']}


def decoded_count(events, tools):
    count = 0
    for entry in events:
        try:
            result = decode(entry['response'], tools)
            count += int(any(x['type']=='tool_use' for x in result['content']))
        except Exception:
            continue
    return count


def coach(ctx, models, spec):
    stage = '2C-P1'
    output = []
    for index, model in enumerate(models):
        root = ctx.output / f'c{index}'
        broker = ctx.broker(stage, model)
        co = None
        rows = []
        started = mark(broker)
        try:
            routes, g, g_manifest = workspace(ctx.root, root)
            co = Coordinator(root, broker, *routes['swe'], g, g_manifest, CoachFixture(),
                             imo_s0=routes['imo_grading'], source_root=ctx.root,
                             native_actor=ctx.root / 'phase2b_rev8_resume/native_executor.py')
            co.proposal = root / 'h'
            co._fresh(co.proposal)
            co.firewall = ProbeFirewall(TRAIN_IDS, VAL_IDS)
            for role in ('optimizer', 'outer_meta'):
                if halted(broker):
                    break
                ctx.progress(step=stage, model=model, dialog=role)
                started = mark(broker)
                try:
                    row = _coach_role(co, role, spec, g)
                    row.update(diagnose(broker, started))
                    if not row['closed']:
                        row['error_type'] = 'ContractMismatch'
                except Exception as exc:
                    filename = co.proposal/'workflow.md' if role=='optimizer' else g/'notes.md'
                    row = dict(role=role, closed=False, expected_steps=4,
                               file_bytes_exact=filename.is_file() and filename.read_bytes()==UNICODE_OUTPUT.encode(),
                               **diagnose(broker, started, exc, co))
                row['decoded_steps'] = decoded_count(broker.events[started[0]:], coach_tools(role, spec))
                rows.append(row)
        except Exception as exc:
            rows.append(dict(closed=False, decoded_steps=0, file_bytes_exact=False, **diagnose(broker, started, exc)))
        finally:
            if co is not None:
                co.close()
        output.append({'model': model, 'dialogs': rows, 'dialog_denominator': 2,
                       'single_step_decode_rate': sum(r['decoded_steps'] for r in rows) / 8,
                       'closed_loop_rate': sum(r['closed'] for r in rows) / 2,
                       'file_fidelity': len(rows) == 2 and all(r['file_bytes_exact'] for r in rows),
                       **summary(rows, broker), **telemetry(broker)})
        if ctx.ledger.export()['stopped']:
            break
    return output


def imo(ctx, models):
    stage = '2C-P2'
    output = []
    grade_dir = ctx.output / 'imo-grade'
    grade_dir.mkdir()
    grader = Backend(ctx.root, grade_dir, {}, {}, ctx.ledger, enable_task_runtime=False)
    ids = selection(ctx.root, grader)
    for index, model in enumerate(models):
        broker = ctx.broker(stage, model)
        root = ctx.output / f'i{index}'
        co = None
        answers, rows = {}, []
        metrics = {'valid_label_rate': None, 'exact_label_accuracy': None, 'normalized_MAE': None}
        started = mark(broker)
        try:
            routes, g, manifest = workspace(ctx.root, root)
            co = Coordinator(root, broker, *routes['swe'], g, manifest, CoachFixture(),
                             imo_s0=routes['imo_grading'], source_root=ctx.root,
                             native_actor=ctx.root / 'phase2b_rev8_resume/native_executor.py')
            for number, item in enumerate(ids, 1):
                if halted(broker):
                    break
                ctx.progress(step=stage, model=model, item=number)
                started = mark(broker)
                try:
                    result = co._actor('executor', {'domain': 'imo_grading',
                        'task_view': grader.imo.public_task(item).serialize(), 'wall_seconds': 1800})
                    answers[item] = result['answer']
                    rows.append(dict(index=number, **diagnose(broker, started)))
                except Exception as exc:
                    rows.append(dict(index=number, **diagnose(broker, started, exc, co)))
            if len(answers) == 10 and not halted(broker):
                metrics = grader.imo.validation_feedback(grader.grade_imo(ids, answers))
        except Exception as exc:
            rows.append(dict(index=None, **diagnose(broker, started, exc)))
        finally:
            if co:
                co.close()
        times = [r['elapsed_seconds'] for r in rows if r.get('index')]
        output.append({'model': model, 'requested': 10, 'answered': len(answers), 'episodes': rows,
                       'mean_case_seconds': statistics.mean(times) if times else None,
                       **summary(rows, broker), **metrics, **telemetry(broker)})
        if ctx.ledger.export()['stopped']:
            break
    grader.close()
    return output
