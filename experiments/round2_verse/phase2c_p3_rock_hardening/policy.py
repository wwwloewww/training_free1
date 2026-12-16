"""Immutable authorization and inputs for the single P3 completion job."""
import json
from hashlib import sha256

if not __debug__:
    raise RuntimeError('Verification requires Python assertions')

NAME = 'phase2c_p3_rock_hardening'
BASELINE = 'fcf5985a4afb95acc744c352912f389128789b2c'
P0_SHA = '64e5dd24ada461550b3d1f8afa9654fb8bafef43e37ce33733b79eeaf6ba2363'
DELIVERY = 'c8768683f6613fe1cc5e45a6212cccb313deb6e5bd0af29dcaadeaab9686940b'
PAID_DELIVERY = 'e21d7aef04898931dca12142dab0c99a7b3ea8c7e3926a93c398fbdfac6b4eab'
BOUNDS_SHA = '53823dc1895ed116c7e0ec359a0abaa00b1b8ab8a14d353d98d4cf8fd769247d'
PRIOR = {
    'paid_authorization.json': 'e6f1d2a78600fb1cfd39ae0873b2fd20005bddd16eb002cbd1bd8d79d91159a3',
    'delivery_archive.json': '1085c863a3989497a664152d5388ca2618b433e285a2d0c5d918bf0b63bafca4',
    'token_summary.json': '3dae9b97ea0f4f4e9180905209230281b9388082656d24754853934ea2bc0cb1',
    'cross_family_admission_recommendations.json': 'b37ee5d82d42fefd2f72c974d5d22477d32c8cddcfd7b6742ed05fa605a2297d',
}
FROZEN = {
    'pinned-evaluators/domains/imo/grading_utils.py': 'f8ec017e6dcc5e2a6297f8fa870421e47ee548486132fa0f8c172a976c358b6a',
    'pinned-evaluators/domains/report.py': 'cceed174a160ed6ac380da9e90afacc549537e1a57544ef04baceb8f29780fad',
    'frozen-imo-split-manifest.json': '802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62',
    'phase2b_rev8_resume/codec.py': '2b07b6050e298b0e901306b0f3330937dfb21391d67c99b609c30528af509129',
    'phase2b_rev8_resume/codec_core.py': '79f6fec3dd4c28d0d6f751553d8082c4a811cec9515ed9362ca2ebe498fc14c6',
    'phase2b_rev8_resume/native_streaming.py': '86b3073c0e96410fbd8157e8bc58262e9dd77a45fff53f645868653dcb831e49',
    'phase2b_rev8_resume/broker.py': 'd79db281dac209cd66282eee7ca3d5802c978baf3295c6f09cbde4d9124e8991',
    'phase2b_rev8_resume/budget.py': 'ebbbd14d4ac5a2d7eee099929aa11f785c20cfec6e2355ce71fea95ab9cbf495'
}
CLOSED = dict.fromkeys(('stage1c_authorized', 'verse_full_evolution_authorized',
                        'phase2c_1_evolution_authorized', 'sealed_test_model_eval_authorized'), False)
STAGE = '2C-P3-hardening'
MODEL = 'MiniMax-M2.5'
TOTAL = 3_000_000
WAIVERS = dict(baseline='fcf5985', human_review=True,
               cell_3a_imo=['deepseek-v4-pro', 'glm-5'],
               cell_3b_coach=['deepseek-v4-pro', 'glm-5'], coach_backup=MODEL,
               cell_3a_swe=dict(model=MODEL, started=8, closed=8, waived_synthetic_dialogs=10))
AUTH = dict(baseline_commit=BASELINE, p0_acceptance_sha256=P0_SHA, p0_delivery_sha256=DELIVERY,
            paid_delivery_sha256=PAID_DELIVERY, paid_p3_completion_authorized=True, authorizations=CLOSED,
            selected_swe_backend='rock_sandbox', rock_project='my_project', prior_waivers=WAIVERS,
            max_total_tokens=TOTAL, stage=STAGE, model=MODEL, reservation_floor=360_000,
            rock_12_gate_capacity=12, swe_source3_capacity=3, api_concurrency_cap=3,
            rock_start_timeout_seconds=360, rock_max_start_attempts=3,
            sdk_retries=0, automatic_retries=0, fallback=False, store_diff=False,
            temperature=0, thinking_enabled=True, ledger='phase2c-p3-hardening.sqlite')


def pinned(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise PermissionError('Frozen receipt changed: ' + path.name)
    return json.loads(raw)


def verify(p0_path, auth_path, paid_dir=None):
    p0 = pinned(p0_path, P0_SHA)
    assert p0['p0'] == 'passed' and p0['verified_delivery_sha256'] == DELIVERY
    assert p0['authorizations'] == CLOSED and p0['selected_swe_backend'] == 'rock_sandbox'
    paid_dir = paid_dir or (p0_path.parent / 'prior' if p0_path.parent.name != 'phase2c_probes'
                            else p0_path.parent.parent / 'phase2c_probes_paid')
    prior = {name: pinned(paid_dir / name, digest) for name, digest in PRIOR.items()}
    assert prior['paid_authorization.json']['authorizations'] == CLOSED
    archive = prior['delivery_archive.json']
    assert archive['sha256'] == PAID_DELIVERY and archive['members'] == 330
    assert archive['all_member_sha256_verified'] and archive['oss_cli_full_readback_verified']
    tokens = prior['token_summary.json']
    assert not tokens['stopped'] and tokens['unknown_requests'] == tokens['bound_violations'] == 0
    assert prior['cross_family_admission_recommendations.json']['authorizations'] == CLOSED
    new = json.loads(auth_path.read_bytes())
    if json.dumps(new, sort_keys=True) != json.dumps(AUTH, sort_keys=True):
        raise PermissionError('P3 authorization changed')
    return {**new, 'p0': 'passed'}
