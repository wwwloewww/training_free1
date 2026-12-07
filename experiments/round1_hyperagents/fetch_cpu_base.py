"""Fetch the official amd64 Python OCI image with digest checks, no daemon."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import requests


def main():
    root = Path('work/cpu_base')
    root.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    auth = session.get('https://auth.docker.io/token', params={
        'service':'registry.docker.io', 'scope':'repository:library/python:pull'}, timeout=30)
    auth.raise_for_status()
    headers = {'Authorization': 'Bearer ' + auth.json()['token'],
               'Accept': ', '.join(('application/vnd.oci.image.index.v1+json',
                   'application/vnd.oci.image.manifest.v1+json',
                   'application/vnd.docker.distribution.manifest.list.v2+json',
                   'application/vnd.docker.distribution.manifest.v2+json'))}
    endpoint = 'https://registry-1.docker.io/v2/library/python/'
    blobs = {}
    def get(path, digest=None):
        response = session.get(endpoint + path, headers=headers, timeout=60)
        response.raise_for_status()
        data = response.content
        actual = 'sha256:' + hashlib.sha256(data).hexdigest()
        expected = digest or response.headers.get('Docker-Content-Digest')
        if expected and actual != expected:
            raise ValueError('OCI digest mismatch')
        blobs[actual] = data
        return actual, data
    index_digest, raw = get('manifests/3.12-slim')
    index = json.loads(raw)
    if 'manifests' in index:
        selected = next(m for m in index['manifests'] if m.get('platform',{}).get('architecture') == 'amd64'
                        and m.get('platform',{}).get('os') == 'linux')
        manifest_digest, raw = get('manifests/' + selected['digest'], selected['digest'])
    else:
        manifest_digest = index_digest
    manifest = json.loads(raw)
    descriptors = [manifest['config']] + manifest['layers']
    for item in descriptors:
        digest = item['digest']
        cached = root / digest.split(':')[1]
        if cached.exists():
            data = cached.read_bytes()
            assert hashlib.sha256(data).hexdigest() == digest.split(':')[1]
            blobs[digest] = data
        else:
            _, data = get('blobs/' + digest, digest)
            cached.write_bytes(data)
        assert len(data) == item['size']
    selected_index = {'schemaVersion':2, 'manifests':[{
        'mediaType':manifest['mediaType'], 'digest':manifest_digest,
        'size':len(blobs[manifest_digest]), 'platform':{'architecture':'amd64','os':'linux'},
        'annotations':{'org.opencontainers.image.ref.name':'docker.io/library/python:3.12-slim'}}]}
    output = root / 'python312-amd64.oci.tar'
    with tarfile.open(output, 'w') as tar:
        def add(name, data):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mtime = len(data), 0
            tar.addfile(entry, io.BytesIO(data))
        add('oci-layout', b'{"imageLayoutVersion":"1.0.0"}')
        add('index.json', json.dumps(selected_index).encode())
        for digest, data in blobs.items():
            add('blobs/sha256/' + digest.split(':')[1], data)
    record = {'registry':'docker.io/library/python', 'tag':'3.12-slim', 'platform':'linux/amd64',
              'index_digest':index_digest, 'manifest_digest':manifest_digest,
              'config_digest':manifest['config']['digest'],
              'archive_sha256':hashlib.sha256(output.read_bytes()).hexdigest(), 'archive_bytes':output.stat().st_size}
    (root / 'identity.json').write_text(json.dumps(record, indent=2))
    print(json.dumps(record))


if __name__ == '__main__':
    main()
