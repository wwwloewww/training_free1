"""Host-only explicit approval and prior-gate verification, before key access."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path

STAGES = ('2B-0', '2B-1', '2B-2', '2B-3')
SUBCAPS = {'2B-0': 0, '2B-1': 4000000, '2B-2': 13000000, '2B-3': 11000000}
CRITERIA = {
    '2B-0': {'legacy_51_regression', 'role_message_caps', 'fixed_g_hygiene',
             'imo_nine_contracts', 'dual_rail_fixture_cycle', 'synthetic_budget_fuse',
             's0_integrity_pre_call', 'UID_private_inputs_isolation', 'PID_private_and_concurrent_isolation', 'historical_integrity', 'codec_history_symmetry_and_strict_rejection','native_tools_stream_history_and_strict_rejection','registered_executor_ladder_and_coach_SHA_policy','frozen_five_SHA_carry_and_pacing_epoch_unknown_contracts','Rev8_image_cache_status_lock_full_carry_contracts','real_zero_token_SWE_image_lifecycle','private_engine_reaping_stress_and_original256_role','approved13M_policy_fuse_and_historical_copy_migration'},
    '2B-1': {'qwen_json_closure_at_least_95pct', 'qwen_zero_unknown',
             'qwen_safe_output_bounds', 'zero_fallback_and_retries', 'budget_within_caps','registered_executor_locked','bounded_cross_family_diagnostics_completed','five_frozen_core_and_verified_carry','coach_proactive_pacing_verified'},
    '2B-2': {'both_offline_graders_normal', 'zero_firewall_violations',
             'no_systemic_runtime_or_codec_fault', 'SWE_real_failure_headroom',
             'SWE_no_infrastructure_collapse', 'both_domains_nonzero_unsaturated_and_valid_labels', 'budget_within_caps'},
}


def validate_config(config):
    fixed = {
        'native_OpenAI_tools_protocol_authorized': True, 'optional_model_token_cap': 600000, 'schema': 'verse-phase2b-rev8-resume/v1', 'rev8_authorized': True, 'phase2b_stoploss_accepted': True, 'image_prefetch_authorized': False, 'phase2a_accepted': True,
        'stage1c_authorized': False, 'verse_phase2b_smoke_authorized': True,
        'verse_full_evolution_authorized': False,
        'sealed_test_model_eval_authorized': False,
        'hard_token_budget_phase2b': 20000000,
        'native_driver_direct_execution_allowed': False, 'chroot_enabled': False,
        'sdk_retries': 0, 'stop_after_phase2b_push': True,
        'cpu': 12, 'memory_MB': 24576, 'gpu': 0,
        'micro_rounds': 1, 'micro_candidates': 1, 'outer_updates': 1,
        'max_output_tokens': 32768, 'temperature': 0, 'thinking_enabled': True,
        'solver_max_calls_per_imo_question': 8, 'codec_contract':'VERSE_NATIVE_OPENAI_TOOLS_V1',
    }
    for name, expected in fixed.items():
        actual = config.get(name)
        if type(actual) is not type(expected) or actual != expected:
            raise PermissionError('Frozen Phase2B policy mismatch: ' + name)
    probe = {'primary_dialogs':20,'candidate_dialogs':10,'standard_turns':6,'primary_stress_dialogs':1,'stress_turns':12,'primary_minimum_successes':19,'within_model_decode_failure_censors_other_dialogs':False,'model_boundary_mandatory_stop':True}
    actual=config.get('probe_suite')
    if not isinstance(actual,dict) or actual!=probe or any(type(actual[k]) is not type(v) for k,v in probe.items()):
        raise PermissionError('Rev4 probe suite cannot be reduced or censored')
    if config.get('substage_token_caps') != SUBCAPS or any(type(x) is not int for x in config['substage_token_caps'].values()) or config.get('weights') != []:
        raise PermissionError('Budget or weight policy mismatch')
    if config.get('role_message_caps_including_system') != {'executor': 220, 'optimizer': 140, 'outer_meta': 80} or any(type(x) is not int for x in config['role_message_caps_including_system'].values()):
        raise PermissionError('Message cap policy mismatch')
    if config.get('role_max_turns') != {'executor': 100, 'optimizer': 60, 'outer_meta': 30} or any(type(x) is not int for x in config['role_max_turns'].values()):
        raise PermissionError('Turn policy mismatch')
    if config.get('executor_ladder')!=['qwen3.7-plus-2026-05-26','qwen3.8-flash'] or config.get('retired_verse_executor')!='qwen3.6-plus-2026-04-02' or config.get('executor_stress_must_pass') is not True:raise PermissionError('Registered executor ladder cannot be relaxed')
    from .scheduler import validate_policy
    validate_policy(config.get('pacing_policy'))
    return True


def authorize_provider(config_path, stage, gate_files, expected_gate_hashes):
    """Called by the trusted launcher. No environment variable grants authority.

    Gate hashes are pinned into the next reviewed execution manifest; roles do
    not receive this configuration, receipt chain or the provider credential.
    """
    raw = Path(config_path).read_bytes()
    config = json.loads(raw)
    validate_config(config)
    if stage not in STAGES[1:]:
        raise PermissionError('No provider or credential access in 2B-0')
    for prior in STAGES[:STAGES.index(stage)]:
        data = Path(gate_files[prior]).read_bytes()
        expected = expected_gate_hashes[prior]
        if not isinstance(expected, str) or len(expected) != 64 or hashlib.sha256(data).hexdigest() != expected:
            raise PermissionError('Prior gate identity mismatch')
        gate = json.loads(data)
        if gate.get('schema') != 'verse-phase2b-rev8-resume-gate/v1' or gate.get('substage') != prior or gate.get('status') != 'passed':
            raise PermissionError('Prior gate not passed')
        if gate.get('config_sha256') != hashlib.sha256(raw).hexdigest() or gate.get('oss_cli_full_readback_verified') is not True:
            raise PermissionError('Gate approval or full readback evidence missing')
        criteria = gate.get('criteria')
        if not isinstance(criteria, dict) or set(criteria) != CRITERIA[prior] or not all(v is True for v in criteria.values()):
            raise PermissionError('A mandatory prior criterion failed')
        if prior == '2B-0' and (gate.get('model_api_calls') != 0 or gate.get('api_tokens') != 0 or gate.get('legacy_tests_passed') != 51 or gate.get('imo_contract_tests_passed') != 9):
            raise PermissionError('Zero-token architecture gate incomplete')
    return config
