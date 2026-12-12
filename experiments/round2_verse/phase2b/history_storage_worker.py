"""Nebula delivery storage audit ONLY: opaque OSS CLI reads, no experiments.

Each short-lived GET is scoped to one immutable historical object. No provider,
grader, task loader, image import, container or benchmark execution exists here.
Temporary object copies are hashed and removed immediately; reports are packed
in memory. Raw CLI network diagnostics/capabilities never enter the evidence.
"""
from pathlib import Path
import concurrent.futures
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import urllib.request


def main():
    if sys.platform!='linux':raise RuntimeError('Storage CLI executes on Nebula Linux only')
    root=Path.cwd();out=root/'output';out.mkdir()
    config=json.loads((root/'private-storage.json').read_text());plan=json.loads((root/'history-read-plan.json').read_text())
    if config['mode']!='history_readonly_delivery' or config['hard_token_budget']!=0 or config['model_calls_allowed'] is not False:
        raise PermissionError('Storage-only delivery authority required')
    if any(k in os.environ for k in ('DASHSCOPE_API_KEY','OPENAI_API_KEY','ANTHROPIC_API_KEY','AWS_SECRET_ACCESS_KEY')):
        raise PermissionError('No model credentials may enter the storage worker')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def validate_url(url):
        parsed=urllib.parse.urlsplit(url)
        if parsed.scheme!='https' or not parsed.hostname.endswith('.aliyuncs.com'):raise PermissionError('Only exact scoped OSS capabilities')
    for url in [config['tool_get'],config['status_put'],config['results_put'],*config['object_get'].values()]:validate_url(url)
    def put(url,data,ctype):
        request=urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':ctype})
        with opener.open(request,timeout=180) as response:
            if response.status not in (200,201):raise RuntimeError('Scoped storage evidence upload failed')
    state={'mode':config['mode'],'model_api_calls':0,'api_tokens':0,'scientific_tests_run':0,'benchmarks_run':0,
           'read_only_historical_objects':True,'status':'initializing_storage_cli','objects_planned':len(plan['objects']),
           'objects_verified':0,'bytes_verified':0,'errors':0,'started_unix':time.time()}
    lock=threading.Lock();stop=threading.Event();abort_reads=threading.Event();receipts=[];failures=[]
    def status():
        with lock:body={**state,'heartbeat_unix':time.time()}
        put(config['status_put'],json.dumps(body).encode(),'application/json')
    def heartbeat():
        while not stop.wait(15):
            try:status()
            except Exception:pass
    status();thread=threading.Thread(target=heartbeat,daemon=True);thread.start();exit_code=1;tool=root/'ossutil64'
    try:
        manifest=json.loads((root/'source-manifest.json').read_text())
        for name,sha in manifest['files'].items():
            if hashlib.sha256((root/name).read_bytes()).hexdigest()!=sha:raise PermissionError('Storage source SHA changed')
        with opener.open(config['tool_get'],timeout=180) as response,tool.open('wb') as handle:
            while chunk:=response.read(1024**2):handle.write(chunk)
        if tool.stat().st_size!=config['tool_bytes'] or hashlib.sha256(tool.read_bytes()).hexdigest()!=config['tool_sha256']:
            raise PermissionError('Official CLI binary SHA mismatch')
        tool.chmod(0o700)
        version=subprocess.run([str(tool),'--version'],capture_output=True,text=True,timeout=20)
        if version.returncode or '1.7.19' not in version.stdout+version.stderr:raise RuntimeError('Frozen OSS CLI version mismatch')
        state['OSS_CLI_version']='1.7.19';state['OSS_CLI_binary_sha256']=config['tool_sha256']
        maximum=max(row['bytes'] for row in plan['objects']);free=shutil.disk_usage(root).free
        if free<maximum+512*1024**2:raise RuntimeError('Insufficient bounded storage scratch space')
        workers=2 if free>2*maximum+1024**3 else 1
        state.update(status='reading_immutable_historical_objects',workers=workers,max_scratch_payload_bytes=workers*maximum)
        env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
        def verify(row):
            if abort_reads.is_set():raise RuntimeError('Not_read_after_storage_failure')
            started=time.monotonic()
            with tempfile.TemporaryDirectory(prefix='readonly-history-',dir=root) as directory:
                target=Path(directory)/'opaque-object.bin'
                result=subprocess.run([str(tool),'probe','--download','--url',config['object_get'][row['key']],str(target)],
                    cwd=directory,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=7200)
                # Automatic probe diagnostics may include the signed URL. The
                # private temporary directory is destroyed, never archived.
                if result.returncode or not target.is_file():raise RuntimeError('OSS_CLI_download_failed')
                digest=hashlib.sha256();count=0
                with target.open('rb') as handle:
                    while chunk:=handle.read(4*1024**2):digest.update(chunk);count+=len(chunk)
                if count!=row['bytes'] or digest.hexdigest()!=row['expected_sha256']:raise RuntimeError('Historical_object_size_or_SHA_mismatch')
                target.unlink()
                return {'key':row['key'],'sha256':digest.hexdigest(),'bytes':count,'prior_sha_matches':True,
                    'oss_cli_full_readback_verified':True,'archive_members_not_extracted':True,'local_payload_bytes_saved':0,
                    'temporary_payload_removed_after_SHA':True,'executed_on_Nebula_Linux':True,'CLI_subcommand':'probe --download --url scoped_GET',
                    'CLI_version':'1.7.19','wall_seconds':round(time.monotonic()-started,3),'verified_unix':time.time()}
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures={pool.submit(verify,row):row for row in plan['objects']}
            for future in concurrent.futures.as_completed(futures):
                row=futures[future]
                try:
                    receipt=future.result();receipts.append(receipt)
                    with (out/'history_storage_receipts.jsonl').open('a') as handle:handle.write(json.dumps(receipt)+'\n');handle.flush();os.fsync(handle.fileno())
                    with lock:state['objects_verified']=len(receipts);state['bytes_verified']+=receipt['bytes']
                except Exception as error:
                    abort_reads.set()
                    failure={'key':row['key'],'error_type':type(error).__name__};failures.append(failure)
                    with lock:state['errors']=len(failures)
                status()
        if failures:raise RuntimeError('Historical_storage_reads_incomplete')
        exit_code=0;state['status']='completed_storage_only'
    except BaseException as error:
        state.update(status='storage_read_failed',error_type=type(error).__name__)
    finally:
        stop.set();thread.join(timeout=20)
        if tool.exists():tool.unlink()
        for diagnostic in root.glob('logOssProbe*.log'):diagnostic.unlink()
        remaining=len(list(root.glob('readonly-history-*')))
        if remaining:exit_code=1
        state.update(exit_code=exit_code,finished_unix=time.time(),storage_payload_copies_remaining=remaining)
        (out/'history_storage_summary.json').write_text(json.dumps(state,indent=2)+'\n')
        (out/'history_storage_failures.json').write_text(json.dumps(failures,indent=2)+'\n')
        (out/'worker.py').write_bytes((root/'worker.py').read_bytes());(out/'source-manifest.json').write_bytes((root/'source-manifest.json').read_bytes())
        # Tiny reports/source only; no object body, binary or raw CLI diagnostic.
        from evidence import pack
        data,artifact=pack(out)
        put(config['results_put'],data,'application/octet-stream');state.update(artifact=artifact,terminal=True);status()
        print(json.dumps({k:state[k] for k in ('mode','status','exit_code','objects_verified','bytes_verified','errors','model_api_calls','api_tokens')}),flush=True)
    return exit_code


if __name__=='__main__':raise SystemExit(main())
