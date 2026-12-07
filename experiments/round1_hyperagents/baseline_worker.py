"""CPU-host Stage1A baseline driver. No test data and no Stage1B entry point."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from rpc_gateway import RPC, start

# Paper text exceeds the standard library's 128KiB default. This affects only
# trusted CSV decoding, never the bytes sent to the frozen TaskAgent or scorer.
csv.field_size_limit(32 * 1024**2)
ROOT = Path.cwd()
os.environ['CONTAINERS_CONF'] = str(ROOT/'containers-stage1a.conf')
OUT = ROOT/'output'
OUT.mkdir(exist_ok=True)
CONFIG = json.loads(Path('private-rpc.json').read_text())


def put(url, data, content_type):
    request = urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':content_type})
    with urllib.request.urlopen(request,timeout=120):
        pass


def engine():
    cmd = ['podman','--storage-driver=vfs','--runtime=crun']
    if os.environ.get('TRAININGFREE_ENGINE_USERNS') == '1':
        cmd = [sys.executable,'userns_exec.py'] + cmd
    return cmd


def container(name, mounts, command, timeout=3600, env=None, cwd='/'):
    argv = engine()+['run','--rm','--name',name,'--network=none','--http-proxy=false',
        '--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--cgroups=disabled',
        '--tmpfs','/tmp:rw,nosuid,size=256m','--workdir',cwd]
    for src,dest,mode in mounts:
        argv += ['-v',str(Path(src).resolve())+':'+dest+':'+mode]
    for key,value in (env or {}).items():
        argv += ['-e',key+'='+value]
    argv += ['trainingfree1-stage1a-cpu'] + command
    try:
        p = subprocess.run(argv,capture_output=True,text=True,timeout=timeout)
        return {'exit_code':p.returncode,'stdout':p.stdout[-3000:],'stderr':p.stderr[-2000:]}
    except subprocess.TimeoutExpired:
        return {'error':'TimeoutExpired'}
    finally:
        subprocess.run(engine()+['rm','-f',name],capture_output=True,timeout=30)


def formatter(domain):
    filename = 'paper_review/utils.py' if domain=='paper_review' else 'imo/grading_utils.py'
    path = ROOT/'evaluator/domains'/filename
    spec = importlib.util.spec_from_file_location('frozen_domain_'+domain,path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def solve(rpc, alias, tag, items):
    case = OUT/tag
    case.mkdir()
    result_dir = case/'solver'
    result_dir.mkdir()
    result_dir.chmod(0o777)
    inputs = case/'input'
    inputs.mkdir()
    (inputs/'inputs.json').write_text(json.dumps({'alias':alias,'items':items,
        'max_concurrency':CONFIG.get('solver_threads_by_alias',{}).get(alias,4)}))
    (inputs/'s0-manifest.json').write_bytes(Path('s0-manifest.json').read_bytes())
    gateway = start(rpc,case/'proxy','solver_task',CONFIG['run_id']+'-'+tag,alias)
    try:
        result = container('tf1-'+tag,[('s0','/initial','ro'),(inputs,'/input','ro'),
            (result_dir,'/output','rw'),(case/'proxy','/proxy','ro'),
            ('solver_runner.py','/runner.py','ro'),('sdk_transport.py','/sdk_transport.py','ro')],['python','/runner.py'],
            timeout=14400,env={
            'OPENAI_BASE_URL':'http://127.0.0.1:8080/v1','OPENAI_API_BASE':'http://127.0.0.1:8080/v1',
            'OPENAI_API_KEY':'ledger-proxy-only','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1',
            'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'},cwd='/initial')
    finally:
        gateway.shutdown()
    prediction_file = result_dir/'predictions.json'
    predictions = json.loads(prediction_file.read_text()) if prediction_file.exists() else []
    (case/'execution.json').write_text(json.dumps(result,indent=2))
    return result,predictions,case


def grade(domain, rows, predictions, case):
    module = formatter(domain)
    key = module.QUESTION_ID
    by_id = {p['id']:p['prediction'] for p in predictions}
    dest = case/'grading'
    dest.mkdir()
    dest.chmod(0o777)
    fields = list(rows[0])+['prediction']
    with (dest/'predictions.csv').open('w',newline='') as file:
        writer = csv.DictWriter(file,fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({**row,'prediction':by_id[row[key]]})
    result = container('tf1-grade-'+case.name,[('evaluator','/evaluator','ro'),(dest,'/evals','rw')],
             ['python','-m','domains.report','--domain',domain,'--dname','/evals'],timeout=120,cwd='/evaluator')
    if result.get('exit_code') != 0 or not (dest/'report.json').exists():
        raise RuntimeError('Frozen CPU evaluator failed')
    return json.loads((dest/'report.json').read_text())


def main():
    started = time.monotonic()
    summary = {'stage':'1A','status':'running','acceptance_passed':False,'cases':[]}
    exit_code = 1
    try:
        with (OUT/'worker.log').open('w') as log,contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
            result = subprocess.run([sys.executable,'rootless.py'],stdout=log,stderr=log,timeout=1200)
            setup = json.loads(Path('cpu-setup-report.json').read_text())
            by_label = {r['label']:r for r in setup['records']}
            required = ('build_cpu_image','cpu_image_runtime','container_firewall')
            if not all(by_label.get(k,{}).get('exit_code')==0 for k in required):
                raise RuntimeError('CPU container setup/penetration prerequisite failed')
            if by_label['cpu_image_runtime'].get('fallback')=='delegated_user_namespace':
                os.environ['TRAININGFREE_ENGINE_USERNS']='1'
            summary['setup'] = setup
            rpc = RPC(CONFIG)
            for alias in ('solver_qwen','solver_cross'):
                wire_items = [{'id':str(i),'inputs':{'domain':'paper_review','paper_text':'Synthetic connectivity check.'}} for i in range(4)]
                execution,wire,_ = solve(rpc,alias,'wire-'+alias,wire_items)
                if execution.get('exit_code')!=0 or len(wire)!=4 or any(p['status']!='completed' for p in wire):
                    raise RuntimeError('Actual S0 proxy wire/concurrency check failed')
            summary['production_proxy_wire_passed'] = True
            def evaluate_case(case_spec):
                alias,domain,split = case_spec
                module = formatter(domain)
                with Path('data',domain,split+'.csv').open(newline='') as file:
                    rows = list(csv.DictReader(file))
                assert len(rows)==50
                items = [{'id':row[module.QUESTION_ID],'inputs':module.format_input_dict(row)} for row in rows]
                execution,predictions,case = solve(rpc,alias,domain+'-'+alias,items)
                completed = sum(p['status']=='completed' for p in predictions)
                record = {'domain':domain,'alias':alias,'n_requested':50,'n_completed':completed,
                          'model':CONFIG['aliases'][alias]}
                if execution.get('exit_code')==0 and completed==50 and len(predictions)==50:
                    report = grade(domain,rows,predictions,case)
                    record.update(status='complete',accuracy=report['overall_accuracy'],
                                  correct=report['total_correct'],n_scored=report['total'],
                                  headroom_passed=0.35<=report['overall_accuracy']<=0.70)
                    if domain=='imo_grading':
                        record['normalized_mae'] = report['normalized_mean_absolute_error']
                        record['mae_points'] = report['normalized_mean_absolute_error']*7
                else:
                    record.update(status='infrastructure_incomplete',accuracy=None,headroom_passed=False)
                if rpc.exhausted.is_set():
                    raise RuntimeError('Stage1A hard budget exhausted; completed artifacts retained')
                return record
            cases = [(alias,domain,split) for alias in ('solver_qwen','solver_cross')
                     for domain,split in (('paper_review','source_val'),('imo_grading','val'))]
            # Two isolated case containers, four solver threads each; at most
            # eight in-flight API calls within the same 4CPU/8GiB worker.
            with ThreadPoolExecutor(max_workers=2) as pool:
                for record in pool.map(evaluate_case,cases):
                    summary['cases'].append(record)
                    (OUT/'headroom.json').write_text(json.dumps(summary,indent=2))
            summary['headroom_numeric_passed'] = all(r['headroom_passed'] for r in summary['cases'])
            summary['status'] = 'headroom_complete_waiting_micro'
            put(CONFIG['progress_put'],json.dumps(summary).encode(),'application/json')
            put(CONFIG['status_put'],json.dumps({'terminal':False,'phase':'headroom_complete'}).encode(),'application/json')
            deadline = time.monotonic()+1800
            control = None
            while time.monotonic()<deadline:
                try:
                    with urllib.request.urlopen(CONFIG['control_get'],timeout=20) as response:
                        control = json.load(response)
                    break
                except urllib.error.HTTPError as e:
                    if e.code!=404:
                        raise RuntimeError('Micro control read failed') from None
                time.sleep(2)
            if control is None:
                raise TimeoutError('Bounded micro-control wait expired')
            if control.get('stage')!='1A':
                raise ValueError('Stage1B is prohibited by worker control gate')
            if control.get('action')=='run_micro':
                if control.get('generations')!=2 or control.get('samples')!=5:
                    raise ValueError('Micro scope must remain two generations and five samples')
                with urllib.request.urlopen(control['asset_get'],timeout=60) as response:
                    data = response.read()
                if hashlib.sha256(data).hexdigest()!=control['asset_sha256']:
                    raise ValueError('Micro driver artifact hash mismatch')
                package = ROOT/'micro-driver.tar.gz'
                package.write_bytes(data)
                dest = ROOT/'micro_driver'
                dest.mkdir()
                with tarfile.open(package) as archive:
                    for member in archive.getmembers():
                        path = Path(member.name)
                        if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                            raise ValueError('Unsafe micro driver archive')
                    archive.extractall(dest)
                spec = importlib.util.spec_from_file_location('trusted_micro_driver',dest/'micro_driver.py')
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                summary['micro_driver_sha256'] = control['asset_sha256']
                summary['micro'] = module.run({'rpc':rpc,'solve':solve,'grade':grade,'formatter':formatter,
                    'container':container,'engine':engine,'root':ROOT,'out':OUT,'config':CONFIG})
                summary['acceptance_passed'] = summary['headroom_numeric_passed'] and summary['micro'].get('acceptance_passed') is True
                summary['status'] = 'stage1a_calibration_and_micro_complete'
            elif control.get('action')=='finish':
                summary['status'] = 'headroom_complete_micro_not_executed'
            else:
                raise ValueError('Unrecognized Stage1A-only control action')
            exit_code = 0
    except Exception as e:
        summary.update(status='infrastructure_failed',error_type=type(e).__name__,error_message=str(e)[:200])
    finally:
        summary['elapsed_seconds'] = round(time.monotonic()-started,3)
        (OUT/'headroom.json').write_text(json.dumps(summary,indent=2))
        archive_path = ROOT/'worker-results.tar.gz'
        with tarfile.open(archive_path,'w:gz') as archive:
            archive.add(OUT,arcname='output')
        data = archive_path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        put(CONFIG['results_put'],data,'application/octet-stream')
        put(CONFIG['status_put'],json.dumps({'terminal':True,'exit_code':exit_code,'archive_sha256':digest,
            'status':summary['status']}).encode(),'application/json')
        print('STAGE1A_BASELINE '+json.dumps({'status':summary['status'],'archive_sha256':digest,'exit_code':exit_code}),flush=True)
    raise SystemExit(exit_code)


if __name__ == '__main__':
    main()
