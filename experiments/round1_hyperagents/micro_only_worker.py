"""Stage1A technical retry: retain verified S0 calibration, run two micro gens."""
import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request

import baseline_worker as base
from rpc_gateway import RPC


def extract(data, destination):
    package = destination.with_suffix('.tar.gz')
    package.write_bytes(data)
    destination.mkdir()
    with tarfile.open(package) as archive:
        for member in archive.getmembers():
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                raise ValueError('Unsafe resume artifact')
        archive.extractall(destination)


def main():
    started = time.monotonic()
    summary = {'stage':'1A','status':'micro_technical_retry','acceptance_passed':False,'cases':[]}
    exit_code = 1
    try:
        with (base.OUT/'worker.log').open('w') as log, contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            config = base.CONFIG
            reference = config['baseline_reference']
            with urllib.request.urlopen(reference['get'],timeout=120) as response:
                data = response.read()
            assert hashlib.sha256(data).hexdigest() == reference['sha256']
            previous = base.ROOT/'verified_previous'
            extract(data,previous)
            prior = previous/'output'
            raw = json.loads((prior/'headroom.json').read_text())
            for name,expected in raw['setup']['source_manifest']['files'].items():
                if name.startswith(('s0/','data/','evaluator/')):
                    assert hashlib.sha256((base.ROOT/name).read_bytes()).hexdigest()==expected,name
            recovered = json.loads((prior/'recovered_headroom.json').read_text())
            assert len(recovered['cases'])==4 and all(c['n_completed']==c['n_scored']==50 for c in recovered['cases'])
            summary['cases'] = recovered['cases']
            summary['headroom_numeric_passed'] = all(c['headroom_passed'] for c in summary['cases'])
            summary['baseline_reference'] = {k:v for k,v in reference.items() if k!='get'}
            summary['prior_micro_diagnostic'] = {'valid_diff_count':raw['micro']['valid_diff_count'],
                'attempted_generations':2,'reason':'proxy rejected identical legacy text/content before second model turn',
                'source_files_modified':False,'archive_sha256':reference['sha256']}
            for case in summary['cases']:
                name = case.get('artifact_subdir',case['domain']+'-'+case['alias'])
                assert Path(name).name==name
                shutil.copytree(prior/name,base.OUT/name)
            (base.OUT/'baseline_recovery_history.json').write_bytes((prior/'recovered_headroom.json').read_bytes())
            subprocess.run([sys.executable,'rootless.py'],stdout=log,stderr=log,timeout=1200,check=True)
            setup = json.loads(Path('cpu-setup-report.json').read_text())
            checks = {r['label']:r for r in setup['records']}
            assert all(checks[k].get('exit_code')==0 for k in ('build_cpu_image','cpu_image_runtime','container_firewall'))
            if checks['cpu_image_runtime'].get('fallback')=='delegated_user_namespace':
                base.os.environ['TRAININGFREE_ENGINE_USERNS']='1'
            summary['setup'] = setup
            rpc = RPC(config)
            for alias in ('solver_qwen','solver_cross'):
                items = [{'id':str(i),'inputs':{'domain':'paper_review','paper_text':'Synthetic connectivity check.'}} for i in range(4)]
                execution,predictions,_ = base.solve(rpc,alias,'wire-'+alias,items)
                assert execution.get('exit_code')==0 and len(predictions)==4 and all(p['status']=='completed' for p in predictions)
            summary['production_proxy_wire_passed'] = True
            (base.OUT/'headroom.json').write_text(json.dumps(summary,indent=2))
            base.put(config['progress_put'],json.dumps(summary).encode(),'application/json')
            base.put(config['status_put'],b'{"terminal":false,"phase":"verified_calibration_reused_micro_running"}','application/json')
            with urllib.request.urlopen(config['control_get'],timeout=30) as response:
                control = json.load(response)
            assert control['stage']=='1A' and control['action']=='run_micro' and control['generations']==2 and control['samples']==5
            with urllib.request.urlopen(control['asset_get'],timeout=60) as response:
                data = response.read()
            assert hashlib.sha256(data).hexdigest()==control['asset_sha256']
            destination = base.ROOT/'micro_driver'
            extract(data,destination)
            spec = importlib.util.spec_from_file_location('trusted_micro_driver',destination/'micro_driver.py')
            module = importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            summary['micro_driver_sha256'] = control['asset_sha256']
            summary['micro'] = module.run({'rpc':rpc,'solve':base.solve,'grade':base.grade,'formatter':base.formatter,
                'container':base.container,'engine':base.engine,'root':base.ROOT,'out':base.OUT,'config':config})
            summary['acceptance_passed'] = summary['headroom_numeric_passed'] and summary['micro']['acceptance_passed']
            summary['status'] = 'stage1a_calibration_and_micro_complete'
            exit_code = 0
    except Exception as error:
        summary.update(status='infrastructure_failed',error_type=type(error).__name__,error_message=str(error)[:200])
    finally:
        summary['elapsed_seconds'] = round(time.monotonic()-started,3)
        (base.OUT/'headroom.json').write_text(json.dumps(summary,indent=2))
        package = base.ROOT/'worker-results.tar.gz'
        with tarfile.open(package,'w:gz') as archive: archive.add(base.OUT,arcname='output')
        data = package.read_bytes();digest = hashlib.sha256(data).hexdigest()
        base.put(base.CONFIG['results_put'],data,'application/octet-stream')
        base.put(base.CONFIG['status_put'],json.dumps({'terminal':True,'exit_code':exit_code,
            'archive_sha256':digest,'status':summary['status']}).encode(),'application/json')
        print('STAGE1A_BASELINE '+json.dumps({'status':summary['status'],'archive_sha256':digest,'exit_code':exit_code}),flush=True)
    raise SystemExit(exit_code)


if __name__=='__main__': main()
