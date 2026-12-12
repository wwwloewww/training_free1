"""Read-only tree -> in-memory scientific archive, independent of scratch quota.

Preserve regular files and symlink targets. Ephemeral IPC nodes carry no portable
file bytes: record their type explicitly. Never follow a link or archive .git.
"""
from pathlib import Path
import hashlib
import io
import json
import os
import stat
import tarfile


def pack(root,prefix='output',overrides=None):
    root=Path(root);buffer=io.BytesIO();members={};omissions=[]
    overrides=overrides or {}
    with tarfile.open(fileobj=buffer,mode='w:gz') as archive:
        for path in sorted(root.rglob('*')):
            rel=path.relative_to(root)
            if '.git' in rel.parts:continue
            if str(rel) in overrides:continue
            mode=path.lstat().st_mode
            if stat.S_ISDIR(mode):continue
            if not stat.S_ISREG(mode) and not stat.S_ISLNK(mode):
                kind='ephemeral_unix_socket' if stat.S_ISSOCK(mode) else 'ephemeral_fifo' if stat.S_ISFIFO(mode) else 'nonportable_special_node'
                omissions.append({'path':str(rel),'type':kind,'reason':'No portable regular-file data; outcome and request logs are archived separately.'});continue
            name=prefix+'/'+str(rel)
            if stat.S_ISLNK(mode):
                data=os.readlink(path).encode();members[name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'symlink','target':os.readlink(path)}
            else:
                h=hashlib.sha256()
                with path.open('rb') as source:
                    while chunk:=source.read(1024**2):h.update(chunk)
                members[name]={'sha256':h.hexdigest(),'bytes':path.stat().st_size,'type':'file'}
            archive.add(path,arcname=name,recursive=False)
        def add(name,value):
            data=json.dumps(value,sort_keys=True,indent=2).encode();entry=tarfile.TarInfo(name);entry.size=len(data);archive.addfile(entry,io.BytesIO(data));return data
        for rel,data in sorted(overrides.items()):
            assert isinstance(data,bytes) and not Path(rel).is_absolute() and '..' not in Path(rel).parts
            name=prefix+'/'+rel;entry=tarfile.TarInfo(name);entry.size=len(data);archive.addfile(entry,io.BytesIO(data));members[name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'file'}
        data=add(prefix+'/EPHEMERAL_OMISSIONS.json',omissions)
        members[prefix+'/EPHEMERAL_OMISSIONS.json']={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'file'}
        add(prefix+'/ARCHIVE_SHA256.json',members)
    data=buffer.getvalue()
    return data,{'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'members':len(members),'archive_generated_in_memory':True,'scratch_archive_bytes_written':0}
