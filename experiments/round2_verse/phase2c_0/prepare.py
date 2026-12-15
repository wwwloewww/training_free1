"""Package distinct no-model Linux jobs and scoped OSS capabilities."""
import argparse
import ast
from pathlib import Path
import shutil

from infra.oss import BUCKET, PREFIX, bucket
from ..phase2b_rev12.prepare_zero import FROZEN, copy_snapshot
from .common import (BASELINE, NAME, OSS_PROBE, PUBLIC, REV12_WORK, ROOT, SOURCE, SOURCE_RUN, WORK, ZERO,
                     read, sha, sign_transfer, write)

TEMPLATE = REV12_WORK / 'verse-rev12-zero-v1'
PACKAGE = 'phase2b_rev8_resume'


def signed_input(store, receipt):
    key = receipt.get('key') or receipt.get('object_key')
    assert key.startswith(PREFIX)
    return {'get': store.sign_url('GET', key, 86400),
            **{item: receipt[item] for item in ('bytes', 'sha256')}}


def pool():
    earlier = ROOT / 'work/round2_verse/phase2b/extended_pool_source.json'
    plan = read(earlier)
    split = ROOT / 'work/round2_verse/phase2a/upstream/data/splits/swe_test.json'
    assert sha(split) == plan['input_sha256']['splits/swe_test.json']
    ids = read(split)['instance_ids']
    rows = [row for row in plan['cases'] if row['pool'] == 'id_test110']
    assert len(rows) == len(ids) == len(set(ids)) == 110
    assert {row['instance_id'] for row in rows} == set(ids)
    return rows


def bundle_job(store, run, operation, configure, shared_engine=False, private_files=None):
    history = read(PUBLIC / 'historical_integrity.json')
    assert history['status'] == 'passed' and history['full_cli_checks'] == 33
    assert history['archive_receipts_sha256'] == sha(WORK / 'archive_receipts.json')
    bundle = run / 'bundle'
    bundle.mkdir(parents=True, mode=0o700)
    template = copy_snapshot(TEMPLATE, bundle)
    for filename, digest in FROZEN.items():
        assert sha(bundle / filename) == digest
    for name in ('worker.py', 'source_lookup.py', 'audit.py', 'audit_tests.py', 'forensics.py', 'compatibility.py',
                 'readback.py'):
        path = SOURCE / name
        if path.is_file():
            shutil.copyfile(path, bundle / name)
    prefix = PREFIX + f'round2_verse/{NAME}/{run.name}/'
    assert all(not store.object_exists(prefix + name) for name in ('status.json', 'results.tar.gz', 'setup-report.json'))
    cfg = {
        'operation': operation, 'model_calls_allowed': False, 'hard_token_budget': 0,
        'phase2c_paid_execution_authorized': False, 'sealed_test_model_eval_authorized': False,
        'stage1c_authorized': False, 'verse_full_evolution_authorized': False,
        'chroot_enabled': False, 'sdk_retries': 0,
        'status_put': store.sign_url('PUT', prefix+'status.json', 86400, headers={'Content-Type':'application/json'}),
        'results_put': store.sign_url('PUT', prefix+'results.tar.gz', 86400, headers={'Content-Type':'application/octet-stream'}),
        **configure,
    }
    specs = {'private-offline.json': cfg, **(private_files or {})}
    if shared_engine:
        specs['private-transfer.json'] = sign_transfer(store, prefix)
    for name, value in specs.items():
        assert name.startswith('private-')
        path = bundle / name
        path.touch(mode=0o600, exist_ok=False)
        write(path, value)
    files = {}
    for path in sorted(bundle.rglob('*')):
        if path.is_file() and not path.name.startswith('private-'):
            if path.suffix == '.py':
                ast.parse(path.read_bytes(), filename=str(path))
            files[path.relative_to(bundle).as_posix()] = sha(path)
    manifest = {'baseline_commit': BASELINE, 'operation': operation, 'files': files,
                'model_calls_allowed': False, 'hard_token_budget': 0}
    write(bundle / 'source-manifest.json', manifest)
    write(run / 'plan.json', {**{field:template[field] for field in ('project', 'queue', 'gpu', 'cpu', 'memory_mb')},
          'run_id': run.name, 'stage': '2C-0', 'bucket': BUCKET, 'prefix': prefix,
          'status_key': prefix + 'status.json', 'results_key': prefix + 'results.tar.gz',
          'source_manifest': manifest, 'model_calls_authorized': False})
    print(f'{run.name} is prepared. Model credentials and requests are disabled.')


def prepare_source(store):
    old = ROOT / 'work/round2_verse'
    parquet = read(old / 'phase2b/id_parquet_cache_receipt.json')
    reader = read(old / 'phase2a/dependency-assets/duckdb.json')
    assert parquet['official_lfs_sha256_verified'] and parquet['full_oss_cli_verified']
    assert reader['official_pypi_digest_matches'] and reader['oss_cli_full_readback_verified']
    bundle_job(store, SOURCE_RUN, 'id110_sources', {
        'reader': {**signed_input(store, reader), 'filename': reader['filename']},
        'datasets': [signed_input(store, parquet)],
    }, private_files={'private-id110.json': pool()})


def prepare_forensics(store):
    audit = read(WORK / 'rev12_micro_member_index.json')
    bundle = TEMPLATE / 'bundle'
    case = read(bundle / 'swe_slice_plan.json')['validation10_case_ids'][0]
    image = read(bundle / 'swe_source_plan.json')['cases'][case]['image_cache']
    imo = read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']
    archive = audit['archive']
    index = audit['members']
    members = {name:record for name,record in index.items()
               if name.startswith(('output/real-job/g-assets/', 'output/real-job/private-records/')) or name in
               ('output/smoke_g.diff', 'output/smoke_g.export.json', 'output/micro_selection.private.json')}
    assert len([name for name in members if name.startswith('output/real-job/g-assets/')]) == 7
    config = {'original': {**signed_input(store, archive), 'members': members},
              'prepared_inputs_get': store.sign_url('GET', imo, 86400),
              'image_get': {case:store.sign_url('GET', PREFIX + image['object_suffix'], 86400)},
              'source_archive_sha256': archive['sha256']}
    base = read(ROOT / 'results/round2_verse/phase2a_preflight/compatibility_freeze.json')['rows']
    validated_ids = [row['instance_id'] for row in base if row['domain'] == 'swe' and row['role'] == 'val']
    id110 = [row['instance_id'] for row in pool()]
    assert len(validated_ids) == 50 and not set(id110) & set(validated_ids)
    old_pool = read(ROOT / 'work/round2_verse/phase2b/extended_pool_source.json')
    heldout_ids = [row['instance_id'] for row in old_pool['cases'] if row['pool'] == 'ood_0726']
    assert len(heldout_ids) == 107
    bundle_job(store, ZERO, 'forensics_and_tests', config, shared_engine=True,
               private_files={'private-deny-ids.json': validated_ids + id110 + heldout_ids})


def prepare_oss_probe(store):
    utility = read(WORK/'ossutil_linux_receipt.json')
    fixture = max(read(WORK/'archive_receipts.json'),key=lambda row:row['bytes'])
    bundle_job(store,OSS_PROBE,'oss_cli_readback_probe',{
        'oss_tool':signed_input(store,utility),'fixture':signed_input(store,fixture),
    })


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('operation', choices=('source', 'forensics','oss-probe'))
    operation = parser.parse_args().operation
    {'source':prepare_source, 'forensics':prepare_forensics,'oss-probe':prepare_oss_probe}[operation](bucket())
