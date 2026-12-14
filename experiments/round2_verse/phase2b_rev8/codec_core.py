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


# Native implementation follows; legacy text parser is never imported.
PROTOCOL = 'VERSE_NATIVE_OPENAI_TOOLS_V1'


def strict_json(text):
    def pairs(rows):
        out = {}
        for key, value in rows:
            if key in out: raise ContractError('Duplicate JSON key')
            out[key] = value
        return out
    try:
        return json.loads(text, object_pairs_hook=pairs,
                          parse_constant=lambda x: (_ for _ in ()).throw(ContractError('Nonfinite JSON')))
    except (ValueError, TypeError) as error:
        raise ContractError('Invalid JSON arguments; no repair') from error


def native_choice(value=None):
    if value is None: return 'auto'
    if isinstance(value, dict) and set(value) == {'type'}: value = value['type']
    if value not in ('auto', 'none'):
        raise ContractError('Thinking requires auto/none; forced tool choice forbidden')
    return value


def native_tools(tools):
    if not isinstance(tools, list): raise ContractError('Tools must be a list')
    result = []; names = set()
    for tool in tools:
        if not isinstance(tool, dict) or set(tool) - {'name','description','input_schema'} or not {'name','input_schema'} <= set(tool):
            raise ContractError('Unsupported tool definition')
        name = tool['name']; description = tool.get('description', '')
        if not isinstance(name, str) or not name or name in names or not isinstance(description, str):
            raise ContractError('Duplicate or invalid tool name/description')
        check_schema(tool['input_schema']); names.add(name)
        result.append({'type':'function','function':{'name':name,'description':description,'parameters':tool['input_schema']}})
    return result


def validate_wire(messages, tools, choice='auto'):
    native_choice(choice)
    definitions = {}
    for tool in tools:
        if not isinstance(tool,dict) or set(tool)!={'type','function'} or tool['type']!='function': raise ContractError('Native function required')
        f=tool['function']
        if not isinstance(f,dict) or set(f)!={'name','description','parameters'} or not isinstance(f['name'],str) or not f['name'] or f['name'] in definitions or not isinstance(f['description'],str): raise ContractError('Invalid native function')
        check_schema(f['parameters']); definitions[f['name']]=f['parameters']
    pending=[]; seen=set()
    for message in messages:
        if not isinstance(message,dict): raise ContractError('Message object required')
        role=message.get('role')
        if pending and role!='tool': raise ContractError('Tool results must immediately follow assistant')
        if role=='tool':
            if set(message)!={'role','content','tool_call_id'} or not pending or message['tool_call_id']!=pending.pop(0) or not isinstance(message['content'],str): raise ContractError('Tool ID order/pairing mismatch')
        elif role=='assistant':
            if set(message)-{'role','content','tool_calls','reasoning_content'} or not isinstance(message.get('content'),(str,type(None))): raise ContractError('Invalid assistant message')
            if 'reasoning_content' in message and not isinstance(message['reasoning_content'],str): raise ContractError('Reasoning must be exact text')
            calls=message.get('tool_calls',[])
            if not isinstance(calls,list): raise ContractError('Tool calls array required')
            for call in calls:
                if not isinstance(call,dict) or set(call)!={'id','type','function'} or call['type']!='function' or not isinstance(call['id'],str) or not call['id'] or call['id'] in seen: raise ContractError('Missing/duplicate tool ID')
                f=call['function']
                if not isinstance(f,dict) or set(f)!={'name','arguments'} or not isinstance(f['name'],str) or f['name'] not in definitions or not isinstance(f['arguments'],str): raise ContractError('Unknown function or malformed arguments')
                validate_schema(strict_json(f['arguments']),definitions[f['name']]);seen.add(call['id']);pending.append(call['id'])
        elif role in ('system','user'):
            if set(message)!={'role','content'} or not isinstance(message['content'],str): raise ContractError('Text message required')
        else: raise ContractError('Unknown role')
    if pending: raise ContractError('Missing tool results')


def encode(model, body, alias, *, message_limit=MAX_MESSAGES):
    if type(message_limit) is not int or message_limit not in (128,220,140,80): raise ContractError('Unreviewed message boundary')
    validate_model(model,alias)
    if not isinstance(body,dict) or set(body)-{'model','system','messages','tools','tool_choice','max_tokens','temperature','thinking','enable_thinking'} or ('model' in body and body['model']!=model): raise ContractError('Unsupported Messages field')
    if type(body.get('temperature',0)) not in (int,float) or body.get('temperature',0)!=0 or body.get('thinking',{'type':'enabled'})!={'type':'enabled'} or body.get('enable_thinking',True) is not True: raise ContractError('Frozen thinking/temperature policy')
    maximum=body.get('max_tokens',MAX_OUTPUT)
    if type(maximum) is not int or not 1<=maximum<=MAX_OUTPUT: raise ContractError('Output boundary; never clamp')
    tools=body.get('tools',[]); definitions=native_tools(tools);choice=native_choice(body.get('tool_choice'))
    names={t['name']:t['input_schema'] for t in tools}
    system=body.get('system','')
    if not isinstance(system,str): raise ContractError('System text required')
    messages=[{'role':'system','content':system}];raw=body.get('messages')
    if not isinstance(raw,list) or not raw: raise ContractError('Messages required')
    for message in raw:
        if not isinstance(message,dict) or set(message)-{'role','content','reasoning_content'} or not {'role','content'}<=set(message) or message['role'] not in ('assistant','user'): raise ContractError('Invalid Messages history')
        role=message['role'];content=message['content'];texts=[];calls=[];results=[]
        if isinstance(content,str): texts=[content]
        elif isinstance(content,list):
            for block in content:
                if not isinstance(block,dict): raise ContractError('Content block object required')
                kind=block.get('type')
                if kind=='text' and set(block)=={'type','text'} and isinstance(block['text'],str): texts.append(block['text'])
                elif kind=='tool_use' and role=='assistant' and set(block)=={'type','id','name','input'}:
                    if not isinstance(block['name'],str) or block['name'] not in names: raise ContractError('Unknown function')
                    validate_schema(block['input'],names[block['name']])
                    calls.append({'id':block['id'],'type':'function','function':{'name':block['name'],'arguments':json.dumps(block['input'],ensure_ascii=False,allow_nan=False)}})
                elif kind=='tool_result' and role=='user' and not set(block)-{'type','tool_use_id','content','is_error'} and {'type','tool_use_id','content'}<=set(block):
                    if 'is_error' in block and type(block['is_error']) is not bool: raise ContractError('is_error must be boolean')
                    value=block['content']
                    # Non-string result blocks retain all structure; strings retain all bytes.
                    if block.get('is_error') is True: value=json.dumps({'is_error':True,'content':value},ensure_ascii=False,allow_nan=False)
                    elif not isinstance(value,str): value=json.dumps(value,ensure_ascii=False,allow_nan=False)
                    results.append({'role':'tool','tool_call_id':block['tool_use_id'],'content':value})
                else: raise ContractError('Unsupported content block; no silent loss')
        else: raise ContractError('Text or block list required')
        if role=='assistant':
            value={'role':'assistant','content':''.join(texts) if texts else None}
            if calls:value['tool_calls']=calls
            if 'reasoning_content' in message:value['reasoning_content']=message['reasoning_content']
            messages.append(value)
        else:
            if 'reasoning_content' in message: raise ContractError('Reasoning only belongs to assistant')
            messages.extend(results)
            if texts or not results: messages.append({'role':'user','content':''.join(texts)})
    if len(messages)>message_limit: raise ContractError('Role message boundary; no clipping')
    validate_wire(messages,definitions,choice)
    wire={'model':alias,'messages':messages,'max_tokens':maximum,'temperature':0,'enable_thinking':True}
    if definitions:wire.update(tools=definitions,tool_choice=choice)
    elif 'tool_choice' in body:wire['tool_choice']=choice
    return wire


def decode(response, tools, choice=None):
    options=response.get('choices')
    if not isinstance(options,list) or len(options)!=1: raise ContractError('Exactly one completion required')
    option=options[0];msg=option.get('message');finish=option.get('finish_reason')
    if finish not in ('stop','tool_calls') or not isinstance(msg,dict): raise ContractError('Truncated/unknown completion; no retry')
    usage=response.get('usage')
    if not isinstance(usage,dict) or any(type(usage.get(k)) is not int or usage[k]<0 for k in ('prompt_tokens','completion_tokens','total_tokens')) or usage['total_tokens']!=usage['prompt_tokens']+usage['completion_tokens']: raise ContractError('Missing/invalid measured usage')
    text=msg.get('content');calls=msg.get('tool_calls',[])
    if text is not None and not isinstance(text,str) or not isinstance(calls,list): raise ContractError('Malformed native response')
    definitions=native_tools(tools); content=[]
    if text:content.append({'type':'text','text':text})
    # A synthetic paired validation history checks IDs and schemas without parsing content.
    validation=[{'role':'assistant','content':text,'tool_calls':calls}]
    if 'reasoning_content' in msg:validation[0]['reasoning_content']=msg['reasoning_content']
    for call in calls:
        if not isinstance(call,dict): raise ContractError('Malformed native call')
        validation.append({'role':'tool','content':'','tool_call_id':call.get('id')})
    validate_wire(validation,definitions,native_choice(choice))
    if (finish=='tool_calls')!=bool(calls) or native_choice(choice)=='none' and calls: raise ContractError('Finish/tool choice mismatch')
    for call in calls:content.append({'type':'tool_use','id':call['id'],'name':call['function']['name'],'input':strict_json(call['function']['arguments'])})
    result={'content':content,'stop_reason':'tool_use' if calls else 'end_turn','usage':{'input_tokens':usage['prompt_tokens'],'output_tokens':usage['completion_tokens']},'broker_usage':usage}
    if 'reasoning_content' in msg:result['reasoning_content']=msg['reasoning_content']
    return result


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
