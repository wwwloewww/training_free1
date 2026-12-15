"""Freeze the set of available OCI archives after the authorized transfer cutoff."""
import re
import time

from oss2.exceptions import NotFound

from infra.oss import PREFIX
from .common import NAME, SOURCE_RUN, WORK, read, sha, write
from .prefetch import direct_store

CUTOFF = WORK/'id110_transfer_cutoff.private.json'


def freeze():
    assert not CUTOFF.exists()
    source = SOURCE_RUN/'verified_metadata/id110_plan.private.json'
    index = read(SOURCE_RUN/'verified_archive_member_sha256.json')
    assert sha(source) == index['output/id110_plan.private.json']['sha256']
    rows = read(source)
    assert len(rows) == len({row['case_id'] for row in rows}) == 110
    storage = direct_store()
    available, excluded = {}, {}
    folder = WORK/'id110-image-receipts'
    prefix = f'round2_verse/{NAME}/id110-images/'
    for row in rows:
        case = row['case_id']
        receipt = folder/(case+'.json')
        current = read(receipt) if receipt.exists() else {}
        intent = receipt.with_suffix('.producer')
        candidate = current if current.get('status') in ('verified','uploaded') else (
            read(intent) if intent.exists() else None)
        if candidate is not None:
            key = candidate['object_suffix']
            assert re.fullmatch(re.escape(prefix)+r'[0-9a-f]{64}/image\.oci\.tar',key)
            try:
                head = storage.head_object(PREFIX+key)
            except NotFound:
                assert current.get('status') not in ('uploaded','verified')
            else:
                assert head.content_length == candidate['bytes']
                available[case] = {**candidate,'status':candidate.get('status','uploaded')}
                continue
        excluded[case] = {'last_receipt_status':current.get('status','no_receipt'),
                          'last_receipt_reason':current.get('reason','transfer_not_completed'),
                          'last_receipt_sha256':sha(receipt) if receipt.exists() else None,
                          'previous_attempt_receipts':len(list(folder.glob(case+'.attempt-*.json')))}
    assignments = read(WORK/'id110_assignments.private.json')
    assert {case for cases in assignments.values() for case in cases} <= available.keys()
    assert not available.keys() & excluded.keys()
    CUTOFF.touch(mode=0o600,exist_ok=False)
    write(CUTOFF, {'source_plan_sha256':sha(source),'frozen_unix':time.time(),
                   'public_retries_stopped':True,'available':available,'excluded':excluded})
    print(f'Frozen {len(available)} complete OSS archives and {len(excluded)} source transfer exclusions.')


if __name__ == '__main__':
    freeze()
