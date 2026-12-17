"""Immutable authorization and inputs for the single P3 completion job."""
import json
from hashlib import sha256

if not __debug__:
    raise RuntimeError('Verification requires Python assertions')

NAME = 'phase2c_p3_rock_hardening_v14'
BASELINE = 'a76bbd36de2f437c6e0b17e3cfc9afcc1c70239a'
V1_DELIVERY = 'da0c0ed9ac5759542045443169ab7b32217a0e48de3743bcb309541fc7d8e9a6'
V1_NAME = 'phase2c_p3_rock_hardening'
V2_NAME = V1_NAME + '_v2'
V2_DELIVERY = 'ee3a82aa3ba379b4ab6899fa064fadb9c26365f6529006ad015f3aeceb7832f5'
V3_NAME = V1_NAME + '_v3'
V3_DELIVERY = 'd703c05aeda52a630fd7f20af67c6110c245f7e684acb1b50f8f1aba9c43e833'
V4_NAME = V1_NAME + '_v4'
V4_DELIVERY = '48f839a3a572047f715233b39e0e7c3caf1c9f752a8b5bb6e194dea9845605cb'
V5_NAME = V1_NAME + '_v5'
V5_DELIVERY = 'bd7d8f90b384fcf7a88c483ba58083da080412c6c2d04ead160b56e30e4005f1'
V6_NAME = V1_NAME + '_v6'
V6_DELIVERY = '8ef5fa21e6969753c72856436488e63faeec9245cdc7c4d5c438a88e89bf7dda'
V6_RECEIPT = 'f5eede02c166d371b033e23b1ee3bc9f0207b7f78b1a615378db33a8a581b824'
V6_GATE = '0c4d5eeff08a9e4de4cfb225782aa8412aa4a11f8a3310535cfc1b77d99fbb62'
V7_NAME = V1_NAME + '_v7'
V7_DELIVERY = '461fa347bbe9d434299ea017d069f1e918be349ee32076c6bd1bc440c313e00b'
V7_RECEIPT = '157ba8cc078161a1eae4850813b29a6ecfcc3208a1101d98722c2322a59a73aa'
V8_NAME = V1_NAME + '_v8'
V8_DELIVERY = '16bd5629a38503a1a211af0b226e41ba6743af4f45df1573422ba8eff1fddb51'
V8_RECEIPT = '539227100665fd1c6c6438a9c12358c260cd3d2f07e5e4ef92d1871e5f377323'
V9_NAME = V1_NAME + '_v9'
V9_DELIVERY = 'dc0589c09a96f60e9c9af11d100b7a8f1a4d3d721447f026408c406c5b9a7ce1'
V9_RECEIPT = '8c327007d6db1166f9fb36d45ae6f4d393d073f647cf77a235bf3b4ad624f436'
V10_NAME = V1_NAME + '_v10'
V10_DELIVERY = '910b5dc24c04ca6c65da83453668b1d8f4852f13759be7fce5b7868b61014d5f'
V10_RECEIPT = 'e13df35946ba7f10b38783164f1c3635b74f6d570181e3aa56adf79d3a7a5f3e'
V11_NAME = V1_NAME + '_v11'
V11_DELIVERY = '45b6b5f977a28058418f42337365b52ed39ff6e0b7eedab6ebea9feb63076530'
V11_RECEIPT = '69cedb7bf903bc8435c76a40e24557e85daa7e21f990700722dda4aaf0074684'
V12_NAME = V1_NAME + '_v12'
V12_DELIVERY = 'a4aa50f14163f8c88cea093ac75bee19b232db0c9a583517a5749826f33e1fdd'
V12_RECEIPT = '57678db32856629d9a7e7deb2827c554b0337a326f9ac9204022b08cbe2b6976'
KIMI_SHA = '78eb06e423ba7c4545abada6dae21d9e259d1131aa847abbd12b37592b664410'
PREFLIGHT = 'kimi_contract_preflight.json'
CALIBRATION = '30488f457387a5af73ed8504df5d9c27959f00aa51005098008150683e510a74'
ROCK_GATE_CAPACITY = 6
EXCLUDED = '6d2e45d513801824726f4bf6'
MICRO = ('01dc1570a44f80bf82d78c42', '3a000ea757b8c75c93c23f4a', '938032a1031115afd07387b2')
GATE_CASES = (
    '9ed9644b7ec4d433cc6f5313', 'ab715d6de2b304e008fd566e', 'e2d4d9a4de610df46d7b5267',
    'e853391e78185ba49034a809', '94d9fee8c66628212bbc2b74', '99d4cd5529346fa4efc68bc4',
    MICRO[1], 'ecdb5d248dc97b7135780921', '172678f42fa7f1b1581222c5',
    '0b7a40b8cb4f3c4290619b12', 'e1af4dc71b0bf07a2e2bc55b', MICRO[2],
)
assert len(GATE_CASES) == 2 * ROCK_GATE_CAPACITY == 12
REPLACEMENT = dict(slot=11, excluded=EXCLUDED, excluded_name='ImperialCollegeLondon__proCAT-503',
                   reason='Audited upstream Environment setup changes commit above base_commit (HEAD != base_commit)',
                   also_excluded=MICRO[0], also_excluded_name='stellarmesh__stellarmesh-51',
                   replacement=MICRO[2], replacement_name='aeye-lab__pymovements-1408',
                   verification='HEAD == base_commit required for every fresh sandbox')
HEAD_POLICY = 'HEAD == base_commit'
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
STAGE = '2C-P3-hardening-v14'
MODEL = 'kimi-k3'
TOTAL = 3_000_000 - 362_137
V13_NAME = 'phase2c_p3_rock_hardening_v13'
V13_RECEIPT = 'a9e4fa4e9c8a78d93c4f15d06403f8ed0d433973aeb930b7bb460a5ad1e14b35'
V13_DELIVERY = '7678dde2001ba5051209bde94b0674807662289d9159e42c6de2ddd5a1a21f76'
REPLAY = dict(actor='0b3a7f91d8c7026d26f183c6d445f9930ff1f950ea7b22735cfd64ef9dd40b7b',
              patch_sha256='2a55f6f26e30a424c9be24bd196bda8886c67ef22c0991ecf1992f61b718ded8',
              record='f22927d100d21a8dc5f0b456bf83e7ba6a1615b4bc9c9368554bba2ccde3d0c3',
              preflight='5e6ca8fc70f39b7989e6b37f80976b5d8cbaf5a6a8fd9faa5bace84ab1f65651',
              executor='92c0d962e008d0240d43206c83168a5949ef9cd7a144f6712daff53b10522fad')
WAIVERS = dict(baseline='fcf5985', human_review=True,
               cell_3a_imo=['deepseek-v4-pro', 'glm-5'],
               cell_3b_coach=['deepseek-v4-pro', 'glm-5'], coach_backup='MiniMax-M2.5',
               cell_3a_swe=dict(model='MiniMax-M2.5', started=8, closed=8, waived_synthetic_dialogs=10))
AUTH = dict(baseline_commit=BASELINE, p0_acceptance_sha256=P0_SHA, p0_delivery_sha256=DELIVERY,
            paid_delivery_sha256=PAID_DELIVERY, paid_p3_completion_authorized=True, authorizations=CLOSED,
            selected_swe_backend='rock_sandbox', rock_project='my_project', prior_waivers=WAIVERS,
            max_total_tokens=TOTAL, combined_limit=3000000, prior_confirmed_tokens=362137,
            v13_delivery_sha256=V13_DELIVERY, v13_receipt_sha256=V13_RECEIPT, replay_sha256=REPLAY,
            solver_indices=[0], regrade_indices=[2], stage_b_max_tokens=16384, stage=STAGE, model=MODEL, reservation_floor=360_000,
            v12_delivery_sha256=V12_DELIVERY, v12_receipt_sha256=V12_RECEIPT,
            models_get_sha256='f78e8587df240c1dad79210d8347e94fb70c433d0edff265f8175afa3d83b649',
            v11_delivery_sha256=V11_DELIVERY, v11_receipt_sha256=V11_RECEIPT,
            v10_delivery_sha256=V10_DELIVERY, v10_receipt_sha256=V10_RECEIPT, kimi_bounds_sha256=KIMI_SHA,
            preflight_cap=100_000, outbound_temperature_waiver='only_initial_temperature_constraint_400_to_1.0',
            v9_delivery_sha256=V9_DELIVERY, max_preentry_submissions=2,
            v8_delivery_sha256=V8_DELIVERY,
            v7_delivery_sha256=V7_DELIVERY, request_bound_calibration_sha256=CALIBRATION,
            wire_ceiling_policy='ceil(ASCII_JSON_bytes/2)+2048+64*messages',
            input_ceiling=1_048_576, extra_reasoning_reserve=204_800,
            v6_delivery_sha256=V6_DELIVERY, v6_gate_sha256=V6_GATE, steps=['sealed_v13_preflight', 'regrade_2', 'solve_0'],
            v5_delivery_sha256=V5_DELIVERY, v4_delivery_sha256=V4_DELIVERY,
            v3_delivery_sha256=V3_DELIVERY, v2_delivery_sha256=V2_DELIVERY, v1_delivery_sha256=V1_DELIVERY,
            gate_change=REPLACEMENT, head_policy=HEAD_POLICY,
            rock_gate_capacity=ROCK_GATE_CAPACITY, rock_waves=len(GATE_CASES)//ROCK_GATE_CAPACITY,
            gate_cases=list(GATE_CASES), micro_validation3_case_ids=list(MICRO),
            rock_spec=dict(cpus=2, memory='4g', disk='20g', cluster='vpc-sg-a', auto_clear=4200),
            min_start_interval=8.0, swe_source3_capacity=3, api_concurrency_cap=2,
            min_request_interval=5.0, preflight_concurrency_cap=1,
            lifetime_grace_seconds=30, lifetime_poll_seconds=3, cleanup_seconds=180,
            rock_start_timeout_seconds=420, rock_max_start_attempts=5,
            sdk_retries=0, automatic_retries=0, fallback=False, store_diff=False,
            temperature=0, thinking_enabled=True, ledger='phase2c-p3-hardening-v14.sqlite')


def pinned(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise PermissionError('Frozen receipt changed: ' + path.name)
    return json.loads(raw)


def sealed_gate(path):
    gate = pinned(path, V6_GATE)
    assert gate['status'] == 'passed' and gate['rock_capacity'] == 6
    assert gate['remaining_active_instances'] == gate['model_calls'] == gate['tokens'] == 0
    assert [(w['wave'], w['status'], w['simultaneous_verified'], w['remaining_active_instances'],
             w['model_calls'], w['tokens']) for w in gate['waves']] == [
                 (0, 'passed', 6, 0, 0, 0), (1, 'passed', 6, 0, 0, 0)]
    return gate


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
    for version, name, digest, count in (('v1', V1_NAME, V1_DELIVERY, 329),
                                          ('v2', V2_NAME, V2_DELIVERY, 330),
                                          ('v3', V3_NAME, V3_DELIVERY, 331),
                                          ('v4', V4_NAME, V4_DELIVERY, 330),
                                          ('v5', V5_NAME, V5_DELIVERY, 333),
                                          ('v6', V6_NAME, V6_DELIVERY, 334),
                                          ('v7', V7_NAME, V7_DELIVERY, 336),
                                          ('v8', V8_NAME, V8_DELIVERY, 339),
                                          ('v9', V9_NAME, V9_DELIVERY, 356),
                                          ('v10', V10_NAME, V10_DELIVERY, 346),
                                          ('v11', V11_NAME, V11_DELIVERY, 352),
                                          ('v12', V12_NAME, V12_DELIVERY, 353)):
        path = (paid_dir / f'{version}_delivery.json' if paid_dir.name == 'prior'
                else paid_dir.parent / name / 'delivery_archive.json')
        if version == 'v12':
            receipt = pinned(path, V12_RECEIPT)
            assert receipt['worker_members'] == 20 and receipt['offline_tests_passed'] == 85
        elif version == 'v11':
            receipt = pinned(path, V11_RECEIPT)
            assert receipt['worker_members'] == 22 and receipt['offline_tests_passed'] == 79
        elif version == 'v10':
            receipt = pinned(path, V10_RECEIPT)
            assert receipt['worker_members'] == 458 and receipt['offline_tests_passed'] == 72
        elif version == 'v9':
            receipt = pinned(path, V9_RECEIPT)
            assert receipt['worker_members'] == 7 and receipt['postrun_offline_tests_passed'] == 67
        elif version == 'v8':
            receipt = pinned(path, V8_RECEIPT)
            assert receipt['platform_members'] == 12
            if paid_dir.name != 'prior':
                pinned(path.parent / 'request_bound_calibration.json', CALIBRATION)
        elif version == 'v7':
            receipt = pinned(path, V7_RECEIPT)
            assert receipt['worker_members'] == 393
        elif version == 'v6':
            receipt = pinned(path, V6_RECEIPT)
            sealed_gate(path.parent / 'rock_two_wave_gate.json')
        else:
            receipt = json.loads(path.read_bytes())
        assert receipt['sha256'] == digest and receipt['members'] == count
        assert receipt['object_suffix'] == f'round2_verse/{name}/delivery/evidence.tar.gz'
        assert receipt['all_member_sha256_verified']
        if version in ('v4', 'v8'):
            assert receipt['worker_artifact_status'] == 'absent_before_entry'
            assert receipt['nested_worker_members_verified'] is None and receipt['nested_platform_members_verified']
        else:
            assert receipt['nested_worker_members_verified']
        assert receipt['oss_cli_full_readback_verified']
    folder = p0_path.parent if paid_dir.name == 'prior' else paid_dir.parent / NAME
    bounds = pinned(folder / 'kimi_request_bounds.json', KIMI_SHA)
    assert bounds == dict(model=MODEL, model_list_verified=True, input_ceiling=AUTH['input_ceiling'],
                          historical_floor=AUTH['reservation_floor'], extra_reasoning_reserve=AUTH['extra_reasoning_reserve'],
                          wire_ceiling_policy=AUTH['wire_ceiling_policy'])
    calibration = pinned(folder / 'request_bound_calibration.json', CALIBRATION)
    assert calibration['wire_ceiling_policy'] == AUTH['wire_ceiling_policy']
    assert calibration['v7_delivery_sha256'] == V7_DELIVERY and calibration['count'] == 86
    assert calibration['bound_violations'] == calibration['under_estimates'] == 0
    assert calibration['max_input_upper'] <= AUTH['input_ceiling']
    assert calibration['safety_ratio']['min'] > 1
    new = json.loads(auth_path.read_bytes())
    if json.dumps(new, sort_keys=True) != json.dumps(AUTH, sort_keys=True):
        raise PermissionError('P3 authorization changed')
    return {**new, 'p0': 'passed'}
