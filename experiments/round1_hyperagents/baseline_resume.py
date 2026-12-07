"""Verified baseline recovery: retain every completed answer, including wrong ones."""
import hashlib
import json
from pathlib import Path
import tarfile
import urllib.request


def merge_completed(previous, recovered):
    kept = {r['id']:r for r in previous if r['status']=='completed'}
    for row in recovered:
        if row['status']=='completed' and row['id'] not in kept:
            kept[row['id']] = row
    return kept


def load_reference(root, config):
    reference = config['baseline_reference']
    with urllib.request.urlopen(reference['get'],timeout=180) as response:
        data = response.read()
    assert hashlib.sha256(data).hexdigest()==reference['sha256']
    package=root/'verified-previous.tar.gz';package.write_bytes(data)
    destination=root/'verified_previous';destination.mkdir()
    with tarfile.open(package) as archive:
        members=archive.getmembers()
        assert sum(m.size for m in members)<=512*1024**2
        for member in members:
            path=Path(member.name)
            if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                raise ValueError('Unsafe baseline recovery archive')
        archive.extractall(destination)
    out=destination/'output'
    raw=json.loads((out/'headroom.json').read_text())
    for name,expected in raw['setup']['source_manifest']['files'].items():
        if name.startswith(('s0/','data/','evaluator/')):
            assert hashlib.sha256((root/name).read_bytes()).hexdigest()==expected,name
    cache=json.loads((root/'recovered_rpc_predictions.json').read_text())
    assert cache['source_archive_sha256']==reference['sha256']
    return {'output':out,'cases':raw['cases'],'cache':cache['cases']}


def retained_predictions(reference,alias,domain):
    if reference is None:
        return {}
    case=next(r for r in reference['cases'] if r['alias']==alias and r['domain']==domain)
    path=reference['output']/case['artifact_subdir']/'solver/predictions.json'
    old=json.loads(path.read_text()) if path.exists() else []
    recovered=next((r['predictions'] for r in reference['cache']
                    if r['alias']==alias and r['domain']==domain),[])
    return merge_completed(old,recovered)
