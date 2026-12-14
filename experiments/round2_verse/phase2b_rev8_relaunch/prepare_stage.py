"""Prepare one reviewed metered stage from byte-verified formal gate sources."""
import argparse
import ast
import secrets
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from infra.oss import BUCKET, PREFIX, bucket
from ..phase2b_rev8_resume.model_policy import load_solver_lock
from ..phase2b_rev8_resume.approved_policy_candidate.gate_policy import STAGES, authorize_provider
from .prepare_gate import NAME, PAST, RUN, WORK, read, sha, sign_transfer, write
from .qualify import CANDIDATE, POLICY_OVERLAYS


def latest_calibration():
    runs = [p for p in WORK.glob('verse-phase2b-rev8-relaunch-calibration-*') if p.is_dir()]
    assert len(runs) == 1
    return runs[0]


def ledger_reference(stage):
    if stage == '2B-2':
        reference = read(PAST / 'historical_ledger_reference.json')
        assert reference['prior_calls'] == 1235 and reference['prior_charged_tokens'] == 6140709
        assert reference['prior_stage2_charged_tokens'] == 3641470
        assert reference['permanent_unknown_reserved_tokens'] == 300000
        assert reference['member']['sha256'] == read(CANDIDATE / 'approved_budget_policy.json')['prior_ledger_member_sha256']
        return reference
    prior = latest_calibration()
    plan = read(prior / 'plan.json')
    status = read(prior / 'latest-status.json')
    receipt = read(prior / 'cli_verified_receipt.json')
    index = read(prior / 'verified_archive_member_sha256.json')
    assert plan['stage'] == '2B-2' and status['terminal'] and status['exit_code'] == 0
    assert receipt['sha256'] == status['artifact']['sha256']
    assert receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified']
    return {'archive_key': plan['results_key'], 'sha256': receipt['sha256'],
            'bytes': receipt['bytes'], 'member': index['output/production-ledger.sqlite']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--stage', choices=('2B-2', '2B-3'), required=True)
    parser.add_argument('--api-config', type=Path, required=True)
    args = parser.parse_args()
    stage = args.stage
    run_label = 'calibration' if stage == '2B-2' else 'micro'
    run = WORK / f'verse-phase2b-rev8-relaunch-{run_label}-20261214-v1'
    assert not run.exists() and not (WORK / 'STOP_LOSS.json').exists()
    gates = {s: WORK / 'gates' / f'{s}.json' for s in STAGES[:STAGES.index(stage)]}
    expected = {s: sha(f) for s, f in gates.items()}
    authorize_provider(CANDIDATE / 'config.json', stage, gates, expected)
    solver = load_solver_lock({'gate_files': gates, 'expected_gate_hashes': expected})
    ledger = ledger_reference(stage)
    assert ledger['member']['type'] == 'file' and ledger['archive_key'].startswith(PREFIX)
    policy_sha = read(gates['2B-0'])['approved_policy_tested_source_overrides']
    assert set(policy_sha) == set(POLICY_OVERLAYS)
    plan = read(RUN / 'plan.json')
    index = read(RUN / 'verified_archive_member_sha256.json')
    proof = read(RUN / 'cli_verified_receipt.json')
    assert proof['all_member_sha256_verified'] and proof['oss_cli_full_readback_verified']
    assert proof['sha256'] == read(gates['2B-0'])['worker_archive_sha256']
    route = read(args.api_config)
    assert route['provider'] == 'bailian' and route['credential']['type'] == 'macos_keychain' and 'key' not in route
    host = urlsplit(route['base_url'])
    assert host.scheme == 'https' and host.hostname.endswith('.aliyuncs.com') and not host.username and not host.query
    bundle = run / 'bundle'
    bundle.mkdir(parents=True, mode=0o700)
    for name, digest in plan['source_manifest']['files'].items():
        path = RUN / 'bundle' / name
        assert sha(path) == digest == index['output/reviewed-source-snapshot/' + name]['sha256']
        dest = bundle / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    for name, digest in policy_sha.items():
        assert sha(CANDIDATE / name) == digest
        shutil.copyfile(CANDIDATE / name, bundle / 'phase2b_rev8_resume' / name)
    (bundle / 'worker.py').write_text('from phase2b_rev8_resume.experiment_worker import main\nraise SystemExit(main())\n')
    (bundle / 'gates').mkdir()
    for step, path in gates.items():
        shutil.copyfile(path, bundle / 'gates' / f'{step}.json')
    for original, path in [('future_imo_calibration_plan.json', 'imo_calibration_plan.json'),
                           ('future_swe_slice_plan.json', 'swe_slice_plan.json'),
                           ('future_swe_source_plan.json', 'swe_source_plan.json')]:
        if (bundle / path).exists():
            assert sha(bundle / path) == sha(PAST / original)
        else:
            shutil.copyfile(PAST / original, bundle / path)
    shutil.copyfile(bundle / 'phase2b_rev8_resume/micro_prompt_contracts.json', bundle / 'micro_prompt_contracts.json')
    source = read(bundle / 'swe_source_plan.json')
    slices = read(bundle / 'swe_slice_plan.json')
    imo = read(bundle / 'imo_calibration_plan.json')
    swe10 = slices['validation10_case_ids']
    assert len(swe10) == len(set(swe10)) == len(set(imo['opaque_validation10_ids'])) == 10
    assert not slices['sealed_test_ids_included'] and not imo['sealed_partition_located_or_read']
    train = slices['initial_train3_case_ids'] + slices['fallback_order_case_ids']
    validation = slices['micro_validation3_case_ids']
    assert len(validation) == 3 and set(validation).issubset(swe10)
    assert all(source['cases'][i]['role'] == 'train' for i in train)
    assert all(source['cases'][i]['role'] == 'val' for i in swe10)
    chosen = list(dict.fromkeys(swe10 if stage == '2B-2' else train + validation))
    prefix = PREFIX + f'round2_verse/{NAME}/{run.name}/'
    store = bucket()
    for name in ('status.json', 'results.tar.gz', 'setup-report.json',
                 'credential-envelope.json', 'credential-envelope-CLI.json'):
        assert not store.object_exists(prefix + name)

    def own(method, name, content_type=None):
        headers = {'Content-Type': content_type} if content_type else None
        return store.sign_url(method, prefix + name, 86400, headers=headers)

    def old(key):
        assert key.startswith(PREFIX)
        return store.sign_url('GET', key, 86400)

    mode = 'phase2b_rev8_resume_metered_experiment'
    nonce = secrets.token_hex(16)
    offline_inputs = read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']
    metered = {'mode': mode, 'stage': stage, 'model_calls_allowed': True, 'run_id': run.name,
               'base_url': route['base_url'], 'expected_gate_hashes': expected, 'credential_nonce': nonce,
               'envelope_get': own('GET', 'credential-envelope.json'),
               'envelope_receipt_get': own('GET', 'credential-envelope-CLI.json'),
               'status_put': own('PUT', 'status.json', 'application/json'),
               'results_put': own('PUT', 'results.tar.gz', 'application/octet-stream'),
               'record_archives_get': {source['cases'][i]['record_archive']['object_key']:
                                       old(source['cases'][i]['record_archive']['object_key']) for i in chosen},
               'image_get': {i: old(PREFIX + source['cases'][i]['image_cache']['object_suffix']) for i in chosen},
               'prepared_inputs_get': old(offline_inputs),
               'prior_ledger': {'archive_get': old(ledger['archive_key']), 'sha256': ledger['sha256'],
                                'bytes': ledger['bytes'], 'member': 'output/production-ledger.sqlite',
                                'member_sha256': ledger['member']['sha256'], 'member_bytes': ledger['member']['bytes']}}
    for name, value in [('private-transfer.json', sign_transfer(store, prefix)), ('private-probes.json', metered)]:
        path = bundle / name
        path.touch(mode=0o600, exist_ok=False)
        write(path, value)
    for path in bundle.rglob('*.py'):
        ast.parse(path.read_bytes(), filename=str(path))
    files = {p.relative_to(bundle).as_posix(): sha(p) for p in bundle.rglob('*')
             if p.is_file() and not p.name.startswith('private-')}
    manifest = {'baseline_commit': plan['source_manifest']['baseline_commit'], 'mode': mode, 'files': files,
                'scope': 'Exact formal Gate0 runtime with independently tested approved policy overlay and frozen workload'}
    write(bundle / 'source-manifest.json', manifest)
    write(run / 'plan.json', {'run_id': run.name, 'mode': mode, 'stage': stage, 'project': 'nebula_trial',
          'queue': 'nebula_dev', 'cpu': 12, 'gpu': 0, 'memory_mb': 24576, 'bucket': BUCKET, 'prefix': prefix,
          'status_key': prefix + 'status.json', 'results_key': prefix + 'results.tar.gz', 'source_manifest': manifest,
          'credential_envelope_key': prefix + 'credential-envelope.json',
          'credential_envelope_receipt_key': prefix + 'credential-envelope-CLI.json',
          'credential_nonce': nonce, 'expected_gate_hashes': expected, 'locked_executor': solver['model'],
          'locked_response_model_id': solver['response_model_id'], 'prior_ledger_archive_sha256': ledger['sha256'],
          'prior_ledger_member_sha256': ledger['member']['sha256'], 'image_prefetch_authorized': False})
    locator = run / 'credential-locator.json'
    locator.touch(mode=0o600, exist_ok=False)
    write(locator, {'api_config_path': str(args.api_config), 'credential': route['credential']})
    print(f'{stage} prepared from formal gate sources and the inherited ledger. No credential read.')


if __name__ == '__main__':
    main()
