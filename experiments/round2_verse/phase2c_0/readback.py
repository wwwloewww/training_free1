"""Read whole privately signed OSS objects with the pinned Linux OSS CLI."""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
from urllib.parse import urlsplit
import zipfile

from worker import get, write

ZIP_SHA256 = 'dcc512e4a893e16bbee63bc769339d8e56b21744fd83c8212a9d8baf28767343'
BLOB = re.compile(r'blobs/sha256/([0-9a-f]{64})')


def install(root, spec):
    assert spec['sha256'] == ZIP_SHA256
    data = get(spec)
    binary = root/'offline-ossutil'
    assert not binary.exists()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        candidates = [entry for entry in archive.infolist() if Path(entry.filename).name == 'ossutil']
        assert len(candidates) == 1 and 0 < candidates[0].file_size < 64*1024**2
        blob = archive.read(candidates[0])
    assert blob[:4] == b'\x7fELF'
    binary.write_bytes(blob)
    binary.chmod(0o700)
    return binary


def fetch(binary, url, temporary):
    address = urlsplit(url)
    assert address.scheme == 'https' and address.hostname and address.query
    assert address.username is None and address.password is None
    target = temporary/'object'
    env = {key:value for key,value in os.environ.items() if not key.lower().endswith('_proxy')}
    # The private URL is scoped to one object. Keep CLI output and its
    # diagnostic log out of worker output and delete the scratch directory.
    run = subprocess.run([str(binary),'probe','--download','--url',url,
                          '--addr',address.hostname,str(target)],
                         cwd=temporary,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=1500)
    if run.returncode or not target.is_file():
        raise RuntimeError('OSS CLI readback failed')
    return target


def whole_sha(path, spec):
    assert path.stat().st_size == spec['bytes']
    with path.open('rb') as payload:
        whole = hashlib.sha256()
        while chunk := payload.read(1024**2):
            whole.update(chunk)
    assert whole.hexdigest() == spec['sha256']


def verify_oci(path, spec):
    whole_sha(path,spec)
    blobs, json_members = {}, {}
    with tarfile.open(path,mode='r|') as archive:
        for member in archive:
            assert member.isfile()
            handle = archive.extractfile(member)
            if member.name in ('oci-layout','index.json'):
                assert member.size <= 2_000_000 and member.name not in json_members
                json_members[member.name] = json.load(handle)
                continue
            match = BLOB.fullmatch(member.name)
            assert match
            digest = 'sha256:'+match.group(1)
            assert digest not in blobs
            h = hashlib.sha256()
            manifested = digest == spec['manifest_digest']
            if manifested:
                assert member.size <= 2_000_000
                raw = handle.read()
                h.update(raw)
                json_members['manifest'] = json.loads(raw)
            else:
                while chunk := handle.read(1024**2):
                    h.update(chunk)
            assert 'sha256:'+h.hexdigest() == digest
            blobs[digest] = member.size
    assert json_members['oci-layout']['imageLayoutVersion'] == '1.0.0'
    index = json_members['index.json']
    assert index['schemaVersion'] == 2 and len(index['manifests']) == 1
    entry = index['manifests'][0]
    assert entry['digest'] == spec['manifest_digest'] and blobs[entry['digest']] == entry['size']
    manifest = json_members['manifest']
    assert manifest['config']['digest'] == spec['image_id']
    descriptors = {descriptor['digest']:descriptor['size'] for descriptor in (manifest['config'],*manifest['layers'])}
    assert blobs == {**descriptors,entry['digest']:entry['size']}
    return {'outer_sha256':spec['sha256'],'bytes':spec['bytes'],'manifest_digest':entry['digest'],
            'image_id':manifest['config']['digest'],'all_oci_blob_sha256_verified':True,
            'oss_cli_full_readback_verified':True,'readback_location':'trusted_nebula_linux'}


def probe(root, output, cfg):
    binary = install(root,cfg['oss_tool'])
    try:
        with tempfile.TemporaryDirectory(prefix='readback-',dir=root) as path:
            fixture = cfg['fixture']
            target = fetch(binary,fixture['get'],Path(path))
            whole_sha(target,fixture)
        write(output/'oss_cli_probe.json', {'status':'passed','whole_sha256':fixture['sha256'],
              'bytes':fixture['bytes'],'oss_cli_full_readback_verified':True,'utility_zip_sha256':ZIP_SHA256,
              'api_tokens':0,'model_api_calls':0})
    finally:
        binary.unlink(missing_ok=True)
