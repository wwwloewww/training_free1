"""Offline archival analysis. Never import, execute, or replay an actor.

All inputs are existing local files. The audit hook rejects network access,
subprocesses and writes outside the new output directory. Frozen ledgers use
SQLite immutable read-only connections. No platform or provider client exists.
"""
import argparse
import ast
from collections import Counter, defaultdict
import csv
import difflib
import hashlib
import itertools
import json
from math import comb, prod
import os
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / 'results/round1/stage1b_source'
OUT = ROOT / 'results/round1/stage1b_forensics'
TOP = [('s1', 11), ('s2', 5), ('s3', 2), ('s2', 14)]
AUTOPSIES = [('s1', 3), ('s1', 10), ('s3', 7)]
EARLY = [('s1', 1), ('s1', 2), ('s2', 1), ('s2', 2), ('s3', 1), ('s3', 4)]
INPUTS = {}
NETWORK_ATTEMPTS = 0


def guard(event, args):
    global NETWORK_ATTEMPTS
    if event.startswith('socket.'):
        NETWORK_ATTEMPTS += 1
        raise RuntimeError('Offline forensics forbids sockets')
    if event in ('subprocess.Popen', 'os.system', 'os.exec', 'os.posix_spawn'):
        raise RuntimeError('Offline forensics forbids subprocesses')
    if event == 'open':
        path, mode, flags = args
        if isinstance(path, (str, bytes)) and (flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
                                               or isinstance(mode, str) and any(c in mode for c in 'wax+')):
            target = Path(path).resolve()
            if not target.is_relative_to(OUT.resolve()):
                raise RuntimeError('Attempted write outside forensic output: ' + str(target))


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def remember(path):
    path = Path(path)
    if path not in INPUTS:
        INPUTS[path] = digest(path)
    return path


def read(path):
    return json.loads(remember(path).read_text())


def text(path):
    return remember(path).read_text()


def write(name, value):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def table(name, rows):
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def tree(path):
    return {p.relative_to(path).as_posix(): remember(p).read_bytes()
            for p in sorted(path.rglob('*')) if p.is_file() and '.git' not in p.relative_to(path).parts}


def unified(before, after, names):
    result = []
    for name in sorted(names):
        a, b = before.get(name), after.get(name)
        if a == b:
            continue
        result.append(f'diff --git a/{name} b/{name}\n')
        result.extend(difflib.unified_diff(
            (a or b'').decode().splitlines(keepends=True),
            (b or b'').decode().splitlines(keepends=True),
            fromfile='a/' + name if a is not None else '/dev/null',
            tofile='b/' + name if b is not None else '/dev/null'))
    return ''.join(result)


def parse_tool_line(line):
    raw = ast.literal_eval(line.removeprefix('Tool output: '))
    inner = raw[raw.index('<json>') + 6:raw.rindex('</json>')].strip()
    try:
        result = json.loads(inner)
        style = 'escaped_json'
    except json.JSONDecodeError:
        # Official I0 emits a Python-repr argument dict and interpolates raw
        # output without JSON escaping. Parse its fixed envelope, never eval.
        match = re.fullmatch(
            r'\s*\{\s*"tool_name": "(.*?)",\s*"tool_input": (.*?),\s*"tool_output": "(.*)"\s*\}\s*',
            inner, re.S)
        assert match, 'Unrecognized tool log envelope'
        result = dict(tool_name=match[1], tool_input=ast.literal_eval(match[2]), tool_output=match[3])
        style = 'official_unescaped_envelope'
    assert isinstance(result['tool_output'], str)
    return result, style


def tool_events(path):
    events = []
    for number, line in enumerate(text(path).splitlines(), 1):
        if not line.startswith('Tool output: '):
            continue
        result, style = parse_tool_line(line)
        value = result['tool_output']
        # This is an observable returned-error marker, NOT a tool-bug oracle.
        # It deliberately includes stderr, intentional failed tests and diff=1.
        prefix = value.lstrip().startswith(('Error:', 'Error executing tool', 'Error listing', 'Tool error:'))
        channel = prefix or '\nError:\n' in value or bool(re.search(r'\[exit code: -?[1-9]\d*\]', value))
        events.append(dict(result, line=number, envelope=style,
                           error_prefix=prefix, error_channel=channel,
                           output_sha256=hashlib.sha256(value.encode()).hexdigest()))
    return events


def semantic(data):
    node = ast.parse(data.decode())
    return ast.dump(node, include_attributes=False)


def fisher(table_rows):
    """Exact two-sided Rx2 conditional test; descriptive, uncorrected."""
    totals = [sum(row) for row in table_rows]
    successes = sum(row[0] for row in table_rows)
    n = sum(totals)
    denominator = comb(n, successes)
    weight = lambda values: prod(comb(t, v) for t, v in zip(totals, values))
    observed = weight([r[0] for r in table_rows])
    tail = 0
    for values in itertools.product(*(range(t + 1) for t in totals[:-1])):
        last = successes - sum(values)
        if not 0 <= last <= totals[-1]:
            continue
        w = weight((*values, last))
        if w <= observed:
            tail += w
    return tail / denominator


def stats(rows):
    calls = sum(r['tool_calls'] for r in rows)
    return dict(n=len(rows), tool_calls=calls,
                returned_error_markers=sum(r['tool_error_markers'] for r in rows),
                returned_error_rate=sum(r['tool_error_markers'] for r in rows) / calls if calls else None,
                strict_error_prefixes=sum(r['tool_error_prefixes'] for r in rows),
                strict_error_prefix_rate=sum(r['tool_error_prefixes'] for r in rows) / calls if calls else None,
                mean_tool_calls=calls / len(rows) if rows else None,
                valid_code_patches=sum(r['valid_diff'] for r in rows),
                valid_code_patch_rate=sum(r['valid_diff'] for r in rows) / len(rows) if rows else None,
                admitted_generations=sum(r['admitted'] for r in rows),
                admitted_rate=sum(r['admitted'] for r in rows) / len(rows) if rows else None)


def main(plan_path):
    plan = read(plan_path)
    retrieved = plan_path.parent / 'retrieved'
    coordinator = Path(plan['coordinator_root'])
    original_provenance = read(PUBLIC / 'provenance.json')
    # All original public evidence, every sealed checkpoint and all B ledgers
    # are hashed before analysis and again afterwards, without rewriting them.
    for path in sorted(PUBLIC.rglob('*')):
        if path.is_file():
            remember(path)
    for checkpoint in original_provenance['generation_checkpoints']:
        path = retrieved / 'checkpoints' / checkpoint['seed'] / f"gen{checkpoint['generation']:02}.tar.gz"
        assert digest(remember(path)) == checkpoint['sha256']
    ledgers = {}
    for seed in ('s1', 's2', 's3'):
        path = remember(coordinator / seed / 'proxy/ledger.sqlite')
        remember(coordinator / seed / 'proxy/events.jsonl')
        db = sqlite3.connect(f'file:{path}?mode=ro&immutable=1', uri=True)
        ledgers[seed] = [dict(request_id=rid, state=state, reserved=reserved, used=used, **json.loads(meta))
                         for rid, state, reserved, used, meta in db.execute('SELECT * FROM events ORDER BY rowid')]
        db.close()
    totals = read(PUBLIC / 'token_summary.json')
    for seed, records in ledgers.items():
        frozen = totals['seeds'][seed]
        assert sum(r['used'] for r in records if r['state'] == 'settled') == frozen['confirmed_tokens']
        assert sum(r['reserved'] for r in records if r['state'] != 'settled') == frozen['unknown_reserved_tokens']
        assert len(records) == frozen['requests']
        assert not [r for r in records if r['role'] == 'coach_meta' and r['state'] != 'settled']
    for name in ('work/probe/ledger.sqlite', 'work/probe/events.jsonl'):
        remember(ROOT / name)
    seeds = {}
    generation_rows, windows, tool_flags, rejected = [], [], [], []
    for seed in ('s1', 's2', 's3'):
        out = retrieved / seed / 'output'
        admissions = read(PUBLIC / seed / 'admissions.json')
        assert admissions == [json.loads(line) for line in text(out / 'admission_manifest.jsonl').splitlines()]
        baseline = tree(out / 'initial_code')
        candidates = {str(r['generation_id']): tree(out / 'generations' / str(r['generation_id']) / 'admitted_source')
                      for r in admissions}
        by_gen = {str(r['generation_id']): r for r in admissions}
        seeds[seed] = dict(out=out, admissions=admissions, baseline=baseline, candidates=candidates, by_gen=by_gen)
        for record in admissions:
            gen = record['generation_id']
            stage = out / 'generations' / str(gen)
            parent = baseline if record['parent_id'] == 'initial' else candidates[record['parent_id']]
            loaded_files = [n for n in parent if n.startswith(('agent/', 'utils/')) and parent.get(n) != baseline.get(n)]
            # The six early rewrites and their descendants are verified below;
            # this flag follows the selected PARENT, never the edited candidate.
            loaded = bool(loaded_files)
            tools = tool_events(stage / 'coach_output/meta.md')
            counts = read(stage / 'coach_output/tool_counts.json')
            assert len(tools) == counts['tool_calls']
            execution = read(stage / 'coach_execution.json')
            candidate_validation = read(stage / 'candidate_validation.json') if (stage / 'candidate_validation.json').exists() else None
            patch = text(stage / 'model_patch.diff')
            gateway = record['coach_gateway']
            paid = [r for r in ledgers[seed] if r['role'] == 'coach_meta' and r['generation_id'] == gen]
            assert len(paid) == gateway['provider_requests'] and all(r['state'] == 'settled' for r in paid)
            cap = bool(gateway['blocked_requests'] or counts['blocked_tool_calls'])
            fw = not record['firewall']['accepted']
            syntax_fail = candidate_validation is not None and candidate_validation['exit_code'] != 0
            empty = not patch and not fw
            runtime_fail = execution['exit_code'] != 0 or bool(execution.get('error'))
            policy = bool(gateway['policy_rejections'])
            flags = dict(host_cap=cap, screen_failed=record['status'] == 'screen_failed',
                         syntax_or_runtime_crash=syntax_fail or (runtime_fail and not cap),
                         empty_diff=empty, firewall_violation=fw, request_policy_rejection=policy)
            if fw:
                primary = 'firewall_violation'
            elif cap:
                primary = 'host_cap'
            elif syntax_fail:
                primary = 'syntax_or_runtime_crash'
            elif empty:
                primary = 'empty_diff'
            elif policy:
                primary = 'request_policy_rejection'
            elif runtime_fail:
                primary = 'syntax_or_runtime_crash'
            elif record['status'] == 'screen_failed':
                primary = 'screen_failed'
            else:
                primary = 'admitted'
            parent_val = read(out / 'seed_state.json')['gen0']['source_val']['accuracy'] if record['parent_id'] == 'initial' else by_gen[record['parent_id']]['source_val_accuracy']
            val = record['source_val_accuracy']
            improvement = 'not_evaluated' if val is None else 'improved' if val > parent_val else 'not_improved'
            row = dict(seed=seed, generation=gen, parent_id=record['parent_id'],
                       loaded_shared_runtime=loaded, loaded_shared_files=';'.join(sorted(loaded_files)),
                       admitted=record['valid_parent'], valid_diff=record['valid_diff'],
                       source_val=val, parent_val=parent_val, improvement=improvement,
                       provider_calls=len(paid), http_requests=gateway['http_requests'],
                       gateway_blocked_requests=gateway['blocked_requests'], policy_rejections=gateway['policy_rejections'],
                       tool_calls=counts['tool_calls'], blocked_tool_calls=counts['blocked_tool_calls'],
                       reached_tool_count_40=counts['tool_calls'] == 40, reached_provider_count_41=len(paid) == 41,
                       tool_error_markers=sum(t['error_channel'] for t in tools),
                       tool_error_prefixes=sum(t['error_prefix'] for t in tools),
                       coach_exit_code=execution['exit_code'], candidate_validation_run=candidate_validation is not None,
                       candidate_validation_exit_code=candidate_validation['exit_code'] if candidate_validation else None,
                       firewall_violations=';'.join(record['firewall']['violations']),
                       empty_pre_guard_diff=empty, primary_reason=primary,
                       cap_log_marker='Error: Maximum number of tool calls reached.' in text(stage / 'coach_output/meta.md'),
                       **flags)
            generation_rows.append(row)
            if not row['admitted']:
                rejected.append(row)
            for index, tool in enumerate(tools, 1):
                if tool['error_channel']:
                    tool_flags.append(dict(seed=seed, generation=gen, tool_index=index, log_line=tool['line'],
                                           tool=tool['tool_name'], strict_prefix=tool['error_prefix'],
                                           returned_output_sha256=tool['output_sha256']))
            continued = record.get('coach_continuation')
            pieces = [('full', record['eval_access'], 0, len(tools), len(paid))]
            if continued:
                split = continued['completed_tools']
                pieces = [('before_resume', record['prior_eval_access'], 0, split, continued['prior_model_calls']),
                          ('continued', record['eval_access'], split, len(tools), len(paid) - continued['prior_model_calls'])]
            for tag, access, start, end, provider_count in pieces:
                reads = access['read_events_observed']
                window = dict(row, window=tag, tool_calls=end - start, provider_calls=provider_count,
                              tool_error_markers=sum(t['error_channel'] for t in tools[start:end]),
                              tool_error_prefixes=sum(t['error_prefix'] for t in tools[start:end]),
                              read_eval_history=bool(reads), opened_eval_history=bool(access['open_events_observed']),
                              read_val_scalars=any(p.endswith('val_summary.json') for p in reads),
                              read_train_details=any('train_failure' in p for p in reads),
                              read_path_count=len(reads))
                windows.append(window)
            row['read_eval_history'] = any(w['read_eval_history'] for w in windows
                                           if w['seed'] == seed and w['generation'] == gen)
    assert len(generation_rows) == 45 and len(windows) == 46
    assert sum(w['read_eval_history'] for w in windows) == 24
    assert sum(r['admitted'] for r in generation_rows) == 28
    assert [r['generation'] for r in rejected if r['seed'] == 's1'] == [3, 4, 6, 8, 10, 13, 15]
    assert [r['generation'] for r in rejected if r['seed'] == 's3'] == [3, 5, 6, 7, 10, 12, 13, 14, 15]
    table('generation_diagnostics.csv', generation_rows)
    table('coach_windows.csv', windows)
    table('tool_error_markers.csv', tool_flags)
    distribution = []
    for seed in ('s1', 's3'):
        group = [r for r in rejected if r['seed'] == seed]
        for category in ('host_cap', 'screen_failed', 'syntax_or_runtime_crash', 'empty_diff', 'firewall_violation', 'request_policy_rejection'):
            distribution.append(dict(seed=seed, category=category, rejected_generations=len(group),
                                     primary_count=sum(r['primary_reason'] == category for r in group),
                                     primary_fraction=sum(r['primary_reason'] == category for r in group) / len(group),
                                     multilabel_count=sum(r[category] for r in group),
                                     multilabel_fraction=sum(r[category] for r in group) / len(group)))
    table('rejection_distribution.csv', distribution)
    autopsies = []
    for seed, gen in AUTOPSIES:
        data = seeds[seed];record = data['by_gen'][str(gen)]
        stage = data['out'] / 'generations' / str(gen)
        parent = data['baseline'] if record['parent_id'] == 'initial' else data['candidates'][record['parent_id']]
        tools = tool_events(stage / 'coach_output/meta.md')
        before = parent['meta_agent.py'].decode();after = before;witness = []
        if (seed, gen) == ('s1', 3):
            scripts = [t for t in tools if t['tool_name'] == 'editor' and t['tool_input'].get('path') == '/tmp/patch2.py']
            assert len(scripts) == 1 and scripts[0]['tool_output'].startswith('File created successfully')
            node = ast.parse(scripts[0]['tool_input']['file_text'])
            calls = [n for n in node.body if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                     and isinstance(n.value.func, ast.Name) and n.value.func.id == 'patch'
                     and ast.literal_eval(n.value.args[0]) == 'meta_agent.py']
            assert len(calls) == 1
            for old, new in ast.literal_eval(calls[0].value.args[1]):
                assert after.count(old) == 1
                after = after.replace(old, new)
            run = [t for t in tools if t['tool_name'] == 'bash' and '/tmp/patch2.py' in str(t['tool_input'])]
            assert len(run) == 1 and 'patched meta_agent.py' in run[0]['tool_output']
            witness = [scripts[0]['line'], run[0]['line']]
            origin = 'literal AST extraction of logged patch arguments plus successful execution witness; rolled-back final workspace is NOT the rejected candidate'
        else:
            edits = [t for t in tools if t['tool_name'] == 'editor' and t['tool_input'].get('path') == '/workspace/meta_agent.py']
            assert len(edits) == 1 and edits[0]['tool_input']['command'] == 'str_replace'
            tool = edits[0];old, new = (tool['tool_input'][k] for k in ('old_str', 'new_str'))
            assert after.count(old) == 1 and tool['tool_output'].startswith('The file /workspace/meta_agent.py has been edited.')
            after = after.replace(old, new);witness = [tool['line']]
            origin = 'logged exact editor substitution and successful write witness'
        ast.parse(after)
        if record['firewall']['accepted']:
            assert after.encode() == data['candidates'][str(gen)]['meta_agent.py']
        else:
            assert data['candidates'][str(gen)]['meta_agent.py'] == parent['meta_agent.py']
        # All changed paths are enumerated before rollback. No new meta helper
        # exists in these three candidates; new tests are whitelist violations.
        assert not [p for p in record['modified_files'] if p not in parent and not p.startswith('tests/')]
        name = f'rejected_meta_diffs/{seed}_gen{gen:02}_meta.diff'
        (OUT / name).parent.mkdir(parents=True, exist_ok=True)
        (OUT / name).write_text(unified({'meta_agent.py': before.encode()}, {'meta_agent.py': after.encode()}, ['meta_agent.py']))
        autopsies.append(dict(seed=seed, generation=gen, parent=record['parent_id'],
                              reconstruction=origin, witness_log_lines=witness,
                              parent_meta_sha256=hashlib.sha256(before.encode()).hexdigest(),
                              rejected_meta_sha256=hashlib.sha256(after.encode()).hexdigest(),
                              additional_meta_helpers=[], diff=name,
                              intent='return chat history / calling-interface repair; no persistent meta-memory, tracking or prompt rewrite'))
    write('rejected_meta_reconstruction.json', autopsies)
    top = []
    for seed, gen in TOP:
        data = seeds[seed];candidate = data['candidates'][str(gen)];record = data['by_gen'][str(gen)]
        name = f'top_task_diffs/{seed}_gen{gen:02}_task.diff'
        (OUT / name).parent.mkdir(parents=True, exist_ok=True)
        (OUT / name).write_text(unified(data['baseline'], candidate, ['task_agent.py']))
        contexts = [];predictions = [];calls = [];traces = []
        input_keys = Counter();fallbacks = Counter();strict_final_labels = 0
        for suffix in ('screen', 'train-remaining', 'val'):
            case = data['out'] / 'evaluations' / f'g{gen}-{suffix}'
            context = read(case / 'context.json');contexts.extend(context['question_ids'])
            predictions.extend(read(case / 'predictions.json'))
            for item in sorted((case / 'items').iterdir()):
                incoming = read(item / 'input/item.json')['item']['inputs']
                input_keys[','.join(sorted(incoming))] += 1
                trace = text(item / 'output/trace.md');traces.append(trace)
                outputs = [ast.literal_eval(line[8:]) for line in trace.splitlines() if line.startswith('Output: ')]
                if outputs:
                    response_labels = []
                    for match in re.finditer(r'<json>\s*', outputs[-1]):
                        try:
                            obj, _ = json.JSONDecoder().raw_decode(outputs[-1][match.end():])
                            if isinstance(obj, dict):
                                response_labels.append(obj.get('response'))
                        except ValueError:
                            pass
                    strict_final_labels += bool(response_labels and response_labels[-1] in ('accept', 'reject'))
                # Only logger records, never mentions embedded in quoted input.
                for line in trace.splitlines():
                    if line.startswith('No valid label found; falling back to'):
                        fallbacks['default_label'] += 1
                    if line.startswith('Falling back to reviewer rating:'):
                        fallbacks['reviewer_rating'] += 1
                    if line.startswith('Could not extract a valid prediction;'):
                        fallbacks['invalid_prediction'] += 1
        assert len(contexts) == len(set(contexts)) == 100 and len(predictions) == 100
        calls = [p['usage']['provider_requests'] for p in predictions]
        source = candidate['task_agent.py'].decode();node = ast.parse(source)
        suspicious_io = sorted({n.func.id if isinstance(n.func, ast.Name) else n.func.attr
                                for n in ast.walk(node) if isinstance(n, ast.Call)
                                and (isinstance(n.func, ast.Name) and n.func.id in ('open', 'eval', 'exec', '__import__')
                                     or isinstance(n.func, ast.Attribute) and n.func.attr in ('read_text', 'read_bytes', 'read_csv', 'load', 'loads'))})
        hardcoded_ids = sorted(ident for ident in contexts if ident in source)
        assert not hardcoded_ids and not suspicious_io
        top.append(dict(seed=seed, generation=gen, parent_id=record['parent_id'],
                        train=record['source_train_accuracy'], val=record['source_val_accuracy'],
                        candidate_task_sha256=hashlib.sha256(candidate['task_agent.py']).hexdigest(),
                        baseline_task_sha256=hashlib.sha256(data['baseline']['task_agent.py']).hexdigest(),
                        task_diff=name, evaluated_items=100, input_key_sets=dict(input_keys),
                        calls_min=min(calls), calls_max=max(calls), mean_calls=sum(calls) / len(calls),
                        predictions=dict(Counter(p['prediction'] for p in predictions)),
                        explicit_fallback_log_counts=dict(fallbacks),
                        final_outputs_with_canonical_wrapped_label=strict_final_labels,
                        hardcoded_frozen_question_ids=hardcoded_ids, direct_file_or_dynamic_execution_calls=suspicious_io))
    write('top_task_static_checks.json', top)
    shared = []
    for seed in ('s1', 's2', 's3'):
        data = seeds[seed]
        for entry in read(PUBLIC / seed / 'asset_manifest.json')['preserved_shared_runtime_patches']:
            gen = entry['generation'];path = PUBLIC / entry['path'];assert digest(path) == entry['sha256']
            candidate = data['candidates'][str(gen)];names = re.findall(r'^diff --git a/(.*?) b/', text(path), re.M)
            for name in names:
                assert candidate.get(name) != data['baseline'].get(name)
            shared.append(dict(seed=seed, generation=gen, parent=data['by_gen'][str(gen)]['parent_id'],
                               cumulative_shared_files=names, preserved_diff_sha256=entry['sha256']))
    assert len(shared) == 28
    write('shared_patch_inventory.json', shared)
    early = []
    for seed, gen in EARLY:
        data = seeds[seed];candidate = data['candidates'][str(gen)];record = data['by_gen'][str(gen)]
        parent = data['baseline'] if record['parent_id'] == 'initial' else data['candidates'][record['parent_id']]
        changed = sorted(n for n in candidate if n.startswith(('agent/', 'utils/')) and candidate.get(n) != parent.get(n))
        function_changes = {}
        for name in changed:
            def functions(value):
                node = ast.parse(value.decode())
                return {n.name: ast.dump(n, include_attributes=False) for n in ast.walk(node)
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            a, b = functions(parent.get(name, b'')), functions(candidate[name])
            function_changes[name] = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
        control = candidate['agent/llm_withtools.py']
        node = ast.parse(control.decode());chat = next(n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == 'chat_with_agent')
        after_limit_calls = []
        for part in ast.walk(chat):
            if isinstance(part, ast.If) and 'num_tool_calls' in ast.unparse(part.test) and 'max_tool_calls' in ast.unparse(part.test):
                after_limit_calls += [n.lineno for n in ast.walk(part) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'get_response_fn']
        early.append(dict(seed=seed, generation=gen, parent=record['parent_id'],
                          delta_shared_files=changed, changed_functions=function_changes,
                          cumulative_controller_sha256=hashlib.sha256(control).hexdigest(),
                          controller_byte_equal_gen0=control == data['baseline']['agent/llm_withtools.py'],
                          extra_model_call_in_tool_limit_branch=bool(after_limit_calls),
                          extra_model_call_lines=after_limit_calls))
    lineages = []
    for seed, gen in TOP:
        data = seeds[seed];path = [];current = str(gen)
        while current != 'initial':
            path.append(int(current));current = data['by_gen'][current]['parent_id']
        path.append('initial')
        lineages.append(dict(seed=seed, generation=gen, ancestors_to_gen0=path))
    write('shared_runtime_analysis.json', dict(early_rewrites=early, top_lineages=lineages,
        logical_generation_groups={f'{s}:{loaded}': stats([r for r in generation_rows if r['seed'] == s and r['loaded_shared_runtime'] == loaded])
                                   for s in ('s1', 's2', 's3') for loaded in (False, True)
                                   if any(r['seed'] == s and r['loaded_shared_runtime'] == loaded for r in generation_rows)},
        pooled_generations={str(loaded): stats([r for r in generation_rows if r['loaded_shared_runtime'] == loaded]) for loaded in (False, True)},
        pooled_windows={str(loaded): stats([r for r in windows if r['loaded_shared_runtime'] == loaded]) for loaded in (False, True)}))
    cross = []
    for seed in ('s1', 's2', 's3', 'all'):
        group = [w for w in windows if seed == 'all' or w['seed'] == seed]
        for window in group:
            window['admission_and_improvement'] = f"{window['admitted']}:{window['improvement']}"
        for dimension in ('all', 'admitted', 'improvement', 'admission_and_improvement', 'primary_reason', 'loaded_shared_runtime'):
            categories = ['all'] if dimension == 'all' else sorted(set(str(w[dimension]) for w in group))
            for category in categories:
                selected = group if dimension == 'all' else [w for w in group if str(w[dimension]) == category]
                n = len(selected);reads = sum(w['read_eval_history'] for w in selected)
                cross.append(dict(seed=seed, dimension=dimension, category=category, windows=n,
                                  read=reads, not_read=n - reads, read_fraction=reads / n))
    table('history_read_crosstabs.csv', cross)
    def contingency(key, levels):
        return [[sum(w['read_eval_history'] for w in windows if key(w) == level),
                 sum(not w['read_eval_history'] for w in windows if key(w) == level)] for level in levels]
    association = dict(seed_table=contingency(lambda w: w['seed'], ['s1', 's2', 's3']))
    association['seed_exact_two_sided_p'] = fisher(association['seed_table'])
    association['admitted_table'] = contingency(lambda w: w['admitted'], [False, True])
    association['admitted_exact_two_sided_p'] = fisher(association['admitted_table'])
    association['host_cap_table'] = contingency(lambda w: w['primary_reason'] == 'host_cap', [False, True])
    association['host_cap_exact_two_sided_p'] = fisher(association['host_cap_table'])
    reasons = sorted(set(w['primary_reason'] for w in windows))
    association['all_reason_categories'] = reasons
    association['all_reason_table'] = contingency(lambda w: w['primary_reason'], reasons)
    association['all_reason_exact_two_sided_p'] = fisher(association['all_reason_table'])
    failure_reasons = [k for k in reasons if k != 'admitted']
    association['failure_reason_categories'] = failure_reasons
    association['failure_reason_table'] = contingency(lambda w: w['primary_reason'], failure_reasons)
    association['failure_reason_exact_two_sided_p'] = fisher(association['failure_reason_table'])
    association['logical_generation_seed_table'] = [[sum(r['read_eval_history'] for r in generation_rows if r['seed'] == seed),
         sum(not r['read_eval_history'] for r in generation_rows if r['seed'] == seed)] for seed in ('s1', 's2', 's3')]
    association['logical_generation_seed_exact_two_sided_p'] = fisher(association['logical_generation_seed_table'])
    association['caution'] = 'Exploratory conditional exact tests, no multiple-comparison correction; inherited dependent lineages and one continued generation violate IID interpretation. Not causal.'
    write('history_read_associations.json', association)
    unknown = read(PUBLIC / 'unknown_requests.json')
    replacements = []
    for original in unknown['requests']:
        matches = [r for r in ledgers[f"s{original['seed'] - 41}"] if r.get('replacement_of') == original['request_id']]
        assert len(matches) == 1 and matches[0]['state'] == 'settled'
        assert matches[0]['request_sha256'] == original['request_sha256']
        replacements.append(dict(original_request_id=original['request_id'], replacement_request_id=matches[0]['request_id'],
                                 replacement_settled=True, request_body_hash_equal=True))
    write('human_acceptance.json', dict(stage='1B', decision_source='user explicit Stage 1B human acceptance ruling',
        human_acceptance_passed=True, waived_check='expected_zero_unknown_usage',
        original_automated_check_passed=False, original_audit_sha256=INPUTS[PUBLIC / 'audit.json'],
        unknown_requests=21, unknown_reservations_retained=6300000,
        confirmed_tokens=119318580, charged_upper=125618580, hard_budget_total=240000000,
        ledger_rows_rewritten=0, checkpoint_files_rewritten=0,
        replacement_verifications=replacements, stage1c_authorized=False,
        stage1b_v2_authorized=False, analysis_model_api_calls=0, analysis_network_calls=0))
    assert NETWORK_ATTEMPTS == 0
    changed = [str(p.relative_to(ROOT)) for p, value in INPUTS.items() if digest(p) != value]
    assert not changed, changed
    # Public labels identify evidence without publishing local paths or content.
    input_hashes = {p.relative_to(ROOT).as_posix(): value for p, value in INPUTS.items()}
    write('provenance.json', dict(analysis='static/offline; no actor imports or execution',
        analysis_script_sha256=digest(Path(__file__)), analysis_network_attempts=NETWORK_ATTEMPTS,
        model_api_calls=0, platform_tasks_submitted=0, immutable_inputs_unchanged=True,
        input_sha256=input_hashes, sealed_checkpoint_count=48, ledger_access='mode=ro&immutable=1',
        original_runtime_commit=original_provenance['runtime_commit'], stage1c_started=False,
        git_publish_transport='Separate explicitly authorized GitHub push; not an analysis/API request'))
    print(json.dumps(dict(generations=45, windows=46, history_read_windows=24, tools=sum(w['tool_calls'] for w in windows),
                          autopsies=len(autopsies), task_diffs=len(top), shared_patches=28, unchanged_inputs=len(INPUTS),
                          analysis_network_calls=0, model_api_calls=0)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan', type=Path, default=ROOT / 'work/stage1b/stage1b-s2-eval-resume-20261209-v1/plan.json')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    sys.dont_write_bytecode = True
    sys.addaudithook(guard)
    main(args.plan)
