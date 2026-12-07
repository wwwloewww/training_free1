"""Read provider SSE inside the trusted proxy; require exact final usage."""
import json
import time


class IncompleteStream(RuntimeError):
    pass


class StreamWallTimeout(TimeoutError):
    pass


def collect_sse(response, max_seconds=1200, started=None):
    began = time.monotonic() if started is None else started
    content, reasoning = [], []
    usage = None
    finish = None
    model = None
    identity = None
    chunks = 0
    first = None
    saw_done = False
    for raw in response:
        if time.monotonic() - began > max_seconds:
            error=StreamWallTimeout('Provider stream exceeded bounded wall time')
            error.transport={'stream_chunks':chunks,'first_chunk_ms':first,'usage_observed':usage is not None}
            raise error
        if not raw.startswith(b'data:'):
            continue
        payload = raw[5:].strip()
        if payload == b'[DONE]':
            saw_done = True
            break
        if not payload:
            continue
        event = json.loads(payload)
        if event.get('error'):
            raise IncompleteStream('Provider returned an error in SSE')
        chunks += 1
        if first is None:
            first = round((time.monotonic() - began) * 1000)
        identity = event.get('id', identity)
        model = event.get('model', model)
        if event.get('usage') is not None:
            usage = event['usage']
        for choice in event.get('choices', []):
            if choice.get('index', 0) != 0:
                raise IncompleteStream('Unexpected multiple completions')
            delta = choice.get('delta', {})
            if delta.get('tool_calls') or delta.get('function_call'):
                raise IncompleteStream('Native tools are outside the text-only protocol')
            if delta.get('content'):
                content.append(delta['content'])
            if delta.get('reasoning_content'):
                reasoning.append(delta['reasoning_content'])
            if choice.get('finish_reason') is not None:
                finish = choice['finish_reason']
    if usage is None or finish is None:
        raise IncompleteStream('Missing exact final usage or completion marker')
    # Some providers close immediately after the usage packet without DONE.
    # Usage + finish are authoritative; DONE is separate transport telemetry.
    return {'id': identity, 'object': 'chat.completion', 'model': model,
            'choices': [{'index': 0, 'message': {'role': 'assistant',
                'content': ''.join(content), 'reasoning_content': ''.join(reasoning)},
                'finish_reason': finish}], 'usage': usage,
            '_transport': {'upstream_stream': True, 'include_usage': True,
                'stream_chunks': chunks, 'first_chunk_ms': first,
                'stream_done_seen': saw_done,
                'reasoning_content_characters': sum(map(len, reasoning))}}
