"""Abort precisely the authorized 32 Phase 2C-0 incomplete uploads."""

from hashlib import sha256
import json

from oss2 import MultipartUploadIterator
from ..phase2c_0.prefetch import direct_store
from .history import CLOSED, PUBLIC, WORK, read, write


def main():
    assert read(PUBLIC / 'historical_integrity.json')['status'] == 'passed'
    store = direct_store()
    intent = WORK / 'oss_multipart_abort_intent.private.json'

    def inventory():
        return sorted([upload.key, upload.upload_id]
                      for upload in MultipartUploadIterator(store, prefix=CLOSED))

    pending = inventory()
    if intent.exists():
        approved = read(intent)
    else:
        assert len(pending) == 32
        assert all(k.startswith(CLOSED + 'id110-images/') for k, _ in pending)
        approved = pending
        write(intent, approved)
    assert len(approved) == 32 and all(k.startswith(CLOSED + 'id110-images/') for k, _ in approved)
    assert all(item in approved for item in pending)
    for key, upload_id in pending:
        store.abort_multipart_upload(key, upload_id)
    remaining = inventory()
    assert not remaining
    write(PUBLIC / 'oss_multipart_cleanup.json', {
        'before': 32, 'aborted': 32, 'remaining_incomplete_uploads': 0,
        'intent_sha256': sha256(json.dumps(approved, separators=(',', ':')).encode()).hexdigest(),
        'completed_object_operations': 0,
    })


if __name__ == '__main__':
    main()
