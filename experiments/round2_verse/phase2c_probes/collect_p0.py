"""Read P0 outputs through OSS CLI and enforce execution order."""

from hashlib import sha256
import io
import json
import tarfile

from ..phase2b_rev8_relaunch.control import TERMINAL
from ..phase2b_rev8_resume import history_layered
from .history import PUBLIC, WORK, read, write
from .p0_control import RUN as REGRESSION
from .rock_control import RUN as ROCK


def collect(run, name):
    plan, state, platform = [read(run / item) for item in ('plan.json', 'latest-status.json', 'platform-check.json')]
    assert platform['status'] in TERMINAL and state['terminal']
    assert state['model_api_calls'] == state['api_tokens'] == 0 and state['model_key_read'] is False
    record = {'key': plan['results_key'], 'layout': 'output', 'kind': 'phase2c_probes',
              **{k: state['artifact'][k] for k in ('sha256', 'bytes', 'members')}}
    digest, raw = history_layered.full_read(record, True)
    assert digest == record['sha256'] and history_layered.members(raw, record) == record['members']
    write(run / 'cli_verified_receipt.json', {**record, 'full_oss_cli_readback': True, 'all_members_verified': True})
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        if platform['status'] != 'SUCCESS' or state['exit_code']:
            member = archive.extractfile('output/failure.private.log').read()
            (run / 'failure.private.log').write_bytes(member)
            raise RuntimeError(f'P0 regression failed before acceptance, evidence {sha256(member).hexdigest()[:12]}')
        output = json.load(archive.extractfile('output/' + name))
        if name == 'rock_production_gate.json':
            epochs = archive.extractfile('output/rock_experiments.private.json').read()
            (run / 'rock_experiments.private.json').write_bytes(epochs)
    return {**output, 'nebula_task_id': platform['task_id'], 'verified_worker_archive_sha256': digest}


def main():
    try:
        result = collect(REGRESSION, 'phase2c1_orchestrator_preflight.json')
    except RuntimeError:
        write(WORK / 'STOP_LOSS.json', {'stage': '2C-P0', 'reason': 'Core regression failed', 'model_calls': 0})
        raise
    assert result['historical_regression_passed'] == 162 and result['rounds_completed'] == 6
    assert result['resume_recomputed'] == 0 and result['model_calls'] == 0
    write(PUBLIC / 'phase2c1_orchestrator_preflight.json', result)
    rock = collect(ROCK, 'rock_production_gate.json')
    assert rock['remaining_active_instances'] == 0
    assert read(ROCK / 'handoff_cleanup.json')['encrypted_objects_remaining'] == 0
    selected = rock['selected_swe_backend']
    if selected == 'rock_sandbox':
        assert rock['status'] == 'passed' and rock['nebula_direct_rock_api']
        assert rock['three_simultaneously_alive'] and len(rock['verified_auto_clear_seconds']) == 3
        assert min(rock['verified_auto_clear_seconds']) >= 3600
    else:
        assert selected == 'nebula_podman_oss'
    write(PUBLIC / 'rock_production_gate.json', rock)
    gate = {
        'p0': 'passed', 'paid_probes_authorized': False, 'selected_swe_backend': selected, 'max_total_tokens': 5_000_000,
        'authorizations': {'stage1c_authorized': False, 'verse_full_evolution_authorized': False,
                           'phase2c_1_evolution_authorized': False, 'sealed_test_model_eval_authorized': False},
    }
    write(PUBLIC / 'p0_acceptance.json', gate)


if __name__ == '__main__':
    main()
