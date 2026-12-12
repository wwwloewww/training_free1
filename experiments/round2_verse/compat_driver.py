"""Nebula-only official task qualification. No optimizer or model is invoked.

Every fixed source train/validation ID receives an evidence-backed status. Image
bytes use exact per-case OSS capabilities; the worker waits for an independent
whole-OCI CLI receipt before removing, importing and later deleting local bytes.
"""
from pathlib import Path
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import urllib.request

ROOT=Path.cwd();OUT=ROOT/'output';CONFIG=None


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as handle:
        while chunk:=handle.read(4*1024**2):h.update(chunk)
    return h.hexdigest()


def progress(**values):
    (OUT/'compat_progress.json').write_text(json.dumps({'model_api_calls':0,'api_tokens':0,**values})+'\n')


def restore_assets(config):
    from asset_discovery import restore_census
    # Same strict member/path/hash restoration, under a distinct private root.
    restore_census({'census_input_get':config['assets_input_get'],'census_input_sha256':config['assets_input_sha256']})
    (OUT/'census').rename(OUT/'assets')


def engine(args,timeout=180):
    process=subprocess.Popen(CONFIG['engine_prefix']+args,env={**os.environ,**CONFIG['engine_env']},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,start_new_session=True)
    try:
        out,err=process.communicate(timeout=timeout)
        return subprocess.CompletedProcess(args,process.returncode,out,err)
    except subprocess.TimeoutExpired as error:
        os.killpg(process.pid,signal.SIGTERM)
        try:out,err=process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid,signal.SIGKILL);out,err=process.communicate(timeout=10)
        raise subprocess.TimeoutExpired(args,timeout,output=out,stderr=err) from error


def checked(label,args,folder,timeout=180):
    try:cp=engine(args,timeout)
    except subprocess.TimeoutExpired as error:
        (folder/(label+'.log')).write_text((error.output or '')+'\n'+(error.stderr or '')+'\nBOUNDED_PREPARATION_TIMEOUT\n')
        raise RuntimeError(label+'_timeout') from error
    (folder/(label+'.log')).write_text(cp.stdout+'\n'+cp.stderr)
    if cp.returncode:raise RuntimeError(label+'_failed')
    return cp


def upload_file(url,path):
    # Signed capability stays private, not in emitted logs or manifests.
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cp=subprocess.run(['curl','--fail','--silent','--show-error','--connect-timeout','20','--max-time','1800','--request','PUT','--header','Content-Type: application/octet-stream','--upload-file',str(path),url],env=env,capture_output=True,timeout=1810)
    if cp.returncode:raise RuntimeError('scoped_image_upload_failed')


def upload_bytes(url,data,content_type):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request=urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':content_type})
    with opener.open(request,timeout=1800) as response:assert response.status in (200,201)


def cache_and_import(row,image,folder,capabilities,preverified=None):
    image_info=json.loads(checked('image_inspect',['image','inspect',image],folder).stdout)[0]
    image_id=image_info['Id']
    image_id='sha256:'+image_id.removeprefix('sha256:')
    assert re.fullmatch('sha256:[0-9a-f]{64}',image_id)
    if preverified:
        assert preverified['cli_verified'] and preverified['image_id']==image_id,'Imported cached image configuration changed'
        # The exact source archive was already independently read in full by OSS
        # CLI before this job. This job GETs/SHA-checks/imports those exact bytes;
        # avoid an unnecessary Docker<->OCI conversion or a duplicate upload.
        request={k:preverified[k] for k in ['sha256','bytes','image_id','object_suffix','archive_format']}
        request.update(case_id=row['case_id'],reused_independently_cli_verified_source_archive=True,remote_whole_source_sha_checked_before_load=True,remote_imported_configuration_id_verified=True,no_format_conversion=True)
        (folder/'image_cache_request.json').write_text(json.dumps(request,indent=2)+'\n')
        return image_id,request

    cache=ROOT/'image-cache';cache.mkdir(exist_ok=True);cache.chmod(0o777)
    archive=cache/(row['case_id']+'.image.tar')
    archive_format='docker-archive' if image_info.get('ManifestType','').startswith('application/vnd.docker.') else 'oci-archive'
    checked('image_export',['save','--format',archive_format,'-o',str(archive),image_id],folder,600)
    sha=digest(archive);size=archive.stat().st_size
    upload_file(capabilities['image_put'],archive)
    request={'archive_format':archive_format,'case_id':row['case_id'],'sha256':sha,'bytes':size,'image_id':image_id,'object_suffix':capabilities['image_suffix']}
    (folder/'image_cache_request.json').write_text(json.dumps(request,indent=2)+'\n')
    progress(phase='awaiting_independent_oci_cli_readback',image_verify_request=request)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));deadline=time.monotonic()+1800
    while time.monotonic()<deadline:
        try:
            with opener.open(capabilities['receipt_get'],timeout=30) as response:receipt=json.load(response)
            if receipt.get('verification_failed'):raise RuntimeError('Independent image verification refused: '+receipt.get('reason','unknown'))
            assert receipt['outer_sha256']==sha and receipt['bytes']==size and receipt['oss_cli_full_readback_verified'] and (receipt.get('all_image_blob_sha256_verified') or receipt.get('all_oci_blob_sha256_verified')) and image_id in receipt['image_config_ids']
            break
        except urllib.error.HTTPError as error:
            if error.code!=404:raise
        time.sleep(5)
    else:raise TimeoutError('Independent CLI image receipt absent; local source retained')
    (folder/'image_cli_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    checked('remove_before_offline_import',['rmi','-f',image_id],folder,240)
    assert engine(['image','inspect',image_id],60).returncode!=0,'Original image still available; import proof would be ambiguous'
    checked('offline_oci_import',['load','-i',str(archive)],folder,600)
    imported=json.loads(checked('imported_image_inspect',['image','inspect',image_id],folder).stdout)[0]['Id']
    assert 'sha256:'+imported.removeprefix('sha256:')==image_id
    archive.unlink()
    return image_id,request


def main():
    global CONFIG
    assert sys.platform=='linux'
    private=json.loads((ROOT/'private-offline.json').read_text());assert private['model_calls_allowed'] is False and private['hard_token_budget']==0
    CONFIG=json.loads((ROOT/'engine-config.json').read_text());assert CONFIG['rootless_verified'] and CONFIG['engine_uid']==20001
    restore_assets(private)
    sys.path[:0]=[str(ROOT),str(ROOT/'patched')]
    if sys.version_info<(3,11):
        import tomli
        sys.modules['tomllib']=tomli
    from benchmark_runtime import full_task_manifest
    from asset_discovery import tb_blueprint
    from verse.runtime.swe_judge import _image_name,_as_instance
    assets=OUT/'assets';records_path=assets/'swe_records.json';records=json.loads(records_path.read_text()) if records_path.exists() else {}
    roots={'tb1':str(assets/'census/tb1/original-tasks'),'tblite':str(assets/'census/tblite')}
    old_blueprints=json.loads((assets/'tb_blueprints.json').read_text())
    all_rows=[];cases=[]
    for role,filename in [('train','swe_train_v6.json'),('val','swe_val_v6.json')]:
        for iid in json.loads((ROOT/'upstream/data/splits'/filename).read_text())['instance_ids']:
            row={'case_id':hashlib.sha256(('swe/'+role+'/'+iid).encode()).hexdigest()[:24],'domain':'swe','role':role,'instance_id':iid,'status':'unqualified','model_api_calls':0,'api_tokens':0};source=records.get(iid)
            if source is None:row.update(status='excluded_before_model_scoring',exclusion_reasons=['pinned_public_task_record_unavailable'])
            else:
                normalized=_as_instance(source)
                if normalized is None:row.update(status='excluded_before_model_scoring',exclusion_reasons=['official_required_fields_missing'])
                else:
                    row.update(source_sha256=hashlib.sha256(json.dumps(source,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest(),image_reference=_image_name(normalized));cases.append((row,source))
            all_rows.append(row)
    for original in old_blueprints:
        row={k:original.get(k) for k in ('role','instance_id','source')};row.update(case_id=hashlib.sha256(('tb/'+row['role']+'/'+row['instance_id']).encode()).hexdigest()[:24],domain='tb',model_api_calls=0,api_tokens=0,status='unqualified')
        if not original.get('source'):row.update(status='excluded_before_model_scoring',exclusion_reasons=original['exclusion_reasons'])
        else:
            task=Path(roots[row['source']])/row['instance_id'];blueprint=tb_blueprint(task.resolve());row['blueprint']=blueprint;row['source_sha256']=full_task_manifest(task)['sha256']
            if blueprint['exclusion_reasons']:row.update(status='excluded_before_model_scoring',exclusion_reasons=blueprint['exclusion_reasons'])
            elif not any((task/p).is_file() for p in ('solution.sh','solution/solve.sh')):row.update(status='excluded_before_model_scoring',exclusion_reasons=['official_reference_driver_requires_unimplemented_format'])
            else:cases.append((row,task))
        all_rows.append(row)
    # Pilot only establishes transport and real grader feasibility; never qualifies
    # the unexecuted remainder. Full coverage must be run before final freeze.
    scope=private.get('compat_scope','all')
    from qualification_selection import selected
    partition={'domain':private.get('compat_domain','both'),'shard':private.get('compat_shard',0),'shards':private.get('compat_shards',1)}
    cases=[x for x in cases if selected(x[0],**partition)]
    requested=private.get('compat_case_ids')
    if requested is not None:
        assert isinstance(requested,list) and requested and len(requested)==len(set(requested)) and scope=='all'
        assert set(requested)<={x[0]['case_id'] for x in cases},'Requested recovery IDs outside original eligible shard'
        cases=[x for x in cases if x[0]['case_id'] in set(requested)]
        assert len(cases)==len(requested)
    if scope in ('pilot','tb-pilot','swe-pilot'):
        chosen=[]
        for domain in (('tb',) if scope=='tb-pilot' else ('swe',) if scope=='swe-pilot' else ('swe','tb')):
            matching=[x for x in cases if x[0]['domain']==domain]
            matching.sort(key=lambda x:(x[0]['instance_id']!='hello-world',x[0]['role']!='train',x[0]['instance_id']))
            if matching:chosen.append(matching[0])
        cases=chosen
    case_artifacts=[]
    for number,(row,source) in enumerate(cases):
        folder=OUT/'cases'/row['case_id'];folder.mkdir(parents=True)
        row['qualification_started_unix']=time.time();image_id=None;image=None;tag=None;cache=None;preverified=None
        progress(phase='official_task_preparation',case_number=number+1,case_count=len(cases),case_id=row['case_id'],domain=row['domain'])
        try:
            if row['domain']=='swe':
                ref=row['image_reference']
                if '/' in ref and not any(x in ref.split('/')[0] for x in '.:') and ref.split('/')[0]!='localhost':ref='docker.io/'+ref
                assert not ref.startswith('-') and '\n' not in ref
                cached=private.get('public_task_image_cache',{}).get(ref)
                if not cached and row['case_id'] in private.get('public_input_capabilities',{}):
                    input_cap=private['public_input_capabilities'][row['case_id']]
                    progress(phase='awaiting_verified_public_source_image',source_image_acquire_request={'case_id':row['case_id'],'reference':ref,'source_sha256':row['source_sha256']})
                    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));deadline=time.monotonic()+7200
                    while time.monotonic()<deadline:
                        try:
                            with opener.open(input_cap['receipt_get'],timeout=30) as response:proof=json.load(response)
                            if proof.get('acquisition_failed'):raise RuntimeError('Public source unavailable: '+proof['reason'])
                            assert proof['reference']==ref and proof['object_suffix']==input_cap['image_suffix'] and proof['cli_verified'] and proof['image_config_identity_matches']
                            cached={**proof,'get':input_cap['image_get']};break
                        except urllib.error.HTTPError as error:
                            if error.code!=404:raise
                        time.sleep(5)
                    if not cached:raise TimeoutError('Verified public source image unavailable within preparation window')

                if cached:
                    assert cached['cli_verified']
                    path=ROOT/'preloaded-task.oci.tar';opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with opener.open(cached['get'],timeout=180) as response,path.open('wb') as handle:
                        while chunk:=response.read(1024**2):handle.write(chunk)
                    assert path.stat().st_size==cached['bytes'] and digest(path)==cached['sha256']
                    checked('public_oss_cached_task_image_import',['load','-i',str(path)],folder,900);path.unlink();image=cached['image_id'];preverified=cached
                    (folder/'public_image_cache_provenance.json').write_text(json.dumps({k:v for k,v in cached.items() if k!='get'},indent=2)+'\n')
                else:
                    checked('public_task_image_pull',['pull','--retry=0',ref],folder,300);image=ref
                record=folder/'record.json';record.write_text(json.dumps(source,ensure_ascii=False)+'\n')
            else:
                cached=private.get('trusted_task_environment_cache',{}).get(row['case_id'])
                if cached:
                    task=source;runner=next((task/p for p in ('run-tests.sh','tests/test.sh') if (task/p).exists()),None)
                    assert cached['cli_verified'] and cached['source_sha256']==row['source_sha256'] and runner and digest(runner)==cached['official_test_runner_sha256'],'Cached evaluator environment source mismatch'
                    path=ROOT/'preloaded-task.oci.tar';opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    with opener.open(cached['get'],timeout=180) as response,path.open('wb') as handle:
                        while chunk:=response.read(1024**2):handle.write(chunk)
                    assert path.stat().st_size==cached['bytes'] and digest(path)==cached['sha256']
                    checked('verified_evaluator_environment_import',['load','-i',str(path)],folder,600);path.unlink();image=cached['image_id'];preverified=cached
                    (folder/'reused_environment_cache.json').write_text(json.dumps({k:v for k,v in cached.items() if k!='get'},indent=2)+'\n')
                else:
                    task=source;blueprint=row['blueprint'];context=ROOT/'build-contexts'/row['case_id'];context.parent.mkdir(exist_ok=True)
                    shutil.copytree(task/blueprint['build_context'],context,ignore=shutil.ignore_patterns('.git','tests','solution','solution.sh','solution.yaml','run-tests.sh'))
                    context.chmod(0o755);tag='verse-phase2a-'+row['case_id']
                    empty=ROOT/'empty-builder-sys';empty.mkdir(exist_ok=True);empty.chmod(0o755)
                    checked('official_task_image_build',['build','--isolation=oci','--network=host','--runtime=crun','-v',str(empty)+':/sys:ro','-f',str(context/blueprint['dockerfile']),'-t',tag,str(context)],folder,900)
                    from grader_cache import prepare as prepare_grader_cache
                    image=prepare_grader_cache(task,tag,row,folder,checked,ROOT)
            image_id,cache=cache_and_import(row,image,folder,private['image_capabilities'][row['case_id']],preverified)
            case={**row,'image_id':image_id,'staging':str(folder/'grader'),'engine_config':str(ROOT/'engine-config.json'),'tb_roots':roots}
            if row['domain']=='swe':case['record_file']=str(record)
            else:case['task_directory']=str(source)
            specification=folder/'case.json';specification.write_text(json.dumps(case)+'\n')
            cp=subprocess.run([sys.executable,str(ROOT/'compat_case.py'),'--case',str(specification)],capture_output=True,text=True,timeout=5600)
            (folder/'driver.log').write_text(cp.stdout+'\n'+cp.stderr)
            result=json.loads((folder/'grader/case_result.json').read_text());row['official_grader_result']=result;row['image_cache']=cache
            row['status']='qualified_single_container_offline' if result['passed'] else 'excluded_before_model_scoring'
            if not result['passed']:row['exclusion_reasons']=[result['exclusion_reason']]
        except Exception as error:
            row.update(status='excluded_before_model_scoring',exclusion_reasons=[str(error)[:160]],error_type=type(error).__name__)
        finally:
            row['qualification_finished_unix']=time.time()
            (folder/'qualification.json').write_text(json.dumps(row,indent=2)+'\n')
            (OUT/'compatibility_matrix.json').write_text(json.dumps({'scope':scope,'partition':partition,'requested_case_ids':requested,'rows':all_rows,'model_api_calls':0,'api_tokens':0},indent=2)+'\n')
            # Preserve each completed control independently before another case
            # can consume scratch space. No image or credential enters this tar.
            from evidence import pack
            payload,artifact=pack(folder,prefix='case')
            cap=private['image_capabilities'][row['case_id']]
            upload_bytes(cap['case_put'],payload,'application/octet-stream');del payload
            case_artifacts.append({'case_id':row['case_id'],'object_suffix':cap['case_suffix'],'source_sha256':row.get('source_sha256'),**artifact})
            upload_bytes(private['case_index_put'],json.dumps({'artifacts':case_artifacts,'model_api_calls':0,'api_tokens':0}).encode(),'application/json')
            # The evaluator cache contains the original rootfs layers and has
            # already passed an independent whole-image CLI verification. Remove
            # both its derived tag and the original task tag, which can otherwise
            # retain VFS snapshots across cases. Failed build storage is retained.
            verified=cache and (cache.get('reused_independently_cli_verified_source_archive') or (folder/'image_cli_receipt.json').exists())
            if verified:
                for candidate in dict.fromkeys(x for x in (image_id,image,tag) if x):engine(['rmi','-f',candidate],240)
                engine(['image','prune','-f'],240)
            elif image_id:engine(['rmi','-f',image_id],240)
    result={'scope':scope,'partition':partition,'assigned_cases':len(cases),'assigned_cases_complete':all(x[0]['status']!='unqualified' for x in cases),'fixed_pool_count':len(all_rows),'qualified_count':sum(x['status']=='qualified_single_container_offline' for x in all_rows),'excluded_count':sum(x['status']=='excluded_before_model_scoring' for x in all_rows),'unexecuted_count':sum(x['status']=='unqualified' for x in all_rows),'model_api_calls':0,'api_tokens':0,'full_pool_qualification_complete':all(x['status']!='unqualified' for x in all_rows)}
    (OUT/'compatibility_summary.json').write_text(json.dumps(result,indent=2)+'\n');progress(phase='qualification_finished',**result)
    print(json.dumps(result),flush=True)

if __name__=='__main__':main()
