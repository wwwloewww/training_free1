"""Prepare one paid stage from its complete verified gate chain."""
import argparse
from pathlib import Path
import secrets
import shutil
from urllib.parse import urlsplit

from infra.oss import BUCKET, PREFIX, bucket

from ..phase2b_rev8_resume.model_policy import load_solver_lock
from .admission import MODE, authorize_provider, gate_policy_source
from .common import (LEDGER, MICRO, NAME, PACKAGE, PUBLIC, REVIEW_ARCHIVES, REVIEW_LEDGER_SHA,
                     WORK, ZERO, read, sha, sign_transfer, write)
from .overlays import patch_paid_worker, patch_stage_program
from .prepare_zero import assert_frozen, copy_snapshot, source_manifest
from .qualify import gates_for
from .rev12_preflight import paid_lifecycle, timeout_contract


def reviewed_overlays(bundle):
    package = bundle / PACKAGE
    shutil.copyfile(WORK / 'paid_config.json', package / 'config.json')
    (package / 'gate_policy.py').write_text(gate_policy_source())
    (package / 'rev12_paid_worker.py').write_text(patch_paid_worker((package / 'experiment_worker.py').read_text(), MODE))
    (package / 'rev12_stage_program.py').write_text(patch_stage_program((package / 'stage_program.py').read_text()))
    shutil.copyfile(package / 'micro_prompt_contracts.json', bundle / 'micro_prompt_contracts.json')
    (bundle / 'worker.py').write_text('from phase2b_rev8_resume.rev12_paid_worker import main\nraise SystemExit(main())\n')


def choose_swe(bundle):
    source = read(bundle / 'swe_source_plan.json')['cases']
    slices = read(bundle / 'swe_slice_plan.json')
    initial = slices['initial_train3_case_ids']
    train = initial + slices['fallback_order_case_ids']
    validation = slices['micro_validation3_case_ids']
    assert len(initial) == len(validation) == 3 and not set(train) & set(validation)
    assert set(validation) <= set(slices['validation10_case_ids']) and not slices['sealed_test_ids_included']
    assert all(source[item]['role'] == 'train' for item in train)
    assert all(source[item]['role'] == 'val' for item in validation)
    return list(dict.fromkeys(train + validation))


def prior_ledger(gates):
    carry = read(WORK / 'reviewed_ledger.json')
    receipt = next(row for row in read(WORK / 'archive_receipts.json') if row['sha256'] == carry['archive_sha256'])
    assert receipt['sha256'] == REVIEW_ARCHIVES['verse-rev11-micro-v1']
    assert receipt['all_member_sha256_verified'] and receipt['oss_cli_full_readback_verified']
    ledger = carry['ledger_member']
    assert ledger['sha256'] == REVIEW_LEDGER_SHA == read(gates['2B-2'])['verified_ledger_member_sha256']
    assert carry['all_ledger_rows_sha256'] == read(gates['2B-0'])['history_rows_sha256']
    return receipt, ledger, carry['all_ledger_rows_sha256']


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--api-config', type=Path, required=True)
    args = parser.parse_args()
    stage, run = '2B-3', MICRO
    assert not run.exists() and not (WORK / 'STOP_LOSS.json').exists()
    assert read(PUBLIC / 'phase2b_acceptance.json')['substage_status'][stage] == 'not_started'
    gates = gates_for(stage)
    expected = {key: sha(path) for key, path in gates.items()}
    authorize_provider(WORK / 'paid_config.json', stage, gates, expected)
    solver = load_solver_lock({'gate_files': gates, 'expected_gate_hashes': expected})
    assert solver['model'] == 'qwen3.7-plus-2026-05-26'
    route = read(args.api_config)
    assert route['provider'] == 'bailian' and route['credential']['type'] == 'macos_keychain' and 'key' not in route
    endpoint = urlsplit(route['base_url'])
    assert endpoint.scheme == 'https' and endpoint.hostname.endswith('.aliyuncs.com') and endpoint.username is None and not endpoint.query
    formal = read(ZERO / 'cli_verified_receipt.json')
    assert formal['all_member_sha256_verified'] and formal['oss_cli_full_readback_verified']
    assert formal['sha256'] == read(gates['2B-0'])['worker_archive_sha256']
    prior, ledger, rows_digest = prior_ledger(gates)
    bundle = run / 'bundle'
    bundle.mkdir(parents=True, mode=0o700)
    old_plan = copy_snapshot(ZERO, bundle)
    reviewed_overlays(bundle)
    assert_frozen(bundle)
    assert all(paid_lifecycle((bundle / PACKAGE / 'rev12_paid_worker.py').read_text()).values())
    assert timeout_contract(bundle / PACKAGE) == read(ZERO / 'static-preflight.json')['timeout_contract']
    assert sha(bundle / 'frozen-s0-imo-manifest.json') == sha(ZERO / 'verified_metadata/frozen-s0-imo-manifest.json')
    (bundle / 'gates').mkdir()
    for name, path in gates.items():
        shutil.copyfile(path, bundle / 'gates' / f'{name}.json')
    source = read(bundle / 'swe_source_plan.json')
    chosen = choose_swe(bundle)
    store = bucket()
    prefix = PREFIX + f'round2_verse/{NAME}/{run.name}/'
    for name in ('status.json', 'results.tar.gz', 'setup-report.json', 'credential-envelope.json', 'credential-envelope-CLI.json'):
        assert not store.object_exists(prefix + name)

    def own(method, name, mime=None):
        return store.sign_url(method, prefix + name, 86400, headers={'Content-Type': mime} if mime else None)

    def old(key):
        assert key.startswith(PREFIX)
        return store.sign_url('GET', key, 86400)

    nonce = secrets.token_hex(16)
    private = {
        'mode': MODE, 'stage': stage, 'model_calls_allowed': True, 'run_id': run.name, 'base_url': route['base_url'],
        'expected_gate_hashes': expected, 'credential_nonce': nonce,
        'envelope_get': own('GET', 'credential-envelope.json'), 'envelope_receipt_get': own('GET', 'credential-envelope-CLI.json'),
        'status_put': own('PUT', 'status.json', 'application/json'), 'results_put': own('PUT', 'results.tar.gz', 'application/octet-stream'),
        'record_archives_get': {source['cases'][i]['record_archive']['object_key']:
                                old(source['cases'][i]['record_archive']['object_key']) for i in chosen},
        'image_get': {i: old(PREFIX + source['cases'][i]['image_cache']['object_suffix']) for i in chosen},
        'prepared_inputs_get': old(read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']),
        'prior_ledger': {'archive_get': old(prior['key']), 'sha256': prior['sha256'], 'bytes': prior['bytes'],
                         'member': LEDGER, 'member_sha256': ledger['sha256'], 'member_bytes': ledger['bytes'],
                         'expected_rows_sha256': rows_digest},
    }
    for name, value in (('private-transfer.json', sign_transfer(store, prefix)), ('private-probes.json', private)):
        path = bundle / name
        path.touch(mode=0o600, exist_ok=False)
        write(path, value)
    manifest = source_manifest(bundle, mode=MODE, scope=stage, zero_gate_archive_sha256=formal['sha256'])
    write(bundle / 'source-manifest.json', manifest)
    plan = {
        **{key: old_plan[key] for key in ('project', 'queue', 'cpu', 'gpu', 'memory_mb')},
        'run_id': run.name, 'mode': MODE, 'stage': stage, 'bucket': BUCKET, 'prefix': prefix,
        'status_key': prefix + 'status.json', 'results_key': prefix + 'results.tar.gz', 'source_manifest': manifest,
        'expected_gate_hashes': expected, 'credential_nonce': nonce,
        'credential_envelope_key': prefix + 'credential-envelope.json',
        'credential_envelope_receipt_key': prefix + 'credential-envelope-CLI.json',
        'prior_ledger_archive_sha256': prior['sha256'], 'prior_ledger_member_sha256': ledger['sha256'],
        'locked_executor': solver['model'], 'locked_response_model_id': solver['response_model_id'],
        'image_prefetch_authorized': False,
    }
    write(run / 'plan.json', plan)
    locator = run / 'credential-locator.json'
    locator.touch(mode=0o600, exist_ok=False)
    write(locator, {'api_config_path': str(args.api_config), 'credential': route['credential']})
    print(f'{stage} prepared from the verified gate chain. No key read.')


if __name__ == '__main__':
    main()
