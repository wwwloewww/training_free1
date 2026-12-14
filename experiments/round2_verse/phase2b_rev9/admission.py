"""The approved two-number policy delta and its unchanged gate interface."""
import importlib.util
from pathlib import Path
import sys

from .common import CAPS, PRIOR_PAID, PUBLIC, WORK, read, sha

PACKAGE = 'phase2b_rev8_resume'
GATE0_EXTRA = 'approved50M_35M_and_historical_1721_row_migration'
GATE2_EXTRA = 'approved_swe8_headroom_waiver_and_official_imo10'
MODE = 'phase2b_rev9_metered_experiment'


def replace_once(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)


def config():
    prior = read(PRIOR_PAID / 'bundle' / PACKAGE / 'config.json')
    assert prior['hard_token_budget_phase2b'] == 20_000_000
    assert prior['substage_token_caps'] == {**CAPS, '2B-3': 11_000_000}
    return {**prior, 'hard_token_budget_phase2b': 50_000_000, 'substage_token_caps': CAPS,
            'rev9_approved_budget_policy_sha256': sha(PUBLIC / 'approved_budget_policy.json'),
            'rev9_zero_token_gate_required': True}


def gate_policy_source():
    original = (PRIOR_PAID / 'bundle' / PACKAGE / 'gate_policy.py').read_text()
    for old, new in (
        ("'2B-3': 11000000}", "'2B-3': 35000000}"),
        ("'hard_token_budget_phase2b': 20000000,", "'hard_token_budget_phase2b': 50000000,\n        'rev9_zero_token_gate_required': True,"),
        ("'approved13M_policy_fuse_and_historical_copy_migration'", repr(GATE0_EXTRA)),
        ("'both_domains_nonzero_unsaturated_and_valid_labels', 'budget_within_caps'},",
         "'both_domains_nonzero_unsaturated_and_valid_labels', 'budget_within_caps', " + repr(GATE2_EXTRA) + '},'),
        ("if stage not in STAGES[1:]:", "if stage != '2B-3':"),
    ):
        original = replace_once(original, old, new)
    anchor = "        if prior == '2B-0' and (gate.get('model_api_calls')"
    assert original.count(anchor) == 1
    original = original.replace(anchor, "        if gate.get('rev9_budget_approval_sha256') != config.get('rev9_approved_budget_policy_sha256'):\n            raise PermissionError('Rev9 approval missing from archived gate')\n        if prior == '2B-2' and (gate.get('human_headroom_waiver') is not True or gate.get('swe_officially_graded') != 8 or gate.get('imo_officially_graded') != 10 or gate.get('new_model_calls') != 0):\n            raise PermissionError('Rev9 authorized offline carry is required')\n" + anchor)
    return original


def load_policy(path):
    # The audited policy imports the same frozen scheduler as the Rev8 host.
    name = 'experiments.round2_verse.phase2b_rev8_resume._rev9_host_gate_policy'
    spec = importlib.util.spec_from_file_location(name, Path(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SUBCAPS == CAPS
    return module


def authorize_provider(config_path, stage, gate_files, expected_gate_hashes):
    assert not (WORK / 'STOP_LOSS.json').exists()
    sidecar = Path(config_path).with_name('gate_policy.py')
    if sidecar.is_file():
        assert sidecar.read_text() == gate_policy_source()
    else:
        sidecar = WORK / 'rev9_gate_policy.py'
        assert sidecar.read_text() == gate_policy_source()
    assert read(Path(config_path)) == config()
    return load_policy(sidecar).authorize_provider(config_path, stage, gate_files, expected_gate_hashes)
