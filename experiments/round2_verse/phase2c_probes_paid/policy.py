"""Frozen input identities and the separately authorized, one-shot paid plan."""
from hashlib import sha256
import json

BASELINE = 'a569d1f1280a9aa716fff664ac8f27b531445c50'
P0_SHA = '64e5dd24ada461550b3d1f8afa9654fb8bafef43e37ce33733b79eeaf6ba2363'
DELIVERY = 'c8768683f6613fe1cc5e45a6212cccb313deb6e5bd0af29dcaadeaab9686940b'
ORDER_SHA = 'dc8dfffa9845bea3eaa8863cb54460d8ae5ce0e14f8153a318373c201917b735'
CLOSED = dict.fromkeys(('stage1c_authorized', 'verse_full_evolution_authorized',
                        'phase2c_1_evolution_authorized', 'sealed_test_model_eval_authorized'), False)
TOTAL = 6_000_000
STAGE_LIMITS = {'2C-P1': 1_500_000, '2C-P2': 1_500_000, '2C-P3': 3_000_000}
MODEL_LIMITS = {
    '2C-P1': {'MiniMax-M2.5': 550_000, 'glm-5': 550_000, 'deepseek-v4-pro': 400_000},
    '2C-P2': {'glm-5': 800_000, 'deepseek-v4-pro': 700_000},
    '2C-P3': {'MiniMax-M2.5': 3_000_000},
}
OUTPUT = {'2C-P1': {'MiniMax-M2.5': 4096, 'glm-5': 4096, 'deepseek-v4-pro': 8192},
          '2C-P2': {'glm-5': 8192, 'deepseek-v4-pro': 32768}}
AUTH = dict(baseline_commit=BASELINE, order_sha256=ORDER_SHA, p0_acceptance_sha256=P0_SHA,
            p0_delivery_sha256=DELIVERY, paid_probes_authorized=True, authorizations=CLOSED,
            selected_swe_backend='rock_sandbox', rock_project='my_project', attempts=1,
            stages=list(STAGE_LIMITS), max_total_tokens=TOTAL, stage_limits=STAGE_LIMITS,
            model_limits=MODEL_LIMITS, output_limits={**OUTPUT, '2C-P3': 'frozen native executor'},
            reservation_floors={'MiniMax-M2.5': 360000, 'glm-5': 360000, 'deepseek-v4-pro': 160000},
            accounting='confirmed_plus_retained_reservations', sdk_retries=0, automatic_retries=0,
            fallback=False, store_diff=False, max_concurrent_provider_requests=1, temperature=0,
            thinking_enabled=True, ledger='phase2c-probes-paid.sqlite')


def verify(p0_path, paid_path):
    raw = p0_path.read_bytes()
    old, new = json.loads(raw), json.loads(paid_path.read_bytes())
    assert sha256(raw).hexdigest() == P0_SHA
    assert old['p0'] == 'passed' and old['verified_delivery_sha256'] == DELIVERY
    assert old['selected_swe_backend'] == 'rock_sandbox' and old['authorizations'] == CLOSED
    assert old['paid_probes_authorized'] is False
    if json.dumps(new, sort_keys=True) != json.dumps(AUTH, sort_keys=True):
        raise PermissionError('Independent paid authorization changed')
    return {**new, 'p0': old['p0']}
