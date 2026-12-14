"""Prepare the one paid micro round only after all three Rev9 gates pass."""
import argparse
import ast
from pathlib import Path
import secrets
import shutil
from urllib.parse import urlsplit

from infra.oss import BUCKET, PREFIX, bucket
from ..phase2b_rev8_resume.carry_policy import FIVE
from ..phase2b_rev8_resume.model_policy import load_solver_lock
from .admission import MODE, PACKAGE, authorize_provider, gate_policy_source, replace_once
from .common import BASELINE, CALIBRATION_SHA, LEDGER, MICRO, NAME, PRIOR_PAID, PUBLIC, WORK, ZERO, read, sha, sign_transfer, write


def reviewed_overlays(bundle):
    package = bundle / PACKAGE
    shutil.copyfile(WORK / 'micro_config.json', package / 'config.json')
    (package / 'gate_policy.py').write_text(gate_policy_source())
    worker_path = package / 'experiment_worker.py'
    worker = worker_path.read_text()
    worker = replace_once(worker, 'from .epoch_budget import EpochBudget', 'from .rev9_budget import Rev9Epoch as EpochBudget')
    worker = replace_once(worker, "stage in ('2B-2', '2B-3')", "stage == '2B-3'")
    worker = replace_once(worker, 'phase2b_rev8_resume_metered_experiment', MODE)
    worker = replace_once(worker, 'rev8_model_api_calls=len(e[\'events\']) - 1235, rev8_api_tokens=e[\'confirmed_tokens\'] - 5840709',
                          'rev8_model_api_calls=len(e[\'events\']) - 1721, rev8_api_tokens=e[\'confirmed_tokens\'] - 14585042')
    marker = '        budget = EpochBudget(ledger_path)'
    worker = replace_once(worker, marker, marker + '\n        (out / \'ledger_policy_migration.json\').write_text(json.dumps(budget.policy_migration, indent=2))')
    worker_path.write_text(worker)
    coordinator = package / 'coordinator.py'
    coordinator.write_text(replace_once(coordinator.read_text(),
        'from .visibility import PROBES, ProbeFirewall, scalar_feedback',
        'from .visibility import PROBES, scalar_feedback\nfrom .rev9_probes import Rev9ProbeFirewall as ProbeFirewall'))
    (bundle / 'worker.py').write_text('from phase2b_rev8_resume.experiment_worker import main\nraise SystemExit(main())\n')
    return {f'{PACKAGE}/{name}' for name in ('config.json', 'gate_policy.py', 'experiment_worker.py', 'coordinator.py')} | {'worker.py'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--api-config', type=Path, required=True)
    args = parser.parse_args()
    assert not MICRO.exists() and not (WORK / 'STOP_LOSS.json').exists()
    acceptance = read(PUBLIC / 'phase2b_acceptance.json')
    assert acceptance['substage_status'] == {'2B-0':'passed','2B-1':'passed','2B-2':'passed','2B-3':'not_started'}
    assert acceptance['model_API_key_read'] is False
    gates = {stage: WORK / 'gates' / f'{stage}.json' for stage in ('2B-0', '2B-1', '2B-2')}
    expected = {stage: sha(path) for stage, path in gates.items()}
    authorize_provider(WORK / 'micro_config.json', '2B-3', gates, expected)
    solver = load_solver_lock({'gate_files': gates, 'expected_gate_hashes': expected})
    assert solver['model'] == 'qwen3.7-plus-2026-05-26'
    route = read(args.api_config)
    assert route['provider'] == 'bailian' and route['credential']['type'] == 'macos_keychain' and 'key' not in route
    endpoint = urlsplit(route['base_url'])
    assert endpoint.scheme == 'https' and endpoint.hostname.endswith('.aliyuncs.com') and endpoint.username is None and not endpoint.query
    formal = read(ZERO / 'cli_verified_receipt.json')
    assert formal['all_member_sha256_verified'] and formal['oss_cli_full_readback_verified']
    assert formal['sha256'] == read(gates['2B-0'])['worker_archive_sha256']
    members = read(ZERO / 'verified_archive_member_sha256.json')
    gate_manifest = read(ZERO / 'plan.json')['source_manifest']['files']
    bundle = MICRO / 'bundle'; bundle.mkdir(parents=True, mode=0o700)
    for name, digest in gate_manifest.items():
        source = ZERO / 'bundle' / name
        assert sha(source) == digest == members['output/reviewed-source-snapshot/' + name]['sha256']
        target = bundle / name; target.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(source, target)
    overlays = reviewed_overlays(bundle)
    for name, digest in gate_manifest.items():
        if name not in overlays:
            assert sha(bundle / name) == digest
    assert all(sha(bundle / PACKAGE / name) == digest for name, digest in FIVE.items())
    (bundle / 'gates').mkdir()
    for stage, path in gates.items():
        shutil.copyfile(path, bundle / 'gates' / f'{stage}.json')
    shutil.copyfile(bundle / PACKAGE / 'micro_prompt_contracts.json', bundle / 'micro_prompt_contracts.json')
    source = read(bundle / 'swe_source_plan.json'); slices = read(bundle / 'swe_slice_plan.json')
    train = slices['initial_train3_case_ids'] + slices['fallback_order_case_ids']
    validation = slices['micro_validation3_case_ids']
    assert len(slices['initial_train3_case_ids']) == len(validation) == 3 and not set(train) & set(validation)
    assert set(validation) <= set(slices['validation10_case_ids']) and not slices['sealed_test_ids_included']
    assert all(source['cases'][i]['role'] == 'train' for i in train)
    assert all(source['cases'][i]['role'] == 'val' for i in validation)
    chosen = list(dict.fromkeys(train + validation))
    store = bucket(); prefix = PREFIX + f'round2_verse/{NAME}/{MICRO.name}/'
    for name in ('status.json','results.tar.gz','setup-report.json','credential-envelope.json','credential-envelope-CLI.json'):
        assert not store.object_exists(prefix+name)
    def own(method, name, ctype=None):
        return store.sign_url(method, prefix+name, 86400, headers={'Content-Type':ctype} if ctype else None)
    def old(key):
        assert key.startswith(PREFIX)
        return store.sign_url('GET', key, 86400)
    previous = read(PRIOR_PAID / 'cli_verified_receipt.json')
    ledger = read(WORK / 'prior_calibration_members.json')[LEDGER]
    assert previous['sha256'] == CALIBRATION_SHA and ledger['sha256'] == read(PUBLIC/'approved_budget_policy.json')['prior_ledger_member_sha256']
    nonce = secrets.token_hex(16)
    private = {'mode':MODE, 'stage':'2B-3', 'model_calls_allowed':True, 'run_id':MICRO.name, 'base_url':route['base_url'],
               'expected_gate_hashes':expected, 'credential_nonce':nonce,
               'envelope_get':own('GET','credential-envelope.json'), 'envelope_receipt_get':own('GET','credential-envelope-CLI.json'),
               'status_put':own('PUT','status.json','application/json'), 'results_put':own('PUT','results.tar.gz','application/octet-stream'),
               'record_archives_get':{source['cases'][i]['record_archive']['object_key']:old(source['cases'][i]['record_archive']['object_key']) for i in chosen},
               'image_get':{i:old(PREFIX+source['cases'][i]['image_cache']['object_suffix']) for i in chosen},
               'prepared_inputs_get':old(read(bundle/'imo_input_restore_plan.json')['source_archive']['object_key']),
               'prior_ledger':{'archive_get':old(previous['object_key']),'sha256':CALIBRATION_SHA,'bytes':previous['bytes'],
                               'member':LEDGER,'member_sha256':ledger['sha256'],'member_bytes':ledger['bytes']}}
    for name,value in (('private-transfer.json',sign_transfer(store,prefix)),('private-probes.json',private)):
        path = bundle / name; path.touch(mode=0o600, exist_ok=False); write(path,value)
    for file in bundle.rglob('*.py'):
        ast.parse(file.read_bytes(),filename=str(file))
    files = {p.relative_to(bundle).as_posix():sha(p) for p in bundle.rglob('*')
             if p.is_file() and not p.name.startswith('private-')}
    manifest = {'baseline_commit':BASELINE,'mode':MODE,'files':files, 'zero_gate_archive_sha256':formal['sha256'],
                'explicit_reviewed_overlays':sorted(overlays),'scope':'single 2B-3 micro round'}
    write(bundle/'source-manifest.json',manifest)
    plan = {'run_id':MICRO.name,'mode':MODE,'stage':'2B-3','project':'nebula_trial','queue':'nebula_dev','cpu':12,'gpu':0,
            'memory_mb':24576,'bucket':BUCKET,'prefix':prefix,'status_key':prefix+'status.json','results_key':prefix+'results.tar.gz',
            'source_manifest':manifest,'expected_gate_hashes':expected,'credential_nonce':nonce,
            'credential_envelope_key':prefix+'credential-envelope.json','credential_envelope_receipt_key':prefix+'credential-envelope-CLI.json',
            'prior_ledger_archive_sha256':CALIBRATION_SHA,'prior_ledger_member_sha256':ledger['sha256'],
            'locked_executor':solver['model'],'locked_response_model_id':solver['response_model_id'],'image_prefetch_authorized':False}
    write(MICRO/'plan.json',plan)
    locator = MICRO/'credential-locator.json'; locator.touch(mode=0o600,exist_ok=False)
    write(locator,{'api_config_path':str(args.api_config),'credential':route['credential']})
    print('Rev9 2B-3 prepared from all three signed gates. No credential read.')


if __name__ == '__main__':
    main()
