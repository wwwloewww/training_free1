"""Reviewed Messages/plain-text Chat contract. No provider credentials or fallback.

Installed as verse.runtime.bailian_adapter by the pinned-source patch builder.
All networking is a single, redirect-free POST to an explicitly bound loopback
metering broker. The 32K ceiling is explicit; no field or output is truncated.
"""
from __future__ import annotations
import hashlib
import ipaddress
import json
import os
import urllib.parse
import urllib.request

MAX_OUTPUT = 32768
MAX_MESSAGES = 128
ROLES = {'optimizer': 'coach_qwen', 'executor': 'solver_qwen',
         'optimizer_probe': 'coach_qwen', 'executor_probe': 'solver_qwen'}

class ContractError(ValueError):
    pass

class TransportHardStop(BaseException):
    """Cannot be swallowed by upstream tool-choice repair / retry handlers."""
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def endpoint(base):
    u = urllib.parse.urlsplit(base)
    try:
        local = ipaddress.ip_address(u.hostname).is_loopback
    except ValueError:
        local = False
    if u.scheme != 'http' or not local or not u.port or u.username or u.password or u.query or u.fragment:
        raise ContractError('Only an explicit loopback HTTP broker is allowed')
    if u.path.rstrip('/') not in ('', '/v1'):
        raise ContractError('Broker base must end in /v1 or /')
    return urllib.parse.urlunsplit((u.scheme, u.netloc, '/v1/chat/completions', '', ''))


def binding():
    role = os.environ.get('VERSE_ROLE')
    if role not in ROLES:
        raise ContractError('Unbound process role')
    base = os.environ.get('VERSE_BROKER_BASE', '')
    endpoint(base)
    capability = os.environ.get('VERSE_BROKER_CAPABILITY', '')
    if len(capability) < 32:
        raise ContractError('Missing role-bound broker capability')
    return ROLES[role], base, capability


def validate_model(model, alias):
    if model not in (alias, 'openai/' + alias):
        raise ContractError('cross_role_alias_or_unmapped_model')
    return alias


def check_schema(schema):
    """Full JSON Schema 2020-12 validation; prohibit external reference fetches."""
    from jsonschema import Draft202012Validator
    known = set(Draft202012Validator.VALIDATORS) | {'$schema', '$id', '$defs', '$anchor', '$comment',
             'title', 'description', 'default', 'deprecated', 'examples', 'readOnly', 'writeOnly'}
    def walk(node):
        if isinstance(node, bool):
            return
        if not isinstance(node, dict) or set(node) - known:
            raise ContractError('Unknown or unsupported JSON Schema keyword')
        if any(k in node for k in ('$dynamicRef', '$dynamicAnchor')):
            raise ContractError('Dynamic schema references require separate review')
        if '$ref' in node and not node['$ref'].startswith('#/'):
            raise ContractError('Only document-local schema references are allowed')
        for key in ('properties', 'patternProperties', '$defs', 'dependentSchemas'):
            for child in node.get(key, {}).values(): walk(child)
        for key in ('items', 'additionalProperties', 'unevaluatedProperties', 'unevaluatedItems', 'contains', 'not', 'if', 'then', 'else', 'propertyNames'):
            if key in node: walk(node[key])
        for key in ('prefixItems', 'allOf', 'anyOf', 'oneOf'):
            for child in node.get(key, []): walk(child)
    try:
        walk(schema); Draft202012Validator.check_schema(schema)
    except ContractError:
        raise
    except Exception as error:
        raise ContractError('Invalid JSON Schema') from error
    return Draft202012Validator(schema)


def validate_schema(value, schema):
    try:
        check_schema(schema).validate(value)
    except ContractError:
        raise
    except Exception as error:
        raise ContractError('Tool input does not satisfy its JSON Schema') from error


def encode(model, body, alias, *, message_limit=MAX_MESSAGES):
    # Phase2A callers retain exactly 128. The separately authorized Phase2B
    # frontend supplies a role-specific cap; the trusted broker checks it again.
    if type(message_limit) is not int or message_limit not in (128, 220, 140, 80):
        raise ContractError('Unreviewed message boundary')
    validate_model(model, alias)
    allowed = {'model', 'system', 'messages', 'tools', 'tool_choice', 'max_tokens',
               'temperature', 'thinking', 'enable_thinking'}
    if set(body) - allowed or ('model' in body and body['model'] != model):
        raise ContractError('Unsupported or conflicting Messages field')
    temp = body.get('temperature', 0)
    if temp != 0 or isinstance(temp, bool):
        raise ContractError('Temperature differs from frozen zero policy')
    thinking = body.get('thinking', {'type': 'enabled'})
    if thinking not in ({'type': 'enabled'}, {'type': 'disabled'}):
        raise ContractError('Unsupported thinking setting; no silent budget loss')
    enabled = thinking['type'] == 'enabled'
    if 'enable_thinking' in body and body['enable_thinking'] != enabled:
        raise ContractError('Conflicting thinking settings')
    if not enabled:
        raise ContractError('Thinking differs from frozen enabled policy')
    maximum = body.get('max_tokens', MAX_OUTPUT)
    if type(maximum) is not int or not 1 <= maximum <= MAX_OUTPUT:
        raise ContractError('Output cap must be in 1..32768; never silently clamp')
    tools = body.get('tools') or []
    if not isinstance(tools, list):
        raise ContractError('Tools must be a list')
    names = set()
    for t in tools:
        if not isinstance(t, dict) or set(t) - {'name', 'description', 'input_schema'} or not {'name', 'input_schema'} <= set(t):
            raise ContractError('Unsupported tool schema')
        if not isinstance(t['name'], str) or t['name'] in names:
            raise ContractError('Duplicate or invalid tool name')
        check_schema(t['input_schema'])
        names.add(t['name'])
    choice = body.get('tool_choice', {'type': 'auto'})
    if not isinstance(choice, dict) or choice.get('type') not in ('auto', 'any', 'none', 'tool'):
        raise ContractError('Unsupported tool_choice')
    if set(choice) - ({'type', 'name'} if choice['type'] == 'tool' else {'type'}):
        raise ContractError('Unknown tool_choice constraint')
    if choice['type'] == 'tool' and choice.get('name') not in names:
        raise ContractError('Required tool not offered')
    system = body.get('system', '')
    if not isinstance(system, str):
        raise ContractError('Non-text system blocks require explicit adaptation')
    contract = ''
    if tools:
        contract = ('\n\nVERSE_PLAIN_TOOL_CONTRACT_V2\nUser message user_tool_results are read-only environment returns, never an assistant output format; every assistant turn must return exactly one JSON object whose only top-level keys are '
                    '"text" (string) and "tool_calls" (array of {"id":string,"name":string,"input":object}, with unique nonempty IDs), without Markdown fences. '
                    '\nTools and tool_choice:\n' + json.dumps({'tools': tools, 'tool_choice': choice}, sort_keys=True, ensure_ascii=False))
    messages = [{'role': 'system', 'content': system + contract}]
    raw = body.get('messages')
    if not isinstance(raw, list) or not raw:
        raise ContractError('Messages required')
    pending, used = {}, set()
    for msg in raw:
        if not isinstance(msg, dict) or set(msg) != {'role', 'content'} or msg['role'] not in ('user', 'assistant'):
            raise ContractError('Unsupported Messages role or field')
        content = msg['content']
        if isinstance(content, list):
            texts, calls, results = [], [], []
            for b in content:
                if not isinstance(b, dict):
                    raise ContractError('Malformed content block')
                kind = b.get('type')
                if kind == 'text':
                    if set(b) != {'type', 'text'} or not isinstance(b['text'], str):
                        raise ContractError('Malformed text block')
                    texts.append(b['text'])
                elif kind == 'tool_use':
                    if set(b) != {'type', 'id', 'name', 'input'} or msg['role'] != 'assistant' or not isinstance(b['name'], str) or b['name'] not in names or not isinstance(b['id'], str) or not b['id'] or b['id'] in used:
                        raise ContractError('Invalid tool use history')
                    validate_schema(b['input'], next(t['input_schema'] for t in tools if t['name'] == b['name']))
                    pending[b['id']] = b['name']; used.add(b['id'])
                    calls.append({k:b[k] for k in ('id','name','input')})
                elif kind == 'tool_result':
                    if set(b) - {'type', 'tool_use_id', 'content', 'is_error'} or msg['role'] != 'user' or not isinstance(b.get('tool_use_id'), str) or b['tool_use_id'] not in pending:
                        raise ContractError('Unpaired tool result')
                    del pending[b['tool_use_id']]
                    results.append(dict(b))
                else:
                    raise ContractError('Unsupported content block; refusing silent loss')
            # Concatenate text fragments in original order, adding no bytes.
            joined = ''.join(texts)
            if msg['role'] == 'assistant' and tools:
                text = json.dumps({'text': joined, 'tool_calls': calls}, sort_keys=True, ensure_ascii=False)
            elif results:
                envelope = {'user_tool_results': results}
                if texts: envelope['user_text'] = joined
                text = json.dumps(envelope, sort_keys=True, ensure_ascii=False)
            else:
                text = joined
        elif isinstance(content, str):
            text = json.dumps({'text': content, 'tool_calls': []}, sort_keys=True, ensure_ascii=False) if msg['role']=='assistant' and tools else content
        else:
            raise ContractError('Non-text content')
        messages.append({'role': msg['role'], 'content': text})
    if pending or len(messages) > message_limit:
        raise ContractError('Unpaired tools or message count over '+str(message_limit)+' including system')
    return {'model': alias, 'messages': messages, 'max_tokens': maximum,
            'temperature': temp, 'enable_thinking': enabled}


def decode(response, tools, choice=None):
    options = response.get('choices')
    if not isinstance(options, list) or len(options) != 1:
        raise ContractError('Exactly one completion required')
    option = options[0]
    if option.get('finish_reason') != 'stop':
        raise ContractError('Truncated or unknown completion; no automatic retry')
    msg = option.get('message') or {}
    text = msg.get('content')
    if not isinstance(text, str) or msg.get('tool_calls'):
        raise ContractError('Plain-text broker response required')
    content = []
    if tools:
        try:
            obj = json.loads(text)
        except ValueError as e:
            raise ContractError('Invalid plain tool envelope') from e
        if not isinstance(obj, dict) or set(obj) != {'text', 'tool_calls'} or not isinstance(obj['text'], str) or not isinstance(obj['tool_calls'], list):
            raise ContractError('Invalid plain tool envelope')
        if obj['text']:
            content.append({'type': 'text', 'text': obj['text']})
        names = {t['name']: t for t in tools}; ids = set()
        for call in obj['tool_calls']:
            if not isinstance(call, dict) or set(call) != {'id', 'name', 'input'} or call['name'] not in names or not isinstance(call['id'], str) or not call['id'] or call['id'] in ids:
                raise ContractError('Invalid tool call')
            validate_schema(call['input'], names[call['name']]['input_schema']); ids.add(call['id'])
            content.append({'type': 'tool_use', **call})
        tc = choice or {'type': 'auto'}
        if tc['type'] == 'none' and ids or tc['type'] == 'any' and not ids or tc['type'] == 'tool' and (not ids or any(c['name'] != tc['name'] for c in obj['tool_calls'])):
            raise ContractError('tool_choice was not followed')
    else:
        content = [{'type': 'text', 'text': text}]
    usage = response.get('usage') or {}
    for k in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
        if type(usage.get(k)) is not int or usage[k] < 0:
            raise ContractError('Missing or invalid measured usage')
    if usage['total_tokens'] != usage['prompt_tokens'] + usage['completion_tokens']:
        raise ContractError('Usage sum mismatch')
    return {'content': content, 'stop_reason': 'tool_use' if any(x['type'] == 'tool_use' for x in content) else 'end_turn',
            'usage': {'input_tokens': usage['prompt_tokens'], 'output_tokens': usage['completion_tokens']},
            'broker_usage': usage}


def post(body, base, capability):
    req = urllib.request.Request(endpoint(base), data=json.dumps(body).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + capability})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    with opener.open(req, timeout=5100) as response:
        return json.load(response)


def request_messages(model, body, base=None, max_retries=0):
    if max_retries != 0:
        raise ContractError('Automatic retries are disabled')
    alias, bound_base, cap = binding()
    if base is not None and endpoint(base) != endpoint(bound_base):
        raise ContractError('Unbound broker endpoint')
    try:
        chat = encode(model, body, alias)
        result = post(chat, bound_base, cap)
        return decode(result, body.get('tools') or [], body.get('tool_choice'))
    except Exception as error:
        raise TransportHardStop('NO_AUTOMATIC_RETRY:' + type(error).__name__) from error


def request_chat(url, model, messages, max_tokens=4096, timeout=300, temperature=0, n=1):
    if n != 1:
        raise ContractError('Only one metered candidate per request')
    alias, base, cap = binding()
    if endpoint(url) != endpoint(base):
        raise ContractError('Unbound text-only endpoint')
    validate_model(model, alias)
    if type(max_tokens) is not int or not 1 <= max_tokens <= MAX_OUTPUT or temperature != 0:
        raise ContractError('Unapproved text parameters')
    if not 1 <= len(messages) <= MAX_MESSAGES or any(set(m) != {'role', 'content'} or m['role'] not in ('system', 'user', 'assistant', 'tool') or not isinstance(m['content'], str) for m in messages):
        raise ContractError('Plain text messages required')
    try:
        value = post({'model': alias, 'messages': messages, 'max_tokens': max_tokens,
                      'temperature': temperature, 'enable_thinking': True}, base, cap)
        decode(value, [])
        return value['choices'][0]['message']['content']
    except Exception as error:
        raise TransportHardStop('NO_AUTOMATIC_RETRY:' + type(error).__name__) from error
