"""Assign the complete ID110 scope to a fixed set of sequential-case CPU shards."""
import argparse
from json import JSONDecodeError
import re

from oss2.exceptions import NotFound, RequestError

from infra.oss import PREFIX, bucket
from .common import NAME, OSS_PROBE, SOURCE_RUN, WORK, read, sha, write
from .cutoff import CUTOFF
from .prepare import bundle_job, signed_input

SHARD_SIZE = 10


def worker_oss_tool(store):
    proof = OSS_PROBE/'verified_metadata/oss_cli_probe.json'
    index = read(OSS_PROBE/'verified_archive_member_sha256.json')
    assert index['output/oss_cli_probe.json']['sha256'] == sha(proof)
    assert read(proof)['oss_cli_full_readback_verified']
    return signed_input(store,read(WORK/'ossutil_linux_receipt.json'))


def pending_readback(store, receipt):
    intent = receipt.with_suffix('.producer')
    probe = OSS_PROBE/'verified_metadata/oss_cli_probe.json'
    if not intent.is_file() or not probe.is_file():
        return None
    try:
        item = read(intent)
    except JSONDecodeError:
        return None
    prefix = f'round2_verse/{NAME}/id110-images/'
    assert re.fullmatch(re.escape(prefix) + r'[0-9a-f]{64}/image\.oci\.tar',item['object_suffix'])
    assert re.fullmatch('[0-9a-f]{64}',item['sha256']) and item['bytes'] > 0
    try:
        head = store.head_object(PREFIX+item['object_suffix'])
    except (NotFound, RequestError):
        return None
    assert head.content_length == item['bytes']
    return {**item,'status':'uploaded'}


def prepare(flush=False):
    source = SOURCE_RUN / 'verified_metadata/id110_plan.private.json'
    index = read(SOURCE_RUN/'verified_archive_member_sha256.json')
    assert index['output/id110_plan.private.json']['sha256'] == sha(source)
    rows = read(source)
    assert len(rows) == len({row['case_id'] for row in rows}) == 110
    assert all(row['pool']=='id_test110' and re.fullmatch('[0-9a-f]{24}',row['case_id']) for row in rows)
    archive = read(SOURCE_RUN/'cli_verified_receipt.json')
    assert archive['oss_cli_full_readback_verified'] and archive['all_member_sha256_verified']
    store = bucket()
    store.session.session.trust_env = False
    name = 'output/id110_records.private.json'
    records = {**signed_input(store,archive),'member':index[name]}
    assignment_path = WORK/'id110_assignments.private.json'
    assignments = read(assignment_path) if assignment_path.exists() else {}
    assigned = {key for group in assignments.values() for key in group}
    assert len(assigned) == sum(map(len,assignments.values()))
    cutoff = read(CUTOFF)['available'] if CUTOFF.exists() else None
    if cutoff is not None:
        assert assigned <= cutoff.keys()
    ready = []
    for row in rows:
        identity = row['case_id']
        receipt = WORK/'id110-image-receipts'/(identity+'.json')
        if identity in assigned:
            continue
        if cutoff is not None:
            result = cutoff.get(identity)
        else:
            result = read(receipt) if receipt.is_file() else None
            if result is None or result['status']=='transfer_unresolved':
                result = pending_readback(store,receipt)
        if result and result['status'] in ('verified','uploaded','excluded'):
            ready.append((row,result))
    remaining = (len(cutoff) if cutoff is not None else 110)-len(assigned)
    made = []
    while ready:
        # Release an early real control, then follow the flow of verified
        # uploads. Larger groups share one rootless engine setup.
        minimum = (1, 4)[len(assignments)] if len(assignments)<2 else SHARD_SIZE//2
        if len(ready)<minimum and len(ready)!=remaining and not flush:
            break
        count = minimum if len(assignments)<2 else SHARD_SIZE
        group, ready = ready[:count], ready[count:]
        run = WORK/f'verse-phase2c0-id110-s{len(assignments):02d}-v1'
        assert not run.exists()
        copies, signed_images = [], {}
        runtime = {'records':records,'image_get':signed_images}
        for row,result in group:
            identity = row['case_id']
            status = result['status']
            case = {key:row[key] for key in ('case_id','pool','instance_id','language')}
            if status in ('verified','uploaded'):
                if status == 'verified':
                    assert result['oss_cli_full_readback_verified'] and result['all_oci_blob_sha256_verified']
                elif 'oss_tool' not in runtime:
                    runtime['oss_tool'] = worker_oss_tool(store)
                case['image_cache'] = {key:result[key] for key in ('object_suffix','sha256','bytes','image_id','manifest_digest')}
                signed_images[identity] = store.sign_url('GET',PREFIX+result['object_suffix'],86400)
            case.update(image_status=status,source_reason=result.get('reason'))
            copies.append(case)
        bundle_job(store,run,'id110_compatibility',runtime,
                   shared_engine=True,private_files={'private-shard.json':copies})
        assignments[run.name] = [row['case_id'] for row,_ in group]
        remaining -= len(group)
        temporary = assignment_path.with_suffix('.pending')
        temporary.touch(mode=0o600,exist_ok=True)
        write(temporary,assignments)
        temporary.replace(assignment_path)
        made.append(run)
    return made



if __name__ == '__main__':
    argparse.ArgumentParser().parse_args()
    prepare()
