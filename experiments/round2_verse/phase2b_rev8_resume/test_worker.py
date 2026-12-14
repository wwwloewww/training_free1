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
    if config['model_calls_allowed'] is not False or config['hard_token_budget']!=0 or config['mode']!='phase2b_rev8_resume_architecture_tests':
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
        run([sys.executable,'setup_rootless.py'],'phase2b_rev8_resume-setup',1500)
        run([sys.executable,'remote_tests.py'],'phase2b_rev8_resume-legacy51',3600)
        from .restore_imo_inputs import restore
        restore(config,json.loads((root/'imo_input_restore_plan.json').read_text()),out/'imo-inputs')
        engine=json.loads((root/'engine-config.json').read_text())
        # Match the actual container USER10001 mapping, not engine UID20001.
        # The private staging root remains0700; CSVs are0400 and are mounted
        # only for the trusted acceptance process, never in any g/h container.
        mapping={'uid':engine['container_host_uid'],'gid':engine['container_host_gid']}
        for path in [out/'imo-inputs',*(out/'imo-inputs').rglob('*')]:
            os.chown(path,mapping['uid'],mapping['gid'])
            path.chmod(0o700 if path.is_dir() else 0o400)
        (out/'imo_uid_staging.json').write_text(json.dumps({'container_uid':10001,'mapped_host_uid':mapping['uid'],
            'mapped_host_gid':mapping['gid'],'engine_uid':engine['engine_uid'],'CSV_modes':{p.name:oct(p.stat().st_mode&0o777) for p in (out/'imo-inputs').glob('*.csv')},
            'sealed_partition_restored':False,'model_api_calls':0,'api_tokens':0},indent=2)+'\n')
        from remote_tests import offline
        result=offline(['-m','phase2b_rev8_resume.unit_runner'],[(root,'/code','ro'),(out,'/output','rw')],
                       env=['PYTHONPATH=/code:/code/patched'],timeout=1200)
        (out/'phase2b_rev8_resume-units.stdout.txt').write_text(result.stdout);(out/'phase2b_rev8_resume-units.stderr.txt').write_text(result.stderr)
        units=json.loads((out/'unit_tests_2b.new.json').read_text()) if (out/'unit_tests_2b.new.json').exists() else {}
        summary['new_units']={k:units.get(k) for k in ('tests_run','failures','errors','imo_contracts_passed','pid_contracts_passed','passed')}
        if result.returncode or units.get('passed') is not True or units.get('imo_contracts_passed')!=9 or units.get('pid_contracts_passed')!=5 or units.get('tests_run')!=99 or units.get('rev8_contracts_passed')!=13 or units.get('codec_contracts_passed')!=7 or units.get('native_contracts_passed')!=20 or units.get('ladder_contracts_passed')!=14 or units.get('rev7_contracts_passed')!=19:
            raise RuntimeError('New offline acceptance test failure; stop Phase2B')
        run([sys.executable,'-B','-m','phase2b_rev8_resume.fixture_cycle'],'phase2b_rev8_resume-fixture-cycle',1800)
        pid=json.loads((out/'PID_isolation.json').read_text())
        if pid.get('passed') is not True or len(pid.get('roles',[]))!=17 or len(pid.get('overlapping_g_h_pairs',[]))<7:
            raise RuntimeError('Private PID or real-concurrency acceptance missing')
        summary['PID_private_and_overlap_passed']=True
        fixture=json.loads((out/'phase2b_rev8_resume_dual_rail_fixture.json').read_text())
        if fixture['passed'] is not True:raise RuntimeError('Actual dual-rail fixture failed')
        negative=json.loads((out/'UID_negative_isolation.json').read_text())
        integrity=json.loads((out/'s0_integrity_pre_call.json').read_text())
        legacy=json.loads((out/'unit_tests.json').read_text())
        if negative.get('passed') is not True or integrity.get('passed') is not True or len(integrity.get('cases',[]))!=3:
            raise RuntimeError('Rev3 UID isolation or actual pre-call S0 integrity acceptance missing')
        if legacy.get('passed') is not True or legacy.get('tests_run')!=51:raise RuntimeError('Legacy51 regression acceptance missing')
        summary.update(legacy51_passed=True,UID_negative_isolation_passed=True,s0_integrity_pre_call_passed=True,
                       full_dual_rail_fixture_passed=True,all_99_unit_contracts_and_UID_integration_passed=True)
        run([sys.executable,'-B','-m','phase2b_rev8_resume.image_preflight'],'phase2b_rev8_resume-real-image-preflight',2400)
        summary['task_image_preflight_passed']=True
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
