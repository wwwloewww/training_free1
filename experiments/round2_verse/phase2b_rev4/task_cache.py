"""Nebula trusted host: exact cached OSS objects, selected records, no prefetch."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import urllib.request
from .restore_imo_inputs import DigestStream


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as handle:
        while chunk:=handle.read(1024**2):h.update(chunk)
    return h.hexdigest()


def restore_members(capability,expected,wanted):
    if sys.platform!='linux':raise RuntimeError('Raw data recovery is Nebula Linux only')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));selected={}
    with opener.open(capability,timeout=180) as response:
        reader=DigestStream(response,expected['bytes'])
        with tarfile.open(fileobj=reader,mode='r|gz') as archive:
            for member in archive:
                if member.name not in wanted:continue
                if not member.isfile() or member.name in selected:raise ValueError('Ambiguous selected record')
                raw=archive.extractfile(member).read()
                spec=wanted[member.name]
                if spec.get('sha256') and hashlib.sha256(raw).hexdigest()!=spec['sha256']:raise ValueError('Selected member SHA mismatch')
                if spec.get('bytes') is not None and len(raw)!=spec['bytes']:raise ValueError('Selected member size mismatch')
                selected[member.name]=raw
        while reader.read(1024**2):pass
        if reader.count!=expected['bytes'] or reader.sha.hexdigest()!=expected['sha256']:raise ValueError('Whole archived source SHA mismatch')
    if set(selected)!=set(wanted):raise ValueError('Frozen selected member missing')
    return selected


def restore_records(private,source_plan,case_ids,destination):
    root=Path(destination);root.mkdir(parents=True,exist_ok=True);grouped={};rows={}
    for case_id in case_ids:
        row=source_plan['cases'][case_id];ref=row['record_archive'];assert row['role'] in ('train','val')
        path=root/(case_id+'.json')
        if path.exists():
            value=json.loads(path.read_text());assert hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()==row['source_record_canonical_sha256'];rows[case_id]=value;continue
        grouped.setdefault(ref['object_key'],[]).append((case_id,row))
    for key,items in grouped.items():
        reference=items[0][1]['record_archive'];wanted={r['record_archive']['member']:{} for _,r in items}
        recovered=restore_members(private['record_archives_get'][key],reference,wanted)
        for case_id,row in items:
            raw=recovered[row['record_archive']['member']];value=json.loads(raw)
            if hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()!=row['source_record_canonical_sha256']:
                raise ValueError('Original official task record changed')
            (root/(case_id+'.json')).write_bytes(raw);(root/(case_id+'.json')).chmod(0o600);rows[case_id]=value
    return rows


class ImageCache:
    def __init__(self,root,private,source_plan):
        self.root=Path(root);self.private=private;self.source_plan=source_plan
        self.engine=json.loads((self.root/'engine-config.json').read_text());self.active=None;self.receipts=[]
    def command(self,args,timeout=900):
        cp=subprocess.run(self.engine['engine_prefix']+args,env={**os.environ,**self.engine['engine_env']},capture_output=True,text=True,timeout=timeout)
        if cp.returncode:raise RuntimeError('Exact cached task image operation failed: '+args[0])
        return cp
    def load(self,case_id):
        if self.active is not None:raise RuntimeError('Task image from previous case not released')
        row=self.source_plan['cases'][case_id]['image_cache'];target=self.root/('transient-image-'+case_id+'.tar')
        assert not target.exists();opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(self.private['image_get'][case_id],timeout=180) as response,target.open('wb') as handle:
            while chunk:=response.read(1024**2):handle.write(chunk)
        if target.stat().st_size!=row['bytes'] or digest(target)!=row['sha256']:raise ValueError('Cached image source bytes changed')
        self.command(['load','-i',str(target)],900);target.unlink()
        info=json.loads(self.command(['image','inspect',row['image_id']],120).stdout)[0]
        observed='sha256:'+info['Id'].removeprefix('sha256:')
        if observed!=row['image_id']:raise ValueError('Imported configuration identity changed')
        self.active=row['image_id'];self.receipts.append({'case_id':case_id,'source_sha256':row['sha256'],'bytes':row['bytes'],'image_id':observed,
             'whole_source_SHA_verified':True,'original_prior_CLI_verified_object_reused':True,'archive_deleted_after_load':True,'registry_contacted':False})
        return self.active
    def release(self):
        if self.active is None:return
        self.command(['rmi','-f',self.active],300);self.command(['image','prune','-f'],300);self.active=None
