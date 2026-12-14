"""Trusted, per-capability Phase2B broker sharing one durable budget.

Role containers receive only their UDS capability. This module, all ledger
files, real provider factories and gate receipts stay outside their mounts.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import re
import secrets
import threading
from infra.proxy.request_bounds import QWEN_BOUNDS, request_bound
from .budget import BudgetStop
from .model_policy import is_executor_id,new_qwen_bound,load_solver_lock
from .codec_core import validate_wire, ContractError, PROTOCOL
from .codec import ALIASES, MESSAGE_CAPS, TURN_CAPS
from .gate_policy import authorize_provider, validate_config

QWEN = {'optimizer': 'qwen4-max', 'outer_meta': 'qwen4-max',
        'executor': 'qwen3.6-plus-2026-04-02'}


class Rejected(ValueError):
    pass


class Phase2BBroker:
    def __init__(self, budget, stage, config, *, synthetic_provider=None,
                 provider_factory=None, approval=None, bindings=None,
                 probe_only=False, probe_bounds=None, synthetic_request_bound=None):
        validate_config(config)
        self.budget = budget;self.stage = stage;self.config = config
        self.solver_lock=load_solver_lock(approval) if stage in ('2B-2','2B-3') and synthetic_provider is None else None
        selected={**QWEN,'executor':self.solver_lock['model']} if self.solver_lock else QWEN
        self.bindings = dict(selected if bindings is None else bindings)
        self.probe_only = probe_only;self.probe_bounds = dict(probe_bounds or {})
        if set(self.bindings)-set(ALIASES):raise Rejected('Unknown role binding')
        if any(not isinstance(value, str) or not value for value in self.bindings.values()):
            raise Rejected('Missing exact provider model binding')
        for role, model in self.bindings.items():
            if model == QWEN[role]:
                if role=='executor' and synthetic_provider is None:raise Rejected('Retired VERSE executor; synthetic regression only')
                continue
            if role=='executor' and is_executor_id(model) and (stage=='2B-1' and probe_only or self.solver_lock and model==self.solver_lock['model']):continue
            candidate = bool(re.fullmatch(r'deepseek-v4-pro(?:-\d{4}-\d{2}-\d{2}|-\d{4})?|glm-5|minimax-m2\.5', model, re.I))
            if not (stage == '2B-1' and probe_only and role == 'executor' and candidate):
                raise Rejected('Only declared candidate-family executor probes may change a role binding')
        self.synthetic = synthetic_provider is not None
        if self.synthetic:
            if stage != '2B-0' or provider_factory is not None or not budget.simulation_only or getattr(synthetic_provider, 'synthetic_fixture', False) is not True:
                raise PermissionError('Offline synthetic provider requires a separate fixture ledger')
            self.provider = synthetic_provider
        else:
            if budget.simulation_only or synthetic_request_bound is not None or synthetic_provider is not None or provider_factory is None:
                raise PermissionError('Real provider requires the production ledger and approved factory')
            if not isinstance(approval, dict):raise PermissionError('Explicit prior-gate chain required before any provider key access')
            checked = authorize_provider(approval['config_path'], stage, approval['gate_files'], approval['expected_gate_hashes'])
            if checked != config:raise PermissionError('Provider configuration differs from the approved manifest')
            self.provider = provider_factory(checked)
            if not callable(self.provider):raise TypeError('Provider factory did not return a transport')
        if synthetic_request_bound is not None and (not self.synthetic or type(synthetic_request_bound) is not int or synthetic_request_bound < 1):
            raise ValueError('Small request bounds are synthetic fixtures only')
        self.synthetic_request_bound = synthetic_request_bound
        self.lock = threading.RLock();self.capabilities = {};self.counts = {}
        self.rejections = [];self.real_provider_calls = 0;self.fixture_provider_calls = 0

    def issue(self, role, http_cap=None):
        if role not in self.bindings:raise Rejected('No trusted binding for this role')
        limit = TURN_CAPS[role] if http_cap is None else http_cap
        if type(limit) is not int or not 1 <= limit <= TURN_CAPS[role]:
            raise Rejected('Frozen role turn boundary')
        cap = secrets.token_hex(32)
        with self.lock:
            self.capabilities[cap] = (role, limit);self.counts[cap] = 0
        return cap

    def _reject_model(self, body):
        requested = body.get('model')
        plain = requested.removeprefix('openai/') if isinstance(requested, str) else requested
        category = 'cross_role_alias' if plain in ALIASES.values() else 'unmapped_model'
        self.rejections.append({'category': category, 'requested_model': requested,
                                'request_sha256': hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()})
        raise Rejected(category)

    def role_for(self, capability):
        if not isinstance(capability, str):raise Rejected('Invalid capability type')
        with self.lock:
            found=next((value for token,value in self.capabilities.items() if hmac.compare_digest(token,capability)),None)
            if found is None:raise Rejected('Invalid capability')
            return found[0]

    def dispatch(self, capability, body):
        # The lock protects capability counters, not the provider wait; the one
        # durable SQLite transaction still covers every concurrent reservation.
        with self.lock:
            found = next((value for token, value in self.capabilities.items() if hmac.compare_digest(token, capability)), None)
            if found is None:raise Rejected('Invalid capability')
            role, limit = found;model = self.bindings[role];alias = ALIASES[role]
            if not isinstance(body, dict):raise Rejected('Object request required')
            if body.get('model') not in (alias, 'openai/'+alias):self._reject_model(body)
            if not {'model','messages','max_tokens','temperature','enable_thinking'} <= set(body) or set(body)-{'model','messages','max_tokens','temperature','enable_thinking','tools','tool_choice'}:
                raise Rejected('Unknown or missing wire parameter')
            if type(body['temperature']) not in (int, float) or body['temperature'] != 0 or body['enable_thinking'] is not True:
                raise Rejected('Temperature/thinking policy mismatch')
            messages = body['messages']
            if not isinstance(messages, list) or not 1 <= len(messages) <= MESSAGE_CAPS[role]:
                raise Rejected('Role message cap exceeded')
            try:validate_wire(messages,body.get('tools',[]),body.get('tool_choice','auto'))
            except ContractError as error:raise Rejected(str(error)) from error
            if type(body['max_tokens']) is not int or not 1 <= body['max_tokens'] <= 32768:
                raise Rejected('Output cap outside 1..32768')
            if len(json.dumps(body).encode()) > 8000000:raise Rejected('Wire byte cap exceeded; no truncation')
            if self.counts[capability] >= limit:raise Rejected('Role HTTP/turn cap exhausted')
            normalized = {**body, 'model': model}
            if self.synthetic_request_bound is not None:bound = self.synthetic_request_bound
            elif model in QWEN.values():
                wire_upper = len(json.dumps(normalized, ensure_ascii=True).encode()) + 4096 + 1024*len(messages)
                if wire_upper > QWEN_BOUNDS[model]['input']:
                    raise Rejected('Audited text-input upper bound exceeded; no clipping')
                bound = request_bound(normalized, model, {'reservation_tokens': 300000, 'reservation_mode': 'qwen_text_wire_upper'})
            elif is_executor_id(model):bound=new_qwen_bound(normalized)
            else:
                policy = self.probe_bounds.get(model)
                if not self.probe_only or self.stage != '2B-1' or not isinstance(policy, dict) or not isinstance(policy.get('official_limit_evidence_sha256'), str) or not re.fullmatch('[0-9a-f]{64}', policy['official_limit_evidence_sha256']):
                    raise Rejected('No conservative native-limit evidence for the new-family probe')
                bound = policy.get('request_bound')
                native = [policy.get(name) for name in ('input_upper', 'reasoning_upper', 'output_upper')]
                if any(type(x) is not int or x < 0 for x in native) or native[0] == 0 or native[2] < 32768:
                    raise Rejected('Native input/reasoning/output limit evidence incomplete')
                wire_upper=len(json.dumps(normalized,ensure_ascii=True).encode())+4096+1024*len(messages)
                if wire_upper>native[0]:raise Rejected('Optional native input ceiling exceeded; no clipping')
                bound=wire_upper+native[1]+body['max_tokens']
                if bound>600000:raise Rejected('Conservative native request bound cannot fit optional 600K cap')
            platform={'protocol':PROTOCOL,'configured_extra_body':{},'wire_tool_stream':None,'parallel_calls':'all indices retained and paired'}
            if model.lower()=='glm-5' and body.get('tools'):
                normalized['tool_stream']=True
                platform.update(configured_extra_body={'tool_stream':True},wire_tool_stream=True)
            rid = self.budget.reserve(self.stage, role, model, bound,
                                      {'request_sha256': hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest(),
                                       'requested_model': body['model'], 'max_tokens': body['max_tokens'],
                                       'probe_only': self.probe_only, 'temperature': 0, 'thinking_enabled': True, 'native_platform_policy':platform, 'registered_executor_model':is_executor_id(model)})
            self.counts[capability] += 1
            if self.synthetic:self.fixture_provider_calls += 1
            else:self.real_provider_calls += 1
        try:
            result = self.provider(normalized)
            self.budget.settle(rid, result['usage'])
            return result
        except BaseException as error:
            # A settled response with a later decode failure stays settled.
            # Transport/missing-usage failures retain their entire reservation.
            event = next(x for x in self.budget.export()['events'] if x['request_id'] == rid)
            if event['state'] == 'pending':self.budget.unknown(rid, type(error).__name__)
            raise
