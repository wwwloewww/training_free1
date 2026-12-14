"""Package the fresh formal zero gate and the offline Rev9 checks."""
import ast
import json
from pathlib import Path
import shutil

from infra.oss import PREFIX, bucket
from ..phase2b_rev8_resume.carry_policy import FIVE
from ..phase2b_rev8_resume.static_preflight import check
from .common import (ATTACHMENT_SHA, BASELINE, CALIBRATION_SHA, CAPS, LEDGER, NAME, PRIOR_PAID,
                     PRIOR_PUBLIC, PRIOR_ZERO, PUBLIC, SOURCE, WORK, ZERO, ZERO_SHA, read, sha,
                     sign_transfer, write)

PACKAGE = 'phase2b_rev8_resume'


def copy_verified(run, name, destination):
    digest = read(run / 'plan.json')['source_manifest']['files'][name]
    index = read(run / 'verified_archive_member_sha256.json')
    source = run / 'bundle' / name
    assert sha(source) == digest == index['output/reviewed-source-snapshot/' + name]['sha256']
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)


def main():
    assert not ZERO.exists() and not (WORK / 'STOP_LOSS.json').exists()
    history = read(PUBLIC / 'historical_integrity.json')
    assert history['status'] == 'passed' and history['baseline_commit'] == BASELINE
    assert history['archive_receipts_sha256'] == sha(WORK / 'archive_receipts.json')
    prior = read(PRIOR_PAID / 'cli_verified_receipt.json'); assert prior['sha256'] == CALIBRATION_SHA
    old = read(PRIOR_ZERO / 'cli_verified_receipt.json'); assert old['sha256'] == ZERO_SHA
    approval = {'approved': True, 'approved_attachment_sha256': ATTACHMENT_SHA, 'baseline_commit': BASELINE,
                'global_limit': 50_000_000, 'subcaps': CAPS, 'prior_calls': 1721, 'prior_confirmed_tokens': 14_585_042,
                'historical_permanent_unknown_tokens': 300_000, 'prior_calibration_archive_sha256': CALIBRATION_SHA,
                'prior_ledger_member_sha256': read(WORK / 'prior_calibration_members.json')[LEDGER]['sha256'],
                'historical_row_writes_authorized': False, 'new_paid_stage': '2B-3',
                'full_evolution_authorized': False, 'swe_headroom_waiver': True,
                'frozen_core_sha256': FIVE}
    write(PUBLIC / 'approved_budget_policy.json', approval)
    previous_plan = read(PRIOR_ZERO / 'plan.json')
    bundle = ZERO / 'bundle'; bundle.mkdir(parents=True, mode=0o700)
    index = read(PRIOR_ZERO / 'verified_archive_member_sha256.json')
    for name, digest in previous_plan['source_manifest']['files'].items():
        source = PRIOR_ZERO / 'bundle' / name
        assert sha(source) == digest == index['output/reviewed-source-snapshot/' + name]['sha256']
        dest = bundle / name; dest.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(source, dest)
    assert all(sha(bundle / PACKAGE / name) == digest for name, digest in FIVE.items())
    copy_verified(PRIOR_PAID, 'imo_calibration_plan.json', bundle / 'imo_calibration_plan.json')
    old_source = bundle / PACKAGE / 'test_worker.py'
    exact = old_source.read_text()
    first = "        run([sys.executable,'setup_rootless.py'],'phase2b_rev8_resume-setup',1500)"
    last = "        summary['task_image_preflight_passed']=True"
    assert exact.count(first) == exact.count(last) == 1
    wrapper = exact.replace(first, "        run([sys.executable,'-B','-m','phase2b_rev8_resume.rev9_preflight','policy'],'rev9-policy',420)\n" + first)
    wrapper = wrapper.replace(last, last + "\n        run([sys.executable,'-B','-m','phase2b_rev8_resume.rev9_preflight','grade'],'rev9-offline-IMO-grade',420)\n        summary['rev9_offline_calibration_passed']=True")
    (bundle / PACKAGE / 'rev9_zero_worker.py').write_text(wrapper)
    for name in ('rev9_budget.py', 'rev9_probes.py', 'rev9_preflight.py'):
        shutil.copyfile(SOURCE / name, bundle / PACKAGE / name)
    shutil.copyfile(PUBLIC / 'approved_budget_policy.json', bundle / PACKAGE / 'rev9_approval.json')
    shutil.copyfile(PRIOR_PUBLIC / 'calibration_budget_stop.json', bundle / 'rev9_prior_budget_stop.json')
    store = bucket(); prefix = PREFIX + f'round2_verse/{NAME}/{ZERO.name}/'
    case = read(bundle / 'swe_slice_plan.json')['validation10_case_ids'][0]
    image = read(bundle / 'swe_source_plan.json')['cases'][case]['image_cache']
    imo_input_key = read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']
    for key in ('status.json', 'setup-report.json', 'results.tar.gz'):
        assert not store.object_exists(prefix + key)
    mode = 'phase2b_rev8_resume_architecture_tests'
    config = {'mode': mode, 'model_calls_allowed': False, 'hard_token_budget': 0,
              'prepared_inputs_get': store.sign_url('GET', imo_input_key, 86400),
              'image_get': {case: store.sign_url('GET', PREFIX + image['object_suffix'], 86400)},
              'rev9_calibration_source': {'sha256': prior['sha256'], 'bytes': prior['bytes'],
                  'archive_get': store.sign_url('GET', prior['object_key'], 86400),
                  'selected': read(WORK / 'prior_calibration_members.json')},
              'status_put': store.sign_url('PUT', prefix + 'status.json', 86400, headers={'Content-Type': 'application/json'}),
              'results_put': store.sign_url('PUT', prefix + 'results.tar.gz', 86400, headers={'Content-Type': 'application/octet-stream'})}
    for name, value in (('private-transfer.json', sign_transfer(store, prefix)), ('private-offline.json', config)):
        target = bundle / name; target.touch(mode=0o600, exist_ok=False); write(target, value)
    for path in bundle.rglob('*.py'):
        ast.parse(path.read_bytes(), filename=str(path))
    policy = {'scope': 'Rev9 zero policy, unchanged 150 regression and offline score recovery', 'baseline_commit': BASELINE,
              'files': {path.relative_to(bundle).as_posix(): sha(path) for path in bundle.rglob('*')
                        if path.is_file() and not path.name.startswith('private-')}}
    write(bundle / 'source-manifest.json', policy)
    static = check(bundle / PACKAGE, bundle)
    assert static['AF_UNIX_max_checked_path_bytes'] == 88
    (bundle / 'worker.py').write_text('from phase2b_rev8_resume.rev9_zero_worker import main\nraise SystemExit(main())\n')
    policy['files']['worker.py'] = sha(bundle / 'worker.py')
    write(bundle / 'source-manifest.json', policy)
    write(ZERO / 'static-preflight.json', static)
    plan = {**previous_plan, 'run_id': ZERO.name, 'prefix': prefix, 'stage': '2B-0', 'mode': mode,
            'status_key': prefix+'status.json', 'results_key': prefix+'results.tar.gz', 'source_manifest': policy,
            'model_calls_authorized': False, 'algo_name': 'pytorch260'}
    write(ZERO / 'plan.json', plan)
    (WORK / 'gates').mkdir(exist_ok=True)
    print(json.dumps({'prepared': ZERO.name, 'source_files': len(policy['files']), 'socket_bytes': 88, 'model_calls': 0}))


if __name__ == '__main__':
    main()
