"""Remote-only fixed-pool task and offline-image preparation census; no model calls."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import urllib.parse
import urllib.request

ROOT=Path.cwd();OUT=ROOT/'output';EVENTS=[]


def progress(phase,**fields):
    (OUT/'asset_progress.json').write_text(json.dumps({'phase':phase,**fields})+'\n')


def public_get(url,label):
    host=urllib.parse.urlsplit(url).hostname
    assert host in {'huggingface.co','hf-mirror.com','datasets-server.huggingface.co'}
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    dst=OUT/(label+'.json')
    cp=subprocess.run(['curl','-4','--fail','--location','--max-redirs','3','--connect-timeout','15','--max-time','60','--retry','0','--silent','--show-error',url,'-o',str(dst)],env=env,capture_output=True,text=True,timeout=75)
    event={'label':label,'host':host,'curl_exit_code':cp.returncode}
    if cp.returncode:
        event['error_tail']=cp.stderr[-300:];EVENTS.append(event);return None
    data=dst.read_bytes();event.update(bytes=len(data),sha256=hashlib.sha256(data).hexdigest());EVENTS.append(event)
    return json.loads(data)


def restore_census(config):
    archive=OUT/'input-census.tar.gz'
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(config['census_input_get'],timeout=180) as response,archive.open('wb') as f:
        while chunk:=response.read(1024**2):f.write(chunk)
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==config['census_input_sha256']
    seen={};declared=None;links=[]
    with tarfile.open(archive,'r|gz') as tar:
        for member in tar:
            parts=Path(member.name).parts;assert parts[0]=='output' and '..' not in parts
            if member.name=='output/ARCHIVE_SHA256.json':declared=json.load(tar.extractfile(member));continue
            assert member.name not in seen
            rel=Path(member.name).relative_to('output');dst=OUT/'census'/rel;dst.parent.mkdir(parents=True,exist_ok=True)
            if member.issym():
                data=member.linkname.encode();seen[member.name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'symlink','target':member.linkname};links.append((dst,member.linkname))
            else:
                assert member.isfile();data=tar.extractfile(member).read();seen[member.name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'file'};dst.write_bytes(data);dst.chmod(member.mode & 0o777)
    assert declared==seen
    for dst,target in links:
        assert not Path(target).is_absolute() and (dst.parent/target).resolve().is_relative_to((OUT/'census').resolve())
        dst.symlink_to(target)
    archive.unlink()


def tb_blueprint(task):
    import yaml
    reasons=[];compose=next((p for p in [task/'docker-compose.yaml',task/'docker-compose.yml',task/'environment/docker-compose.yaml'] if p.exists()),None)
    ctx=task if (task/'Dockerfile').exists() else task/'environment'
    result={'single_container':True,'environment':{},'working_dir':None,'log_mounts':[]}
    if compose:
        data=yaml.safe_load(compose.read_text()) or {};services=data.get('services') or {}
        if len(services)!=1:reasons.append('docker_compose_sidecars_required')
        else:
            name,svc=next(iter(services.items()));result['original_compose_service']=name
            allowed={'build','image','container_name','command','entrypoint','environment','volumes','working_dir','stdin_open','tty','init','restart'}
            if set(svc)-allowed:reasons.append('unsupported_or_privileged_compose_settings:'+','.join(sorted(set(svc)-allowed)))
            if svc.get('entrypoint'):reasons.append('custom_entrypoint_requires_review')
            command=svc.get('command')
            idle_commands=[None,['sh','-c','sleep infinity'],['bash','-c','sleep infinity'],['sleep','infinity'],['tail','-f','/dev/null'],'sleep infinity']
            if command not in idle_commands:reasons.append('custom_compose_command_requires_review')
            result['compose_init']=bool(svc.get('init',False))
            build=svc.get('build','.')
            if isinstance(build,str):ctx=(compose.parent/build).resolve();dockerfile='Dockerfile'
            elif isinstance(build,dict):
                if set(build)-{'context','dockerfile','args'}:reasons.append('unsupported_compose_build')
                if build.get('args'):reasons.append('compose_build_args_require_review')
                ctx=(compose.parent/build.get('context','.')).resolve();dockerfile=build.get('dockerfile','Dockerfile')
            else:ctx=compose.parent;dockerfile='Dockerfile';reasons.append('invalid_build_context')
            if not ctx.is_relative_to(task.resolve()) or not (ctx/dockerfile).exists():reasons.append('build_context_not_self_contained')
            result['dockerfile']=dockerfile
            env=svc.get('environment') or {}
            if isinstance(env,list):env=dict(x.split('=',1) if '=' in x else (x,'') for x in env)
            substitutions={'T_BENCH_TEST_DIR':'/tests','T_BENCH_CONTAINER_LOGS_PATH':'/logs','T_BENCH_CONTAINER_AGENT_LOGS_PATH':'/logs/agent','T_BENCH_TASK_LOGS_PATH':'LOGS','T_BENCH_TASK_AGENT_LOGS_PATH':'AGENT_LOGS'}
            def subst(value):
                text=str(value)
                for key,val in substitutions.items():text=text.replace('${'+key+'}',val)
                if '${' in text:raise ValueError('unknown compose substitution')
                return text
            try:
                result['environment']={str(k):subst(v) for k,v in env.items()}
                for vol in svc.get('volumes') or []:
                    value=subst(vol)
                    if value not in ('LOGS:/logs','AGENT_LOGS:/logs/agent','LOGS:/logs:rw','AGENT_LOGS:/logs/agent:rw'):reasons.append('non_log_compose_volume_requires_review')
                    else:result['log_mounts'].append(value)
                result['working_dir']=subst(svc['working_dir']) if svc.get('working_dir') else None
            except ValueError:reasons.append('unbound_compose_environment')
    else:result['dockerfile']='Dockerfile'
    if not ctx.is_dir() or not (ctx/result.get('dockerfile','Dockerfile')).is_file():reasons.append('missing_dockerfile')
    result['build_context']=str(ctx.relative_to(task.resolve())) if ctx.is_relative_to(task.resolve()) else None
    if not any((task/x).exists() for x in ['run-tests.sh','tests/test.sh']):reasons.append('missing_official_test_runner')
    if (task/'tests/Dockerfile').exists():reasons.append('separate_verifier_container_required')
    if not reasons:
        docker=(ctx/result['dockerfile']).read_text()
        if re.search(r'(?im)^\s*FROM\s+.*(?:nvidia|cuda|rocm)',docker):reasons.append('gpu_specific_image')
        if re.search(r'(?im)^\s*(?:ADD|COPY)\s+.*(?:solution\.(?:sh|py)|tests/|run-tests\.sh)',docker):reasons.append('official_image_copies_private_tests_or_reference')
    result['exclusion_reasons']=sorted(set(reasons));return result


def main():
    assert sys.platform=='linux';OUT.mkdir(exist_ok=True)
    config=json.loads((ROOT/'private-offline.json').read_text());restore_census(config);progress('sources_restored')
    blueprints=[]
    for role,filename in [('train','tb_train_v3.json'),('val','tb_val_v4.json')]:
        manifest=json.loads((ROOT/'upstream/data/splits'/filename).read_text());want=manifest['instance_ids']
        for iid in want:
            candidates=[(label,path/iid) for label,path in [('tb1',OUT/'census/tb1/original-tasks'),('tblite',OUT/'census/tblite')] if (path/iid).is_dir()]
            if role=='train':candidates=[x for x in candidates if x[0]=='tb1']
            if len(candidates)!=1:
                blueprints.append({'instance_id':iid,'role':role,'status':'excluded_before_model_scoring','exclusion_reasons':['ambiguous_or_missing_upstream_task_source'],'sources_found':[x[0] for x in candidates]});continue
            label,task=candidates[0]
            blueprint=tb_blueprint(task.resolve());blueprints.append({'instance_id':iid,'role':role,'source':label,'relative_task':str(task.relative_to(OUT)),**blueprint})
    (OUT/'tb_blueprints.json').write_text(json.dumps(blueprints,indent=2)+'\n');progress('tb_blueprints_complete',tasks=len(blueprints))
    meta=None;host=None
    for base in ['https://hf-mirror.com','https://huggingface.co']:
        candidate=public_get(base+'/api/datasets/nebius/SWE-rebench-leaderboard/revision/34d5a58864acf91613740a09ec5d205228dcfa39','swe_api_'+('primary' if 'huggingface' in base else 'mirror'))
        if candidate is not None and candidate.get('sha')=='34d5a58864acf91613740a09ec5d205228dcfa39':meta=candidate;host=base;break
    splits=public_get('https://datasets-server.huggingface.co/splits?dataset=nebius%2FSWE-rebench-leaderboard','swe_splits_ipv4')
    required=set()
    for name in ['swe_train_v6.json','swe_val_v6.json']:required.update(json.loads((ROOT/'upstream/data/splits'/name).read_text())['instance_ids'])
    records={};metadata={'repository':'nebius/SWE-rebench-leaderboard','revision':meta.get('sha') if meta else None,'required_ids':len(required),'retrieval':'IPv4 GET; no model inference endpoint','response_revisions':[]}
    if splits:
        pairs=sorted({(x['config'],x['split']) for x in splits.get('splits',[]) if not x['split'].startswith(('2026_03','2026_07'))},key=lambda pair:(pair[1]!='test',pair))
        # The combined test split is only filtered to preregistered train/val IDs; no held-out row is requested.
        for config_name,split in pairs:
            for start in range(0,len(required),80):
                ids=sorted(required)[start:start+80];where=' OR '.join('"instance_id"=\''+x.replace("'","''")+'\'' for x in ids)
                url='https://datasets-server.huggingface.co/filter?'+urllib.parse.urlencode({'dataset':metadata['repository'],'config':config_name,'split':split,'where':where,'length':100})
                value=public_get(url,'swe_filter_'+re.sub('[^a-zA-Z0-9]','_',config_name+'_'+split)+'_'+str(start))
                if not value:continue
                metadata['response_revisions'].append(value.get('dataset_git_revision'))
                for item in value.get('rows',[]):
                    assert not item.get('truncated_cells'),'Truncated task field is not accepted'
                    row=item['row'];iid=row.get('instance_id');assert iid in required
                    if iid in records:assert records[iid]==row,'Conflicting public task records'
                    records[iid]=row
                progress('swe_records',found=len(records),required=len(required))
                if len(records)==len(required):break
            if len(records)==len(required):break
    if len(records)!=len(required) and meta and meta.get('sha'):
        from fetch_parquet import run as from_parquet
        records,parquet_metadata=from_parquet(required,meta['sha'])
        metadata.update(parquet_metadata)
    (OUT/'swe_records.json').write_text(json.dumps(records,ensure_ascii=False)+'\n')
    metadata.update(found_ids=len(records),missing_ids=sorted(required-set(records)),all_required_ids_found=len(records)==len(required))
    (OUT/'swe_records_index.json').write_text(json.dumps(metadata,indent=2)+'\n')
    (OUT/'network_probes.json').write_text(json.dumps(EVENTS,indent=2)+'\n');progress('artifact_discovery_finished',swe_found=len(records),swe_required=len(required),tb_blueprints=len(blueprints))
    print(json.dumps({'tb_blueprints':len(blueprints),'swe_found':len(records),'swe_required':len(required),'tokens':0,'api_calls':0}))

if __name__=='__main__':main()
