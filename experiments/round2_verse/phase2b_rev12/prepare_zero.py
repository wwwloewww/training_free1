"""Prepare the independent Rev12 zero-Token acceptance worker."""
import ast
import hashlib
from pathlib import Path
import shutil

from infra.oss import PREFIX, bucket
from ..phase2b_rev8_resume.carry_policy import FIVE
from ..phase2b_rev8_resume.static_preflight import check
from .common import (ATTACHMENT_SHA, BASELINE, CALIBRATION_SHA, CAPS, LEDGER, LIMIT, NAME,
                     PACKAGE, PRIOR_CHARGED, PRIOR_CONFIRMED, PRIOR_PAID, PRIOR_RESERVED, PRIOR_SIZE,
                     PUBLIC, REVIEW_ARCHIVES, REV9_ZERO, REV9_ZERO_SHA, SOURCE, STAGE3_AVAILABLE,
                     WORK, ZERO, read, sha, sign_transfer, write)
from .admission import MODE
from .overlays import patch_actor, patch_coordinator, patch_paid_worker, patch_zero_worker
from .rev12_domains import IMO_BASE_PROMPT, expected_imo_manifest
from .rev12_preflight import paid_lifecycle, timeout_contract

FROZEN = {
    'pinned-evaluators/domains/imo/grading_utils.py': 'f8ec017e6dcc5e2a6297f8fa870421e47ee548486132fa0f8c172a976c358b6a',
    'pinned-evaluators/domains/report.py': 'cceed174a160ed6ac380da9e90afacc549537e1a57544ef04baceb8f29780fad',
    'frozen-imo-split-manifest.json': '802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62',
    **{f'{PACKAGE}/{name}': digest for name, digest in FIVE.items()},
}


def copy_snapshot(run, bundle):
    plan = read(run / 'plan.json')
    index = read(run / 'verified_archive_member_sha256.json')
    for name, digest in plan['source_manifest']['files'].items():
        source = run / 'bundle' / name
        assert sha(source) == digest == index['output/reviewed-source-snapshot/' + name]['sha256']
        target = bundle / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return plan


def assert_frozen(bundle):
    for file, digest in FROZEN.items():
        assert sha(bundle / file) == digest, file
    manifest = bundle / 'frozen-s0-imo-manifest.json'
    if manifest.exists():
        carry = read(WORK / 'reviewed_imo_carry.json')
        assert carry['core_sha256'] == FIVE
        assert sha(manifest) == carry['frozen_manifest_sha256']
        source = (bundle / PACKAGE / 'rev12_domains.py').read_text()
        assignment = next(node for node in ast.parse(source).body if isinstance(node, ast.Assign)
                          and any(getattr(target, 'id', None) == 'IMO_BASE_PROMPT' for target in node.targets))
        assert hashlib.sha256(ast.get_source_segment(source, assignment).encode()).hexdigest() == carry['imo_prompt_source_sha256']
        assert hashlib.sha256(IMO_BASE_PROMPT.encode()).hexdigest() == carry['imo_prompt_sha256']


def source_manifest(bundle, **fields):
    for path in bundle.rglob('*.py'):
        ast.parse(path.read_bytes(), filename=str(path))
    return {**fields, 'baseline_commit': BASELINE, 'files': {
        path.relative_to(bundle).as_posix(): sha(path) for path in sorted(bundle.rglob('*'))
        if path.is_file() and not path.name.startswith('private-') and path.name != 'source-manifest.json'
    }}


def main():
    assert not ZERO.exists() and not (WORK / 'STOP_LOSS.json').exists()
    history = read(PUBLIC / 'historical_integrity.json')
    assert history['status'] == 'passed' and history['baseline_commit'] == BASELINE
    assert history['full_cli_checks'] == 30 and history['full_member_verification_checks'] == 27
    assert history['archive_receipts_sha256'] == sha(WORK / 'archive_receipts.json')
    assert read(REV9_ZERO / 'cli_verified_receipt.json')['sha256'] == REV9_ZERO_SHA
    prior = read(PRIOR_PAID / 'cli_verified_receipt.json')
    assert prior['sha256'] == CALIBRATION_SHA
    selected = read(WORK / 'prior_calibration_members.json')
    carry = read(WORK / 'reviewed_ledger.json')
    source_archive = next(row for row in read(WORK / 'archive_receipts.json') if row['sha256'] == carry['archive_sha256'])
    assert source_archive['sha256'] == REVIEW_ARCHIVES['verse-rev11-micro-v1'] and source_archive['all_member_sha256_verified']
    approval = {
        'approved': True, 'approved_attachment_sha256': ATTACHMENT_SHA, 'baseline_commit': BASELINE,
        'global_limit': LIMIT, 'subcaps': CAPS, 'prior_calls': PRIOR_SIZE, 'prior_confirmed_tokens': PRIOR_CONFIRMED,
        'historical_permanent_unknown_tokens': PRIOR_RESERVED, 'prior_charged_tokens': PRIOR_CHARGED,
        'prior_calibration_archive_sha256': REVIEW_ARCHIVES['verse-rev11-imo-v1'],
        'prior_ledger_archive_sha256': source_archive['sha256'], 'prior_ledger_member_sha256': carry['ledger_member']['sha256'],
        'prior_ledger_rows_sha256': carry['all_ledger_rows_sha256'], 'historical_row_writes_authorized': False,
        'initial_2b3_remaining_tokens': STAGE3_AVAILABLE,
        'swe_headroom_waiver': True, 'frozen_core_sha256': FIVE, 'frozen_grader_and_split_sha256': {
            name: digest for name, digest in FROZEN.items() if not name.startswith(PACKAGE + '/')
        },
        'authorization_sequence': ['2B-0 zero-Token', '2B-1 verified carry', '2B-2 verified carry', '2B-3 one micro round'],
        'sdk_retries': 0, 'sealed_test_evaluation_authorized': False, 'image_prefetch_authorized': False,
        'stage1c_authorized': False, 'full_evolution_authorized': False, 'phase2c_execution_authorized': False,
    }
    write(PUBLIC / 'approved_budget_policy.json', approval)
    bundle = ZERO / 'bundle'
    bundle.mkdir(parents=True, mode=0o700)
    old_plan = copy_snapshot(REV9_ZERO, bundle)
    assert_frozen(bundle)
    package = bundle / PACKAGE
    for name in ('rev12_domains.py', 'rev12_budget.py', 'rev12_zero.py', 'rev12_preflight.py'):
        shutil.copyfile(SOURCE / name, package / name)
    shutil.copyfile(PUBLIC / 'approved_budget_policy.json', package / 'rev12_approval.json')
    write(bundle / 'frozen-s0-imo-manifest.json', expected_imo_manifest(read(bundle / 'frozen-s0-manifest.json')))
    assert_frozen(bundle)
    (package / 'rev12_actor.py').write_text(patch_actor((package / 'actor.py').read_text()))
    (package / 'rev12_coordinator.py').write_text(patch_coordinator((package / 'coordinator.py').read_text()))
    (package / 'rev12_zero_worker.py').write_text(patch_zero_worker((package / 'test_worker.py').read_text()))
    mode = 'phase2b_rev8_resume_architecture_tests'
    store = bucket()
    prefix = PREFIX + f'round2_verse/{NAME}/{ZERO.name}/'
    case = read(bundle / 'swe_slice_plan.json')['validation10_case_ids'][0]
    image = read(bundle / 'swe_source_plan.json')['cases'][case]['image_cache']
    imo_key = read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']
    for name in ('status.json', 'setup-report.json', 'results.tar.gz'):
        assert not store.object_exists(prefix + name)
    cfg = {
        'mode': mode, 'model_calls_allowed': False, 'hard_token_budget': 0,
        'prepared_inputs_get': store.sign_url('GET', imo_key, 86400),
        'image_get': {case: store.sign_url('GET', PREFIX + image['object_suffix'], 86400)},
        'rev9_calibration_source': {'sha256': prior['sha256'], 'bytes': prior['bytes'],
                                    'archive_get': store.sign_url('GET', prior['object_key'], 86400), 'selected': selected},
        'rev12_ledger_source': {'sha256': source_archive['sha256'], 'bytes': source_archive['bytes'],
                                'archive_get': store.sign_url('GET', source_archive['key'], 86400),
                                'member': carry['ledger_member'], 'expected_rows_sha256': carry['all_ledger_rows_sha256']},
        'status_put': store.sign_url('PUT', prefix + 'status.json', 86400, headers={'Content-Type': 'application/json'}),
        'results_put': store.sign_url('PUT', prefix + 'results.tar.gz', 86400, headers={'Content-Type': 'application/octet-stream'}),
    }
    for name, data in (('private-transfer.json', sign_transfer(store, prefix)), ('private-offline.json', cfg)):
        path = bundle / name
        path.touch(mode=0o600, exist_ok=False)
        write(path, data)
    worker = bundle / 'worker.py'
    worker.write_text('from phase2b_rev8_resume.test_worker import main\nraise SystemExit(main())\n')
    write(bundle / 'source-manifest.json', source_manifest(bundle, mode=mode))
    static = check(package, bundle)
    assert static['AF_UNIX_max_checked_path_bytes'] == 88
    assert len(str(Path('/checkpoint/binary/train_package/output/r0/actors/0005-outer_meta/socket/role.sock')).encode()) < 108
    static['paid_lifecycle'] = paid_lifecycle(patch_paid_worker((package / 'experiment_worker.py').read_text(), MODE))
    static['timeout_contract'] = timeout_contract(package)
    worker.write_text('from phase2b_rev8_resume.rev12_zero_worker import main\nraise SystemExit(main())\n')
    manifest = source_manifest(bundle, mode=mode, scope='Rev12 zero-Token legacy regression, archive autopsy, and native independent S0 routing')
    write(bundle / 'source-manifest.json', manifest)
    write(ZERO / 'static-preflight.json', static)
    plan = {**old_plan, 'run_id': ZERO.name, 'prefix': prefix, 'stage': '2B-0', 'mode': mode,
            'status_key': prefix + 'status.json', 'results_key': prefix + 'results.tar.gz',
            'source_manifest': manifest, 'model_calls_authorized': False}
    write(ZERO / 'plan.json', plan)
    (WORK / 'gates').mkdir(exist_ok=True)
    print(f'{ZERO.name} ready with {len(manifest["files"])} reviewed files. Model calls and credentials disabled.')


if __name__ == '__main__':
    main()
