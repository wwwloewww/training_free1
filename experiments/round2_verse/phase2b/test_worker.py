"""Zero-API Nebula architecture tests, failure-preserving in-memory evidence."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request


def put(url,data,content_type):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request=urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':content_type})
    with opener.open(request,timeout=180) as response:
        if response.status not in (200,201):raise RuntimeError('Scoped evidence upload failed')


def main():
    if sys.platform!='linux' or os.geteuid()!=0:raise RuntimeError('Trusted Nebula Linux worker required')
    root=Path.cwd();out=root/'output';out.mkdir(exist_ok=True);out.chmod(0o777)
    config=json.loads((root/'private-offline.json').read_text())
    if config['model_calls_allowed'] is not False or config['hard_token_budget']!=0 or config['mode']!='phase2b_architecture_tests':
        raise PermissionError('Zero-model architecture authorization required')
    if any(key in os.environ for key in ('DASHSCOPE_API_KEY','OPENAI_API_KEY','ANTHROPIC_API_KEY','AWS_SECRET_ACCESS_KEY')):
        raise PermissionError('Model credentials forbidden in Stage0 worker')
    summary={'phase':'2B-0','mode':config['mode'],'model_api_calls':0,'api_tokens':0,'status':'preparing',
             'gate_2b0_passed':False,'started_unix':time.time(),'later_stages_authorized':False}
    def status():
        summary['heartbeat_unix']=time.time();put(config['status_put'],json.dumps(summary).encode(),'application/json')
    def run(command,label,timeout):
        summary.update(status='running',operation=label);status()
        env={**os.environ,'PYTHONPATH':str(root)+':'+str(root/'patched'),'PYTHONDONTWRITEBYTECODE':'1'}
        with (out/(label+'.log')).open('w') as handle:
            process=subprocess.Popen(command,stdout=handle,stderr=handle,env=env)
            deadline=time.monotonic()+timeout
            while process.poll() is None:
                if time.monotonic()>deadline:process.terminate();process.wait(timeout=30);raise TimeoutError(label+' exceeded bounded wall time')
                status();time.sleep(5)
            if process.returncode:raise RuntimeError(label+' failed; preserve original private evidence, no rerun')
    exit_code=1
    try:
        manifest=json.loads((root/'source-manifest.json').read_text())
        for name,expected in manifest['files'].items():
            if hashlib.sha256((root/name).read_bytes()).hexdigest()!=expected:raise PermissionError('Source snapshot mismatch')
        snapshot=out/'reviewed-source-snapshot';snapshot.mkdir()
        for name in manifest['files']:
            destination=snapshot/name;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,destination)
        shutil.copyfile(root/'source-manifest.json',snapshot/'source-manifest.json')
        run([sys.executable,'setup_rootless.py'],'phase2b-setup',1500)
        from .restore_imo_inputs import restore
        restore(config,json.loads((root/'imo_input_restore_plan.json').read_text()),out/'imo-inputs')
        engine=json.loads((root/'engine-config.json').read_text())
        # The trusted test container's root maps to engine UID20001. Retain
        # private mode0600 CSVs; they never enter any g/h role mount.
        for path in [out/'imo-inputs',*(out/'imo-inputs').rglob('*')]:os.chown(path,engine['engine_uid'],engine['engine_uid'])
        from remote_tests import offline
        result=offline(['-m','phase2b.unit_runner'],[(root,'/code','ro'),(out,'/output','rw')],
                       env=['PYTHONPATH=/code:/code/patched'],timeout=1200)
        (out/'phase2b-units.stdout.txt').write_text(result.stdout);(out/'phase2b-units.stderr.txt').write_text(result.stderr)
        units=json.loads((out/'unit_tests_2b.new.json').read_text()) if (out/'unit_tests_2b.new.json').exists() else {}
        summary['new_units']={k:units.get(k) for k in ('tests_run','failures','errors','imo_contracts_passed','passed')}
        if result.returncode or units.get('passed') is not True or units.get('imo_contracts_passed')!=9:
            raise RuntimeError('New offline acceptance test failure; stop Phase2B')
        run([sys.executable,'-B','-m','phase2b.fixture_cycle'],'phase2b-fixture-cycle',1800)
        fixture=json.loads((out/'phase2b_dual_rail_fixture.json').read_text())
        if fixture['passed'] is not True:raise RuntimeError('Actual dual-rail fixture failed')
        summary['new_units_and_fixture_passed']=True;exit_code=0
    except BaseException as error:
        summary.update(status='failed',error_type=type(error).__name__,error_message=str(error)[:300],
                       stop_loss=True,no_automatic_rerun=True)
    finally:
        if (root/'engine-namespace.json').exists():
            try:
                from engine_ns import stop
                before=hashlib.sha256((out/'rootless_setup_evidence.json').read_bytes()).hexdigest()
                stop(root)
                if hashlib.sha256((out/'rootless_setup_evidence.json').read_bytes()).hexdigest()!=before:raise RuntimeError('Setup evidence changed during cleanup')
                summary['namespace_cleanup_preserved_evidence']=True
            except BaseException as error:
                summary.update(cleanup_error_type=type(error).__name__);exit_code=1
        summary.update(status='completed' if exit_code==0 else 'failed',exit_code=exit_code,finished_unix=time.time())
        (out/'worker_summary.json').write_text(json.dumps(summary,indent=2)+'\n')
        from evidence import pack
        payload,record=pack(out)
        put(config['results_put'],payload,'application/octet-stream');del payload
        summary.update(artifact=record,terminal=True);status()
        print(json.dumps(summary),flush=True)
    return exit_code


if __name__=='__main__':raise SystemExit(main())
