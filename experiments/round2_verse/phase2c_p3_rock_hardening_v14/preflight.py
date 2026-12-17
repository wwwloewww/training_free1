"""Serial native-tool checks using the frozen codec and a closed command vocabulary."""
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from .policy import AUTH, MODEL, STAGE
    from .provider import ProbeBroker, TemperatureRejected, ALIASES
    from ..phase2b_rev8_resume.codec import encode, decode
else:
    from policy import AUTH, MODEL, STAGE
    from provider import ProbeBroker, TemperatureRejected, ALIASES
    from phase2b_rev8_resume.codec import encode, decode


def fixture(index):
    content = ('alpha\n雪 λ\n', 'café 🌙\nline two\n\n')[index]
    return "printf '%s' '" + content + "' > probe.txt", content.encode()


def check_call(broker, label, history):
    from phase2b_rev8_resume.native_executor import _EXECUTOR_TOOLS
    cap = broker.issue('executor', http_cap=1)
    broker.tag_capability(cap, label)
    req = encode('executor', ALIASES['executor'], dict(messages=history, tools=_EXECUTOR_TOOLS,
                                                       temperature=0, max_tokens=4096))
    value = broker.dispatch(cap, req)
    if value['usage']['prompt_tokens'] <= 0 or value['usage']['completion_tokens'] <= 0:
        raise ValueError('Empty usage')
    return decode(value, _EXECUTOR_TOOLS)


def dialog(broker, index):
    command, expected = fixture(index)
    history = [dict(role='user', content=(
        'Perform a native tools test. First call bash once with this exact literal command, '
        'including embedded newlines. After the successful byte verification call submit with {}. '
        'No other actions.\n' + command))]
    label = f'a-dialog-{index}'
    first = check_call(broker, label, history)
    tool, = [item for item in first['content'] if item['type'] == 'tool_use']
    if tool['name'] != 'bash' or tool['input'] != {'command': command}:
        raise ValueError('Command fidelity')
    reasoning = first.get('reasoning_content')
    if not reasoning:
        raise ValueError('Missing reasoning')
    with tempfile.TemporaryDirectory() as directory:
        # Execute only the fixed fixture after equality, never arbitrary model code.
        subprocess.run(['/bin/bash', '--noprofile', '--norc', '-c', command], cwd=directory,
                       env={'LC_ALL': 'C'}, timeout=5, check=True)
        actual = (Path(directory) / 'probe.txt').read_bytes()
        if actual != expected:
            raise ValueError('File fidelity')
    history.extend([dict(role='assistant', content=first['content'], reasoning_content=reasoning),
                    dict(role='user', content=[dict(type='tool_result', tool_use_id=tool['id'],
                                                    content='Exit 0. Exact file bytes verified. Submit now.')])])
    second = check_call(broker, label, history)
    sent = broker.events[-1]['request']['messages']
    if sent[-2].get('reasoning_content') != reasoning or sent[-1]['tool_call_id'] != tool['id']:
        raise ValueError('History fidelity')
    submit, = [item for item in second['content'] if item['type'] == 'tool_use']
    if submit['name'] != 'submit' or submit['input'] or submit['id'] == tool['id']:
        raise ValueError('Invalid submit')
    return dict(index=index, bash=True, submit=True, bytes=len(actual), file_sha256=sha256(actual).hexdigest(),
                exact_utf8=True, trailing_lfs=len(actual)-len(actual.rstrip(b'\n')),
                upstream_temperature=broker.upstream_temperature, reasoning_preserved=True)


def telemetry(event, row):
    response = event.get('response', {})
    transport = response.get('_transport') or event.get('transport') or {}
    finish = response.get('choices', [{}])[0].get('finish_reason')
    return dict(episode=event['episode_id'], upstream_temperature=event['upstream_temperature'],
                usage_observed=bool(response.get('usage') or transport.get('usage_observed')),
                temperature_waiver_used=event['temperature_waiver_used'], state=row['state'],
                outcome=event.get('outcome', event.get('error_type', 'ok')), http_status=event.get('http_status'),
                diagnostic=event.get('diagnostic'), model_match=response.get('model') == MODEL,
                finish_reason=finish if finish in (None, 'stop', 'tool_calls', 'length', 'content_filter') else 'other',
                tokens=row['used'], reserved=row['reserved'], preflight_bound=row['preflight_bound'],
                elapsed_seconds=round(event['latency_seconds'], 3), wire_sha256=row['wire_sha256'],
                sse_sha256=event.get('sse_sha256'), **{k:transport.get(k) for k in (
                    'stream_chunks', 'first_chunk_ms', 'stream_done_seen', 'reasoning_content_characters',
                    'failure_reason')},
                usage={k:row.get('usage', {}).get(k) for k in ('prompt_tokens','completion_tokens','total_tokens')})


def run_preflight(ctx):
    broker = ProbeBroker(ctx.ledger, stage=STAGE, model=MODEL, base_url=ctx.cfg['base_url'],
                         api_concurrency_cap=AUTH['preflight_concurrency_cap'],
                         key=ctx.key, rawdir=ctx.output / 'provider-responses', approval=ctx.approval)
    result = dict(status='failed', model=MODEL, dialogs=[], role_temperature=0,
                  min_request_interval=AUTH['min_request_interval'], api_concurrency_cap=1,
                  max_tokens=4096, enable_thinking=True, stream=True, include_usage=True,
                  cap=AUTH['preflight_cap'], temperature_zero_accepted=False)
    tiny = [dict(role='user', content='Reply OK. No tool call needed.')]
    try:
        try:
            check_call(broker, 'a-check', tiny)
            result['temperature_zero_accepted'] = True
        except TemperatureRejected:
            check_call(broker, 'a-waiver', tiny)
        for index in range(2):
            result['dialogs'].append(dialog(broker, index))
        if broker.halted() or ctx.ledger.export()['confirmed_tokens'] > AUTH['preflight_cap']:
            raise RuntimeError('Stage A ledger stopped')
        result['status'] = 'passed'
    except Exception as error:
        result['failure'] = type(error).__name__
        if type(error) is ValueError and str(error) in (
                'Command fidelity', 'Missing reasoning', 'File fidelity', 'History fidelity',
                'Invalid submit', 'Empty usage'):
            result['failure'] = str(error)
    finally:
        broker.finish()
    evidence = ctx.ledger.export()
    rows = evidence['events']
    events = [telemetry(event, row) for event, row in zip(broker.events, rows, strict=True)]
    if result['status'] == 'failed' and events:
        last = events[-1]
        if last['finish_reason'] == 'length':
            result['failure'] = 'finish_reason=length (max_tokens=4096)'
        elif last['diagnostic'] or last['failure_reason']:
            result['failure'] = last['diagnostic'] or last['failure_reason']
        elif last['finish_reason'] and not last['model_match']:
            result['failure'] = 'response model mismatch'
    result.update(upstream_temperature=broker.upstream_temperature, temperature_waiver_used=broker.upstream_temperature == 1,
                  events=events, calls=len(rows), tokens=evidence['confirmed_tokens'],
                  unknown_requests=evidence['unknown_requests'], bound_violations=sum(
                      r['state'] == 'bound_violation' or (r['used'] or 0) > r['preflight_bound'] for r in rows))
    return result
