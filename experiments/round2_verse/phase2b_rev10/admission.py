"""Bind the verified gate chain and Rev10-only budget to paid workers."""
import importlib.util
from pathlib import Path

from ..phase2b_rev9.admission import replace_once
from .common import CAPS, LIMIT, PACKAGE, PRIOR_PAID, PUBLIC, WORK, read, sha

MODE = 'phase2b_rev10_metered_experiment'
GATE0 = 'rev10_dual_neutral_s0_and_50M_14p5M_35M_migration'
GATE2 = 'rev10_clean_imo10_offline_and_swe8_human_waiver'


def config():
    previous = read(PRIOR_PAID / 'bundle' / PACKAGE / 'config.json')
    return {**previous, 'hard_token_budget_phase2b': LIMIT, 'substage_token_caps': CAPS,
            'rev10_approved_budget_policy_sha256': sha(PUBLIC / 'approved_budget_policy.json'),
            'rev10_zero_token_gate_required': True}


def gate_policy_source():
    original = (PRIOR_PAID / 'bundle' / PACKAGE / 'gate_policy.py').read_text()
    edits = (
        ("'2B-2': 13000000, '2B-3': 11000000", "'2B-2': 14500000, '2B-3': 35000000"),
        ("'hard_token_budget_phase2b': 20000000,", "'hard_token_budget_phase2b': 50000000,\n        'rev10_zero_token_gate_required': True,"),
        ("'approved13M_policy_fuse_and_historical_copy_migration'", repr(GATE0)),
        ("'both_domains_nonzero_unsaturated_and_valid_labels', 'budget_within_caps'},",
         "'both_domains_nonzero_unsaturated_and_valid_labels', 'budget_within_caps', " + repr(GATE2) + '},'),
        ("if stage not in STAGES[1:]:", "if stage not in ('2B-2', '2B-3'):"),
        ("    for prior in STAGES[:STAGES.index(stage)]:",
         "    required=set(STAGES[:STAGES.index(stage)])\n"
         "    if set(gate_files)!=required or set(expected_gate_hashes)!=required:raise PermissionError('Exact gate chain required')\n"
         "    for prior in STAGES[:STAGES.index(stage)]:"),
        ("        criteria = gate.get('criteria')",
         "        if gate.get('rev10_budget_approval_sha256') != config.get('rev10_approved_budget_policy_sha256'):\n"
         "            raise PermissionError('Rev10 approval identity missing')\n"
         "        if prior in ('2B-0','2B-1') and (gate.get('model_api_calls')!=0 or gate.get('api_tokens')!=0):\n"
         "            raise PermissionError('Rev10 zero-call gate required')\n"
         "        if prior=='2B-2':\n"
         "            metrics=gate['imo']\n"
         "            if (gate.get('human_headroom_waiver') is not True or gate.get('swe_officially_graded')!=8\n"
         "                or gate.get('new_model_calls')!=10 or metrics.get('n')!=10 or metrics.get('offline_grader') is not True\n"
         "                or metrics.get('grader_llm_calls')!=0 or metrics.get('valid_label_rate')!=1\n"
         "                or not 0<metrics.get('exact_label_accuracy',0)<1 or metrics.get('unknown_requests')!=0\n"
         "                or metrics.get('firewall_violations')!=0 or metrics.get('protocol_violations')!=0\n"
         "                or len(gate.get('verified_ledger_member_sha256',''))!=64):\n"
         "                raise PermissionError('Verified clean IMO calibration required')\n"
         "        criteria = gate.get('criteria')"),
    )
    if "'approved13M_policy_fuse_and_historical_copy_migration'" not in original:
        original = replace_once(original, "'private_engine_reaping_stress_and_original256_role'}",
                                "'private_engine_reaping_stress_and_original256_role', 'approved13M_policy_fuse_and_historical_copy_migration'}")
    for old, new in edits:
        original = replace_once(original, old, new)
    return original


def load_policy(path):
    module_name = 'experiments.round2_verse.phase2b_rev8_resume._rev10_host_gate_policy'
    spec = importlib.util.spec_from_file_location(module_name, Path(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SUBCAPS == CAPS
    return module


def authorize_provider(config_path, stage, gate_files, expected_gate_hashes):
    assert not (WORK / 'STOP_LOSS.json').exists()
    sidecar = Path(config_path).with_name('gate_policy.py')
    if not sidecar.exists():
        sidecar = WORK / 'rev10_gate_policy.py'
    assert sidecar.read_text() == gate_policy_source()
    assert read(Path(config_path)) == config()
    return load_policy(sidecar).authorize_provider(config_path, stage, gate_files, expected_gate_hashes)
