"""Nebula trusted host: exact cached OSS objects, selected records, no prefetch."""
from pathlib import Path
import hashlib
import json
import os
import re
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
    """Trusted UID20001 image lifecycle with isolated scratch and diagnostics."""
    def __init__(self,root,private,source_plan):
        self.root=Path(root);self.private=private;self.source_plan=source_plan
        self.engine=json.loads((self.root/'engine-config.json').read_text());self.active=None;self.receipts=[]
        self.engine_uid=self.engine['engine_uid'];assert self.engine_uid==20001
        self.tmp=Path(self.engine['engine_env']['XDG_RUNTIME_DIR'])/'podman-tmp'
        self.tmp.mkdir(exist_ok=True);os.chown(self.tmp,self.engine_uid,self.engine_uid);self.tmp.chmod(0o700)
        self.tar_root=self.tmp/'image-inputs';self.tar_root.mkdir(exist_ok=True);os.chown(self.tar_root,self.engine_uid,self.engine_uid);self.tar_root.chmod(0o700)
        self.diagnostics=self.root/'output/task-image-diagnostics';self.diagnostics.mkdir(parents=True,exist_ok=True)
        self.command_records=[];self.current_tar=None
    @staticmethod
    def _stat(path):
        path=Path(path)
        try:
            s=path.stat();v=os.statvfs(path)
            return {'path':str(path),'exists':True,'uid':s.st_uid,'gid':s.st_gid,'mode':oct(s.st_mode&0o777),'bytes':s.st_size,'available_bytes':v.f_bavail*v.f_frsize,'free_inodes':v.f_favail}
        except OSError as e:return {'path':str(path),'exists':False,'error_type':type(e).__name__}
    @staticmethod
    def _sanitize(value):
        text=value.decode(errors='replace') if isinstance(value,bytes) else str(value or '')
        text=re.sub(r'https?://\S+','[redacted URL]',text)
        text=re.sub(r'(?:sk-[A-Za-z0-9_-]{16,}|LTAI[A-Za-z0-9]{16,})','[redacted credential]',text)
        text=re.sub(r'(?i)((?:Authorization|SecurityToken|AccessKeySecret|Signature)\s*[:=]\s*)\S+',r'\1[redacted]',text)
        return text[-4096:]
    def command(self,args,timeout=900):
        if args[0] not in ('load','image','rmi'):raise PermissionError('Unregistered image operation')
        env={**os.environ,**self.engine['engine_env'],'TMPDIR':str(self.tmp)}
        record={'operation':args[0],'subcommand':args[1] if args[0]=='image' else None,'TMPDIR':self._stat(self.tmp),'engine_home':self._stat(self.engine['engine_env']['HOME']),
                'tar':self._stat(self.current_tar) if self.current_tar else None,'engine_uid':self.engine_uid,'untrusted_role_UID_or_mounts_changed':False,'automatic_retries':0}
        try:
            cp=subprocess.run(self.engine['engine_prefix']+args,env=env,capture_output=True,text=True,timeout=timeout)
            record.update(returncode=cp.returncode,timed_out=False,stdout_tail=self._sanitize(cp.stdout),stderr_tail=self._sanitize(cp.stderr))
            if args[:2]==['image','inspect'] and cp.returncode==0:
                record['stdout_tail']='[successful image specification omitted; exact image identity is recorded separately]'
            if cp.returncode:raise RuntimeError('Exact cached task image operation failed: '+args[0])
            return cp
        except subprocess.TimeoutExpired as e:
            record.update(returncode=None,timed_out=True,stdout_tail=self._sanitize(e.stdout),stderr_tail=self._sanitize(e.stderr));raise
        except BaseException as e:
            record.setdefault('error_type',type(e).__name__);raise
        finally:
            self.command_records.append(record)
            (self.diagnostics/('command-%03d.json'%len(self.command_records))).write_text(json.dumps(record,indent=2)+'\n')
    def load(self,case_id):
        if self.active is not None:raise RuntimeError('Task image from previous case not released')
        row=self.source_plan['cases'][case_id]['image_cache'];target=self.tar_root/('transient-image-'+case_id+'.tar')
        assert not target.exists();self.current_tar=target;loaded=False;receipt={'case_id':case_id,'source_sha256':row['sha256'],'bytes':row['bytes'],'registry_contacted':False,'automatic_retries':0}
        try:
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(self.private['image_get'][case_id],timeout=180) as response,target.open('wb') as handle:
                while chunk:=response.read(1024**2):handle.write(chunk)
            if target.stat().st_size!=row['bytes'] or digest(target)!=row['sha256']:raise ValueError('Cached image source bytes changed')
            os.chown(target,self.engine_uid,self.engine_uid);target.chmod(0o600)
            receipt.update(whole_source_SHA_verified=True,tar_stat_before_load=self._stat(target),TMPDIR=self._stat(self.tmp))
            self.command(['load','-i',str(target)],900);loaded=True
            info=json.loads(self.command(['image','inspect',row['image_id']],120).stdout)[0]
            observed='sha256:'+info['Id'].removeprefix('sha256:')
            if observed!=row['image_id']:raise ValueError('Imported configuration identity changed')
            self.active=row['image_id'];receipt.update(image_id=observed,original_prior_CLI_verified_object_reused=True,load_and_inspect_passed=True)
            return self.active
        except BaseException as error:
            receipt.update(error_type=type(error).__name__,load_command_completed=loaded)
            # Preserve diagnostics even if downloading or hashing failed before
            # any subprocess. Never retry load or contact a registry.
            (self.diagnostics/('load-'+case_id+'.json')).write_text(json.dumps({**receipt,'tar':self._stat(target),'TMPDIR':self._stat(self.tmp),'engine_home':self._stat(self.engine['engine_env']['HOME'])},indent=2)+'\n')
            raise
        finally:
            target.unlink(missing_ok=True);receipt.update(archive_deleted_after_load=True,tar_exists_after_cleanup=target.exists());self.current_tar=None;self.receipts.append(receipt)
            (self.diagnostics/('lifecycle-'+case_id+'.json')).write_text(json.dumps(receipt,indent=2)+'\n')
    def release(self):
        if self.active is None:return
        self.command(['rmi','-f',self.active],300);self.command(['image','prune','-f'],300);self.active=None
