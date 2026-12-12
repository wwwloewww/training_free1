"""Role-capability broker contract and synthetic offline ledger verification.

No upstream provider transport is invoked in this preflight. A real provider
requires a separately reviewed, authorized launch. Fixture usage is simulated,
never included in measured API Tokens. Existing historical Ledger is read-only
source reuse and every test writes a fresh temporary database.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import secrets
import threading
import time
from infra.proxy.ledger import Ledger, BudgetExhausted
from infra.proxy.request_bounds import request_bound

class Rejected(ValueError):
    pass

class OfflineBroker:
    def __init__(self, root, bindings, budget=80000000, provider=None, _future_authorization=None):
        synthetic = callable(provider) and getattr(provider, 'synthetic_fixture', False) is True
        authorized = isinstance(_future_authorization, dict) and _future_authorization.get('phase') == '2B-approved' and _future_authorization.get('verse_remote_api_authorized') is True and _future_authorization.get('model_calls_allowed') is True
        if not callable(provider) or (not synthetic and not authorized):
            raise Rejected('Phase 2A forbids a real provider, even with credentials present')
        self.synthetic = synthetic
        self.ledger = Ledger(str(root / 'synthetic-ledger.sqlite'), budget, check_same_thread=False)
        self.bindings = bindings
        self.provider = provider
        self.lock = threading.RLock()
        self.capabilities = {}; self.counts = {}; self.rejections = []
        self.paid_provider_calls = 0
        self.actual_api_tokens = 0
        self.synthetic_provider_calls = 0
        self.infrastructure_stopped = False

    def issue(self, role, http_cap):
        if role not in self.bindings or type(http_cap) is not int or http_cap < 1:
            raise Rejected('Invalid trusted binding')
        cap = secrets.token_hex(32)
        self.capabilities[cap] = (role, http_cap); self.counts[cap] = 0
        return cap

    def dispatch(self, capability, body):
        with self.lock:
            binding = next((v for k, v in self.capabilities.items() if hmac.compare_digest(k, capability)), None)
            if binding is None:
                raise Rejected('Invalid role capability')
            if self.infrastructure_stopped:
                raise Rejected('Unknown synthetic reservation: stop before another dispatch')
            role, cap = binding; alias, model = self.bindings[role]
            requested = body.get('model')
            if requested not in (alias, 'openai/' + alias):
                plain = requested.removeprefix('openai/') if isinstance(requested,str) else requested
                category = 'cross_role_alias' if plain in ({'coach_qwen','solver_qwen'} | {x[0] for x in self.bindings.values()}) else 'unmapped_model'
                self.rejections.append({'category': category, 'requested_model': requested,
                                        'request_sha256': hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()})
                raise Rejected(category)
            if len(json.dumps(body).encode()) > 8000000:
                raise Rejected('Frozen 8MB text-wire limit')
            allowed = {'model', 'messages', 'max_tokens', 'temperature', 'enable_thinking'}
            if set(body) != allowed or body['temperature'] != 0 or body['enable_thinking'] is not True:
                raise Rejected('Frozen model/temperature/thinking policy violated')
            if not 1 <= len(body['messages']) <= 128 or any(set(m) != {'role', 'content'} or not isinstance(m['content'], str) or m['role'] not in ('system','user','assistant','tool') for m in body['messages']):
                raise Rejected('Messages/plain-text boundary')
            if type(body['max_tokens']) is not int or not 1 <= body['max_tokens'] <= 32768:
                raise Rejected('Output cap boundary')
            if self.counts[capability] >= cap:
                raise Rejected('Process HTTP step boundary')
            normalized = {**body, 'model': model}
            policy = {'reservation_tokens': 300000, 'reservation_mode': 'qwen_text_wire_upper'}
            bound = request_bound(normalized, model, policy)
            rid = self.ledger.reserve(bound, {'role': role, 'accounting_role': 'coach_meta' if role.startswith('optimizer') else 'solver_task', 'alias': alias, 'requested_model': requested, 'mapped_model': model,
                'simulation_only': self.synthetic, 'request_sha256': hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest(), 'temperature': body['temperature'], 'thinking_enabled': body['enable_thinking'], 'max_output_tokens': body['max_tokens']})
            self.counts[capability] += 1
            if self.synthetic:self.synthetic_provider_calls += 1
            else:self.paid_provider_calls += 1
            started = time.monotonic()
            # Errors deliberately retain the full reservation and are never retried.
            try:
                result = self.provider(normalized)
                usage = result['usage']; cache = (usage.get('prompt_tokens_details') or {}).get('cached_tokens')
                self.ledger.settle(rid, usage, {'simulation_only': self.synthetic, 'api_service_seconds': time.monotonic()-started, 'cached_input_tokens': cache, 'cache_telemetry_known': type(cache) is int})
                if not self.synthetic:self.actual_api_tokens += usage['total_tokens']
                return result
            except BaseException:
                self.infrastructure_stopped = True
                raise


class MeteredBroker(OfflineBroker):
    """Future reviewed host endpoint; impossible to activate with Phase2A config."""
    def __init__(self,root,bindings,provider,authorization,budget=80000000):
        if authorization.get('phase') != '2B-approved' or authorization.get('verse_remote_api_authorized') is not True or authorization.get('model_calls_allowed') is not True:
            raise Rejected('PHASE2A_ZERO_API_REAL_BROKER_DISABLED')
        from api_runtime import BailianProvider
        if not isinstance(provider,BailianProvider):
            raise Rejected('Only the explicitly reviewed Bailian transport is accepted')
        super().__init__(root,bindings,budget,provider,_future_authorization=authorization)
