"""Package the exact repaired build for a fresh, formal zero-token gate."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess

from infra.oss import PREFIX, bucket
from ..phase2b_rev8_resume.static_preflight import check

ROOT = Path(__file__).resolve().parents[3]
NAME = 'phase2b_rev8_relaunch'
WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
PAST = WORK.parent / 'phase2b_rev8_resume'
REPAIR = WORK.parent / 'socket_fix_validation/verse-socket-fixcheck-20261214-v1'
RUN = WORK / 'verse-phase2b-rev8-relaunch-gate0-20261214-v1'
ATTACHMENT = Path('/Users/zhanghangrui/.codex/attachments/37b40f5c-8d7f-46ef-99ae-665f1a5cf6c4/pasted-text-1.txt')
APPROVAL_SHA = '6fe7446d84ebe741a2969b1e8b41544034c136838892d18e10daf3c8003fd5e0'
ATTACHMENT_SHA = 'daf375407c94082b7954c9325433f334aee48f472f8193daa7d166ae53a5255e'


def read(path):
    return json.loads(path.read_bytes())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sign_transfer(store, prefix):
    inventory = read(ROOT / 'work/storage_audit/20261210/storage_inventory.json')
    base, dependencies = [next(row for row in inventory['existing_objects']
                               if row['object_key'].endswith(suffix))
                          for suffix in ('python312-amd64.oci.tar', 'linux_site.tar.gz')]
    cpu_identity = read(ROOT / 'results/round1/stage1a_smoke/cpu_base_identity.json')
    return {
        'base_get': store.sign_url('GET', base['object_key'], 86400),
        'base_sha256': base['sha256'],
        'config_digest': cpu_identity['config_digest'],
        'dependencies_get': store.sign_url('GET', dependencies['object_key'], 86400),
        'dependencies_sha256': dependencies['sha256'],
        'report_put': store.sign_url('PUT', prefix + 'setup-report.json', 86400,
                                     headers={'Content-Type': 'application/json'}),
    }


def main():
    assert not (WORK / 'STOP_LOSS.json').exists()
    assert not any((RUN / name).exists() for name in ('plan.json', 'submit.intent.json', 'task.json'))
    assert sha(ATTACHMENT) == ATTACHMENT_SHA
    approved = ROOT / 'results/round2_verse/phase2b_rev8_resume/approved_budget_policy.json'
    failed = PAST / 'STOP_LOSS.json'
    assert sha(approved) == APPROVAL_SHA and read(failed)['status'] == 'failed'
    repair = read(ROOT / 'results/round2_verse/socket_fix_validation/repair_verification.json')
    assert repair['status'] == 'repair_verified_passed' and repair['model_api_calls'] == 0
    assert repair['worker_archive'] == read(REPAIR / 'cli_verified_receipt.json')
    assert read(REPAIR / 'platform-check.json')['status'] == 'SUCCESS'
    baseline = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    assert baseline == 'c43bbe648aebaf71ccda0593b8ca53ff6feba70f'
    tracked = subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\x00')
    assert not subprocess.check_output(['git', 'diff', 'HEAD', '--name-only'])
    write(WORK / 'historical_git_sha256.json', {p: sha(ROOT / p) for p in tracked if p})
    scope = {'user_goal': '继续推进附件，修复验证归档后重新启动正式阶段',
             'attachment_sha256': ATTACHMENT_SHA, 'baseline_commit': baseline,
             'prior_stop_loss_sha256': sha(failed), 'preserved_prior_gate_failure': True,
             'approved_budget_policy_sha256': APPROVAL_SHA,
             'repair_worker_archive_sha256': repair['worker_archive']['sha256']}
    write(PUBLIC / 'continuation_scope.json', scope)
    (WORK / 'gates').mkdir(exist_ok=True)
    plan = read(REPAIR / 'plan.json')
    original = plan['source_manifest']
    repair_index = read(REPAIR / 'verified_archive_member_sha256.json')
    bundle = RUN / 'bundle'
    bundle.mkdir(parents=True, mode=0o700, exist_ok=True)
    for name, digest in original['files'].items():
        source = REPAIR / 'bundle' / name
        assert sha(source) == digest
        assert repair_index['output/reviewed-source-snapshot/' + name] == {
            'type': 'file', 'bytes': source.stat().st_size, 'sha256': digest}
        target = bundle / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            assert sha(target) == digest
        else:
            shutil.copyfile(source, target)
    prefix = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
    store = bucket()
    for filename in ('status.json', 'results.tar.gz', 'setup-report.json'):
        assert not store.object_exists(prefix + filename)
    source = read(bundle / 'swe_source_plan.json')
    case = read(bundle / 'swe_slice_plan.json')['validation10_case_ids'][0]
    image = source['cases'][case]['image_cache']
    imo = read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']
    private = {
        'mode': 'phase2b_rev8_resume_architecture_tests', 'model_calls_allowed': False,
        'hard_token_budget': 0, 'stage1c_authorized': False, 'verse_remote_api_authorized': False,
        'new_test_gate_attempt': True, 'prepared_inputs_get': store.sign_url('GET', imo, 86400),
        'image_get': {case: store.sign_url('GET', PREFIX + image['object_suffix'], 86400)},
        'status_put': store.sign_url('PUT', prefix + 'status.json', 86400,
                                     headers={'Content-Type': 'application/json'}),
        'results_put': store.sign_url('PUT', prefix + 'results.tar.gz', 86400,
                                      headers={'Content-Type': 'application/octet-stream'}),
    }
    for name, value in (('private-transfer.json', sign_transfer(store, prefix)),
                        ('private-offline.json', private)):
        path = bundle / name
        path.touch(mode=0o600, exist_ok=False)
        write(path, value)
    manifest = {**original, 'baseline_commit': baseline,
                'source_origin': 'exact source members of the verified socket repair worker',
                'scope': 'Formal 2B-0 after explicit continuation, independent OSS and immutable history'}
    write(bundle / 'source-manifest.json', manifest)
    checked = check(bundle / 'phase2b_rev8_resume', bundle)
    write(RUN / 'static-preflight.json', checked)
    plan.update(run_id=RUN.name, prefix=prefix, mode=private['mode'], stage='2B-0',
                status_key=prefix + 'status.json', results_key=prefix + 'results.tar.gz',
                source_manifest=manifest)
    write(RUN / 'plan.json', plan)
    print(json.dumps({'gate': '2B-0', 'prepared': True, 'source_files': len(manifest['files']),
                      'socket_path_bytes': checked['AF_UNIX_max_checked_path_bytes'], 'model_calls': 0}))


if __name__ == '__main__':
    main()
