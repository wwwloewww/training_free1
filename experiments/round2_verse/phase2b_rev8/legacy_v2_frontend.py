"""Phase2B role-bound frontend; legacy codec defaults and history stay intact."""
from __future__ import annotations
import json
import os
from .legacy_v2_codec import (ContractError, TransportHardStop, decode, encode as legacy_encode,
                        endpoint, post, validate_model)

MESSAGE_CAPS = {'executor': 220, 'optimizer': 140, 'outer_meta': 80}
TURN_CAPS = {'executor': 100, 'optimizer': 60, 'outer_meta': 30}
ALIASES = {'executor': 'solver_qwen', 'optimizer': 'coach_qwen', 'outer_meta': 'coach_qwen'}


def encode(role, model, body):
    if role not in MESSAGE_CAPS:
        raise ContractError('Unbound Phase2B role')
    return legacy_encode(model, body, ALIASES[role], message_limit=MESSAGE_CAPS[role])


def binding():
    role = os.environ.get('VERSE_ROLE')
    if role not in ALIASES:
        raise ContractError('Unbound Phase2B process role')
    base = os.environ.get('VERSE_BROKER_BASE', '')
    endpoint(base)
    cap = os.environ.get('VERSE_BROKER_CAPABILITY', '')
    if len(cap) < 32:
        raise ContractError('Missing role-bound capability')
    return role, base, cap


def request_messages(model, body, base=None, max_retries=0):
    if max_retries != 0:
        raise ContractError('Automatic retries forbidden')
    role, bound, cap = binding()
    if base is not None and endpoint(base) != endpoint(bound):
        raise ContractError('Unbound broker endpoint')
    try:
        response = post(encode(role, model, body), bound, cap)
        return decode(response, body.get('tools') or [], body.get('tool_choice'))
    except Exception as error:
        raise TransportHardStop('NO_AUTOMATIC_RETRY:' + type(error).__name__) from error


def request_chat(url, model, messages, max_tokens=4096, timeout=300, temperature=0, n=1):
    role, base, cap = binding()
    validate_model(model, ALIASES[role])
    if endpoint(url) != endpoint(base) or n != 1 or type(temperature) not in (int, float) or temperature != 0:
        raise ContractError('Unapproved text Chat parameters')
    if type(max_tokens) is not int or not 1 <= max_tokens <= 32768:
        raise ContractError('Output boundary')
    if not isinstance(messages, list) or not 1 <= len(messages) <= MESSAGE_CAPS[role]:
        raise ContractError('Role message boundary')
    if any(not isinstance(m, dict) or set(m) != {'role', 'content'} or m['role'] not in ('system', 'user', 'assistant', 'tool') or not isinstance(m['content'], str) for m in messages):
        raise ContractError('Plain text messages required')
    try:
        response = post({'model': ALIASES[role], 'messages': messages, 'max_tokens': max_tokens,
                         'temperature': 0, 'enable_thinking': True}, base, cap)
        decode(response, [])
        return response['choices'][0]['message']['content']
    except Exception as error:
        raise TransportHardStop('NO_AUTOMATIC_RETRY:' + type(error).__name__) from error
