"""Mac-side 16 MiB Registry → private OSS transport for the approved ID110 scope."""
import argparse
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import re
import tarfile
import threading
import time

import oss2
import requests
from urllib3.exceptions import HTTPError as StreamError
from infra.oss import BUCKET, PREFIX, bucket
from ..cache_public_image import BlobReader, MultipartSink, PublicRegistry, RANGE_BYTES
from ..verify_oci import verify
from .common import NAME, ROOT, SOURCE_RUN, WORK, read, sha, write

DIGEST = re.compile(r'sha256:[a-f0-9]{64}')
SCOPE = PREFIX + f'round2_verse/{NAME}/'
PART_BYTES = 8 * 1024**2


class RegistryLookupError(OSError):
    """The public registry could not be reached for a manifest lookup."""


class PipelinedSink(MultipartSink):
    """Compute the producer SHA while one ordered OSS writer commits parts."""

    def __init__(self, store, key):
        super().__init__(store, key)
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.pending = deque()
        self.part_number = 0

    def enqueue(self, operation, *args):
        if len(self.pending) >= 3:
            self.parts.append(self.pending.popleft().result())
        self.part_number += 1
        assert self.part_number <= 10000
        number = self.part_number

        def upload():
            return oss2.models.PartInfo(number, operation(*args, number).etag)

        self.pending.append(self.executor.submit(upload))

    def flush_part(self, data):
        self.enqueue(lambda payload, number: self.store.upload_part(
            self.key, self.upload, number, payload), data)

    def copy_verified_range(self, data, source_key, start):
        assert not self.buffer and PART_BYTES <= len(data) <= RANGE_BYTES and len(data) % PART_BYTES == 0
        assert source_key.startswith(PREFIX + 'round2_verse/phase2a/')
        self.enqueue(lambda last, number: self.store.upload_part_copy(
            BUCKET, source_key, (start, last), self.key, self.upload, number), start + len(data) - 1)
        self.sha.update(data)
        self.bytes += len(data)
        self.server_copied_bytes += len(data)

    def copy_prefix(self, key, start, length, digest):
        assert key.startswith(PREFIX + 'round2_verse/phase2a/')
        assert self.bytes == 0 and 1024**2 <= length <= 4 * 1024**3
        self.enqueue(lambda number: self.store.upload_part_copy(
            BUCKET, key, (start, start + length - 1), self.key, self.upload, number))
        self.sha = digest.copy()
        self.bytes = self.server_copied_bytes = length

    def finish(self):
        if self.buffer:
            self.flush_part(bytes(self.buffer))
            self.buffer.clear()
        for pending in self.pending:
            self.parts.append(pending.result())
        self.executor.shutdown()
        self.store.complete_multipart_upload(self.key, self.upload, self.parts)

    def abort(self):
        self.executor.shutdown(cancel_futures=True)
        super().abort()


def direct_store():
    store = bucket()
    store.session.session.trust_env = False
    return store


def verified_prior_archives():
    for scope in ('public-image-cache', 'public-input-cache'):
        root = ROOT / 'work/round2_verse/phase2a' / scope
        for path in sorted(root.glob('*/verified_blob_ranges.json')):
            prior, producer, proof = (read(path), read(path.with_name('producer_receipt.json')),
                                      read(path.with_name('cli_verified_receipt.json')))
            assert prior['key'] == producer['key'] and prior['key'].startswith(PREFIX + 'round2_verse/phase2a/')
            assert prior['archive_sha256'] == producer['sha256'] == proof['outer_sha256']
            assert proof['oss_cli_full_readback_verified'] and proof['all_oci_blob_sha256_verified']
            for blob in prior['ranges']:
                assert DIGEST.fullmatch(blob['digest']) and 0 < blob['offset'] < producer['bytes']
                assert 0 < blob['bytes'] <= producer['bytes'] - blob['offset']
            yield prior


def verified_prior_ranges():
    index = {}
    for prior in verified_prior_archives():
        for blob in prior['ranges']:
            index.setdefault(blob['digest'], {**blob, 'key':prior['key']})
    return index


class SharedPrefixes:
    """Hash reusable contiguous tar members once and server-copy them per image."""

    def __init__(self):
        sequences = {}
        for archive in verified_prior_archives():
            rows = sorted(archive['ranges'],key=lambda row:row['offset'])
            for start, initial in enumerate(rows):
                end = initial['offset'] - 512
                for stop in range(start, min(start+12, len(rows))):
                    row = rows[stop]
                    if row['offset'] - 512 != end:
                        break
                    end = row['offset'] + ((row['bytes']+511)//512)*512
                    length = end - (initial['offset']-512)
                    if length > 4 * 1024**3:
                        break
                    if length >= 256 * 1024**2:
                        group = tuple((row['digest'],row['bytes']) for row in rows[start:stop+1])
                        sequences.setdefault(group,(archive['key'],initial['offset']-512,length))
        self.candidates = sorted(sequences.items(),key=lambda value:value[1][2],reverse=True)
        self.verified = {}
        self.lock = threading.Lock()

    def match(self, descriptors):
        for group, (key,start,length) in self.candidates:
            if all(descriptors.get(digest) == size for digest,size in group):
                with self.lock:
                    if group not in self.verified:
                        self.verified[group] = self.hash_prefix(group,key,start,length)
                    return group, key, start, length, self.verified[group]
        return None

    @staticmethod
    def hash_prefix(group,key,start,length):
        # The outer producer hash is over the exact bytes later copied by OSS.
        # Check the historical tar member framing and each official digest.
        outer = hashlib.sha256()
        segments = ((offset,min(RANGE_BYTES,start+length-offset))
                    for offset in range(start,start+length,RANGE_BYTES))

        def load_range(offset, size):
            response = direct_store().get_object(key,byte_range=(offset,offset+size-1))
            try:
                assert response.status == 206 and response.content_length == size
                payload = response.read(size)
                assert len(payload) == size and response.read(1) == b''
                return payload
            finally:
                response.close()

        with ThreadPoolExecutor(max_workers=4) as readers:
            pending = deque(readers.submit(load_range,*span) for _,span in zip(range(4),segments))
            buffer = memoryview(b'')

            def consume(size):
                nonlocal buffer
                data = bytearray()
                while len(data) < size:
                    if not buffer:
                        buffer = memoryview(pending.popleft().result())
                        next_span = next(segments,None)
                        if next_span:
                            pending.append(readers.submit(load_range,*next_span))
                    count = min(len(buffer),size-len(data))
                    data.extend(buffer[:count])
                    buffer = buffer[count:]
                outer.update(data)
                return bytes(data)

            for digest, size in group:
                header = tarfile.TarInfo.frombuf(consume(512),'utf-8','strict')
                assert header.isfile() and header.size == size
                assert header.name == 'blobs/sha256/' + digest.split(':',1)[1]
                member = hashlib.sha256()
                remaining = size
                while remaining:
                    chunk = consume(min(1024**2,remaining))
                    member.update(chunk)
                    remaining -= len(chunk)
                assert 'sha256:'+member.hexdigest() == digest
                assert consume((-size)%512) == b'\0' * ((-size)%512)
            assert not pending and not buffer
        return outer


def declared_image(reference):
    match = re.fullmatch(r'docker\.io/(swerebench/[a-z0-9_.-]+):([A-Za-z0-9_.-]+)', reference)
    if not match:
        raise ValueError('Unexpected image namespace for the approved ID110 pool')
    return match.groups()


def registry_manifest(reference):
    repository, tag = declared_image(reference)
    client = PublicRegistry(repository)
    digest, raw = client.manifest(tag)
    manifest = json.loads(raw)
    if 'manifests' in manifest:
        candidates = [entry for entry in manifest['manifests']
                      if entry.get('platform',{}).get('architecture') == 'amd64'
                      and entry.get('platform',{}).get('os') == 'linux']
        if len(candidates) != 1:
            raise ValueError('The registry does not identify a unique Linux AMD64 image')
        digest, raw = client.manifest(candidates[0]['digest'])
        manifest = json.loads(raw)
    assert manifest['schemaVersion'] == 2 and DIGEST.fullmatch(digest)
    return client, digest, raw, manifest


def registry_metadata(reference):
    for attempt in range(3):
        try:
            return registry_manifest(reference)
        except (requests.ConnectionError,requests.Timeout,StreamError) as error:
            if attempt == 2:
                raise RegistryLookupError('Could not read the approved official manifest') from error
            time.sleep(2**(attempt+1))


def copy_public_blob(client, digest, size, deadline, sink, readers):
    local = threading.local()

    def load(offset):
        if not hasattr(local,'client'):
            local.client = PublicRegistry(client.repo)
            local.client.token = client.token
        end = min(offset+RANGE_BYTES,size)
        data = bytearray()
        for attempt in range(4):
            if time.monotonic() > deadline:
                raise TimeoutError('Public image transfer wall limit')
            start = offset+len(data)
            try:
                with local.client.open('blobs/'+digest,start=start,total=size) as reply:
                    while offset+len(data) < end:
                        count = min(1024**2,end-offset-len(data))
                        chunk = reply.raw.read(count,decode_content=False)
                        if not chunk:
                            raise OSError('Public byte range ended early')
                        data.extend(chunk)
                    if end == min(start+RANGE_BYTES,size):
                        assert reply.raw.read(1,decode_content=False) == b''
                return data
            except requests.HTTPError:
                raise
            except (OSError,StreamError):
                if attempt == 3 or offset+len(data) == end:
                    raise
                local.client.session.close()
                local.client.blob_locations.clear()
                time.sleep(2**attempt)

    whole = hashlib.sha256()
    offsets = iter(range(0,size,RANGE_BYTES))
    with ThreadPoolExecutor(max_workers=readers) as pipeline:
        pending = deque(pipeline.submit(load,offset) for _,offset in zip(range(readers),offsets))
        while pending:
            data = pending.popleft().result()
            offset = next(offsets,None)
            if offset is not None:
                pending.append(pipeline.submit(load,offset))
            whole.update(data)
            sink.write(data)
    assert 'sha256:'+whole.hexdigest() == digest


def transport(reference, prior_ranges, intent, shared, verify_remotely, range_workers):
    client, digest, raw, manifest = registry_metadata(reference)
    store = direct_store()
    key = SCOPE + 'id110-images/' + digest.split(':',1)[1] + '/image.oci.tar'
    image = manifest['config']['digest']
    if store.object_exists(key):
        if not intent.is_file():
            raise FileExistsError('A pre-existing scoped object requires a producer receipt')
        result = read(intent)
        assert result['object_suffix'] == key.removeprefix(PREFIX)
        assert result['image_id'] == image and result['manifest_digest'] == digest
        return confirm_transport(key, result, verify_remotely)
    descriptors = {entry['digest']:entry['size'] for entry in (manifest['config'], *manifest['layers'])}
    assert all(DIGEST.fullmatch(d) and type(size) is int and size > 0 for d,size in descriptors.items())
    assert sum(descriptors.values()) < 50*1024**3
    prefix = shared.match(descriptors) if shared else None
    sink = PipelinedSink(store,key)
    remaining_bytes = sum(descriptors.values()) - (sum(size for _,size in prefix[0]) if prefix else 0)
    # The observed Mac WAN path can deliver only about 70 KiB/s per stream.
    deadline = time.monotonic() + max(7200, remaining_bytes // (64 * 1024) + 900)

    def header(name, bytes_count):
        info = tarfile.TarInfo(name)
        info.size = bytes_count
        value = info.tobuf(format=tarfile.USTAR_FORMAT)
        assert len(value) == 512
        sink.write(value)

    def pad(size):
        sink.write(b'\0' * ((-size) % 512))

    def member(name,data):
        header(name,len(data))
        sink.write(data)
        pad(len(data))

    reused = 0
    try:
        if prefix:
            group,key_source,start,length,outer = prefix
            sink.copy_prefix(key_source,start,length,outer)
            for blob,size in group:
                reused += size
                del descriptors[blob]
        selected = {'schemaVersion':2, 'manifests':[{'mediaType':manifest['mediaType'],'digest':digest,
                    'size':len(raw),'platform':{'os':'linux','architecture':'amd64'},
                    'annotations':{'org.opencontainers.image.ref.name':reference}}]}
        member('oci-layout',b'{"imageLayoutVersion":"1.0.0"}')
        member('index.json',json.dumps(selected).encode())
        member('blobs/sha256/'+digest.split(':',1)[1],raw)
        for blob,size in descriptors.items():
            prior = prior_ranges.get(blob)
            if not prior and range_workers > 1 and size > RANGE_BYTES:
                header('blobs/sha256/'+blob.split(':',1)[1],size)
                copy_public_blob(client,blob,size,deadline,sink,range_workers)
                pad(size)
                continue
            if prior:
                def open_blob(start, previous=prior, total=size):
                    count = total-start
                    source = store.get_object(previous['key'],byte_range=(previous['offset']+start,previous['offset']+start+count-1))
                    if source.status != 206 or source.content_length != count:
                        source.close()
                        raise ValueError('Known OSS blob range changed')
                    return source
                assert size == prior['bytes']
            else:
                def open_blob(start, value=blob, total=size):
                    return client.open('blobs/'+value,start=start,total=total) if total>RANGE_BYTES or start else client.open('blobs/'+value)
            reader = BlobReader(open_blob(0),size,blob,deadline,open_blob)
            header('blobs/sha256/'+blob.split(':',1)[1],size)
            if prior:
                reused += size
                if sink.buffer:
                    sink.write(reader.read(min(size,PART_BYTES-len(sink.buffer))))
                while reader.size-reader.bytes >= PART_BYTES:
                    count = min(RANGE_BYTES,((reader.size-reader.bytes)//PART_BYTES)*PART_BYTES)
                    offset = prior['offset']+reader.bytes
                    sink.copy_verified_range(reader.read(count),prior['key'],offset)
            while reader.bytes < reader.size:
                sink.write(reader.read(min(1024**2,reader.size-reader.bytes)))
            reader.validate()
            pad(size)
        sink.write(b'\0'*1024)
        sink.write(b'\0'*((-sink.bytes)%10240))
        result = {'object_suffix':key.removeprefix(PREFIX),'sha256':sink.sha.hexdigest(),'bytes':sink.bytes,
                  'image_id':image,'manifest_digest':digest,'reused_verified_blob_bytes':reused,
                  'server_copied_shared_tar_prefix':bool(prefix)}
        intent.touch(mode=0o600,exist_ok=True)
        write(intent,result)
        sink.finish()
    except BaseException:
        try:
            sink.abort()
        except oss2.exceptions.OssError:
            pass
        raise
    return confirm_transport(key, result, verify_remotely)


def confirm_transport(key, result, verify_remotely):
    evidence = {**result,'range_bytes':RANGE_BYTES,'local_image_bytes_saved':0}
    if verify_remotely:
        return {**evidence,'status':'uploaded','oss_cli_full_readback_verified':False,
                'all_oci_blob_sha256_verified':False}
    proof = verify(BUCKET,key,result['sha256'],result['bytes'],result['image_id'])
    assert proof['oss_cli_full_readback_verified'] and proof['all_oci_blob_sha256_verified']
    return {**evidence,'status':'verified','oss_cli_full_readback_verified':True,'all_oci_blob_sha256_verified':True}


def collect_transfers(rows, destination, workers, retry_transient=False, retry_case=None, start_at=0, limit=None,
                      verify_remotely=False, range_workers=1, existing_failures_only=False):
    allowed = {row['case_id']:row for row in rows}
    assert len(allowed) == 110 and all(row['pool']=='id_test110' for row in rows)
    prior = verified_prior_ranges()
    shared = SharedPrefixes()
    destination.mkdir(parents=True,exist_ok=True,mode=0o700)
    assert 1 <= workers <= 12
    assert 1 <= range_workers <= 4
    assert 0 <= start_at < len(allowed) and (limit is None or 0 < limit <= len(allowed))
    assert not existing_failures_only or retry_transient
    if retry_case is not None:
        assert retry_transient and retry_case in allowed
        assert read(destination/(retry_case+'.json'))['status'] == 'transfer_unresolved'

    def transfer(case):
        item = allowed[case]
        path = destination/(case+'.json')
        if path.exists():
            previous = read(path)
            if previous['status'] != 'transfer_unresolved' or not retry_transient:
                return previous
        if item.get('source_exclusion'):
            result = {'status':'excluded','reason':item['source_exclusion']}
        else:
            try:
                result = transport(item['image_reference'],prior,path.with_suffix('.producer'),shared,verify_remotely,
                                   range_workers)
            except requests.HTTPError as error:
                code = error.response.status_code
                unavailable = code == 404
                result = {'status':'excluded' if unavailable else 'transfer_unresolved',
                          'reason':'registry_manifest_or_blob_missing' if unavailable else 'registry_http_error',
                          'http_status':code}
            except Exception as error:
                result = {'status':'transfer_unresolved','reason':type(error).__name__}
        if path.exists():
            write(path.with_name(f'{case}.attempt-{time.time_ns()}.json'),read(path))
        temporary = path.with_suffix('.pending')
        write(temporary,result)
        temporary.replace(path)
        return result

    outcomes = Counter()
    with ThreadPoolExecutor(max_workers=workers) as executor:
        end = None if limit is None else start_at+limit
        cases = (retry_case,) if retry_case else tuple(allowed)[start_at:end]
        if existing_failures_only:
            cases = tuple(case for case in cases if (destination/(case+'.json')).exists()
                          and read(destination/(case+'.json'))['status']=='transfer_unresolved')
        for future in as_completed(executor.submit(transfer, case) for case in cases):
            outcomes[future.result()['status']] += 1
            if sum(outcomes.values()) % 5 == 0:
                print(json.dumps({'completed_transports':sum(outcomes.values()),'outcomes':dict(outcomes)}),flush=True)
    return outcomes


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--workers',type=int,default=8)
    parser.add_argument('--retry-transient',action='store_true')
    parser.add_argument('--retry-case')
    parser.add_argument('--start-at',type=int,default=0)
    parser.add_argument('--limit',type=int)
    parser.add_argument('--readback-on-nebula',action='store_true')
    parser.add_argument('--range-workers',type=int,default=1)
    parser.add_argument('--existing-failures-only',action='store_true')
    args = parser.parse_args()
    source = SOURCE_RUN/'verified_metadata/id110_plan.private.json'
    expected = read(SOURCE_RUN/'verified_archive_member_sha256.json')['output/id110_plan.private.json']
    assert sha(source) == expected['sha256']
    if args.readback_on_nebula:
        from .common import OSS_PROBE
        proof = OSS_PROBE/'verified_metadata/oss_cli_probe.json'
        index = read(OSS_PROBE/'verified_archive_member_sha256.json')
        assert sha(proof) == index['output/oss_cli_probe.json']['sha256']
        assert read(proof)['oss_cli_full_readback_verified']
    print(dict(collect_transfers(read(source), WORK/'id110-image-receipts',args.workers,args.retry_transient,
                                 args.retry_case,args.start_at,args.limit,args.readback_on_nebula,args.range_workers,
                                 args.existing_failures_only)))
