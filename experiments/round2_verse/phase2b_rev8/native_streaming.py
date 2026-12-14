"""Read provider SSE inside the trusted proxy; require exact final usage."""
import json
import re
import time


class IncompleteStream(RuntimeError):
    pass


class StreamWallTimeout(TimeoutError):
    pass


def collect_sse(response, max_seconds=1200, started=None):
    began = time.monotonic() if started is None else started
    content, reasoning = [], []
    calls = {}; saw_reasoning = False
    usage = None
    finish = None
    model = None
    identity = None
    chunks = 0
    first = None
    saw_done = False
    def incomplete(message,provider_error=None):
        error=IncompleteStream(message)
        code=provider_error.get('code') if isinstance(provider_error,dict) else None
        error.transport={'stream_chunks':chunks,'first_chunk_ms':first,'usage_observed':usage is not None,
            'finish_observed':finish is not None,'stream_done_seen':saw_done,'failure_reason':message,
            'partial_content_characters':sum(map(len,content)),
            'partial_reasoning_characters':sum(map(len,reasoning)),
            'provider_error_code':code if isinstance(code,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',code) else None}
        return error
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
            raise incomplete('Provider returned an error in SSE',event['error'])
        chunks += 1
        if first is None:
            first = round((time.monotonic() - began) * 1000)
        identity = event.get('id', identity)
        model = event.get('model', model)
        if event.get('usage') is not None:
            usage = event['usage']
        for choice in event.get('choices', []):
            if choice.get('index', 0) != 0:
                raise incomplete('Unexpected multiple completions')
            delta = choice.get('delta', {})
            if delta.get('function_call'):
                raise incomplete('Legacy function_call forbidden')
            if 'reasoning_content' in delta and delta['reasoning_content'] is not None:
                if not isinstance(delta['reasoning_content'], str): raise incomplete('Invalid reasoning fragment')
                saw_reasoning = True
            for call in delta.get('tool_calls') or []:
                index = call.get('index')
                if type(index) is not int or index < 0 or set(call)-{'index','id','type','function'}: raise incomplete('Invalid tool index/fields')
                target = calls.setdefault(index, {'id':'','type':'function','function':{'name':'','arguments':''}})
                if call.get('type','function') != 'function': raise incomplete('Invalid function type')
                if 'id' in call and call['id'] is not None:
                    if not isinstance(call['id'],str): raise incomplete('Invalid ID fragment')
                    target['id'] += call['id']
                function=call.get('function') or {}
                if not isinstance(function,dict) or set(function)-{'name','arguments'}: raise incomplete('Invalid function fragment')
                for field in ('name','arguments'):
                    if function.get(field) is not None:
                        if not isinstance(function[field],str): raise incomplete('Non-string tool fragment')
                        target['function'][field] += function[field]
            if delta.get('content'):
                content.append(delta['content'])
            if delta.get('reasoning_content'):
                reasoning.append(delta['reasoning_content'])
            if choice.get('finish_reason') is not None:
                finish = choice['finish_reason']
    if usage is None or finish is None:
        raise incomplete('Missing exact final usage or completion marker')
    # Some providers close immediately after the usage packet without DONE.
    # Usage + finish are authoritative; DONE is separate transport telemetry.
    if sorted(calls)!=list(range(len(calls))): raise incomplete('Noncontiguous tool indices')
    message={'role':'assistant','content':''.join(content)}
    if saw_reasoning: message['reasoning_content']=''.join(reasoning)
    if calls: message['tool_calls']=[calls[i] for i in sorted(calls)]
    return {'id': identity, 'object': 'chat.completion', 'model': model,
            'choices': [{'index': 0, 'message': message,
                'finish_reason': finish}], 'usage': usage,
            '_transport': {'upstream_stream': True, 'include_usage': True,
                'stream_chunks': chunks, 'first_chunk_ms': first,
                'stream_done_seen': saw_done,
                'reasoning_content_characters': sum(map(len, reasoning))}}
