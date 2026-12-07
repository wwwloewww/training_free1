"""Nebula CPU entry: Rev2 only; no Stage1B control or entry point."""
import contextlib
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import time

import baseline_worker as base
from rpc_gateway import RPC

LABELS = {'paper_review':{'accept','reject'},
          'imo_grading':{'incorrect','partial','almost','correct'}}


def main():
    started = time.monotonic()
    summary = {'stage':'1A', 'revision':'Stage1A-Rev2', 'seed':'S0_contract',
               'status':'starting', 'cases':[], 'acceptance_passed':False, 'stage1b_started':False}
    code = 1
    def progress():
        (base.OUT / 'headroom.json').write_text(json.dumps(summary, indent=2))
        base.put(base.CONFIG['progress_put'], json.dumps(summary).encode(), 'application/json')
    try:
        with (base.OUT / 'worker.log').open('w') as log, contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            assert base.CONFIG['revision'] == 'Stage1A-Rev2'
            manifest = json.loads((base.ROOT / 'source-manifest.json').read_text())
            for name, digest in manifest['files'].items():
                assert hashlib.sha256((base.ROOT / name).read_bytes()).hexdigest() == digest, name
            subprocess.run([sys.executable, 'rootless.py'], stdout=log, stderr=log, timeout=1200, check=True)
            setup = json.loads(Path('cpu-setup-report.json').read_text())
            checks = {r['label']:r for r in setup['records']}
            assert all(checks[k].get('exit_code') == 0 for k in ('build_cpu_image','cpu_image_runtime','container_firewall'))
            if checks['cpu_image_runtime'].get('fallback') == 'delegated_user_namespace':
                base.os.environ['TRAININGFREE_ENGINE_USERNS'] = '1'
            summary.update(setup=setup, status='contract_calibration_running')
            rpc = RPC(base.CONFIG)
            base.put(base.CONFIG['status_put'], b'{"terminal":false,"phase":"rev2_calibration"}', 'application/json')
            progress()
            def evaluate(alias, domain, split):
                formatter = base.formatter(domain)
                with (base.ROOT / 'data' / domain / (split + '.csv')).open(newline='') as file:
                    rows = list(csv.DictReader(file))
                assert len(rows) == 50
                items = [{'id':r[formatter.QUESTION_ID], 'inputs':formatter.format_input_dict(r)} for r in rows]
                execution, predictions, case = base.solve(rpc, alias, domain + '-' + alias, items)
                complete = len(predictions) == 50 and all(p['status'] == 'completed' for p in predictions)
                result = {'alias':alias, 'model':base.CONFIG['aliases'][alias], 'domain':domain,
                          'n_requested':50, 'n_completed':sum(p['status']=='completed' for p in predictions),
                          'artifact_subdir':case.name, 'headroom_passed':False,
                          'status':'infrastructure_incomplete', 'thinking_enabled':True}
                if complete and execution.get('exit_code') == 0:
                    report = base.grade(domain, rows, predictions, case)
                    compatible = sum(isinstance(p['prediction'], str) and p['prediction'] in LABELS[domain] for p in predictions)
                    result.update(status='complete', correct=report['total_correct'], n_scored=report['total'],
                                  accuracy=report['overall_accuracy'], legal_label_count=compatible,
                                  legal_label_rate=compatible/50, contract_passed=compatible/50 >= .95,
                                  headroom_passed=.35 <= report['overall_accuracy'] <= .70 and compatible/50 >= .95)
                    if domain == 'imo_grading':
                        result['normalized_mae'] = report['normalized_mean_absolute_error']
                return result
            concurrency = base.CONFIG.get('case_concurrency',2)
            assert type(concurrency) is int and 1 <= concurrency <= 6
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                futures = [pool.submit(evaluate, alias, domain, split)
                    for alias in ('solver_qwen','solver_glm','solver_deepseek')
                    for domain, split in (('paper_review','source_val'),('imo_grading','val'))]
                for future in as_completed(futures):
                    summary['cases'].append(future.result())
                    progress()
            summary['qualified_aliases'] = [alias for alias in ('solver_qwen','solver_glm','solver_deepseek')
                if len([r for r in summary['cases'] if r['alias'] == alias]) == 2 and
                all(r['headroom_passed'] for r in summary['cases'] if r['alias'] == alias)]
            summary['headroom_passed'] = 'solver_qwen' in summary['qualified_aliases'] and any(
                a in summary['qualified_aliases'] for a in ('solver_glm','solver_deepseek'))
            # Do not promote a failing model. The smokes remain technical
            # diagnostics when calibration fails; map freezing is a final gate.
            summary['micro_solver_alias'] = 'solver_qwen'
            progress()
            for arm, generations, assets, folder in (
                ('I_textbook',2,'textbook_assets','textbook_phase'),
                ('I_0',5,'evolution_assets','evolution_phase')):
                summary['status'] = arm + '_micro_running'
                progress()
                spec = importlib.util.spec_from_file_location('rev2_' + arm, base.ROOT / assets / 'micro_driver.py')
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                phase = base.OUT / folder
                phase.mkdir()
                def solve(transport, alias, tag, items):
                    return base.solve(transport, alias, arm + '-' + tag, items)
                config = {**base.CONFIG, 'run_id':base.CONFIG['run_id'] + '-' + arm}
                summary['textbook' if arm == 'I_textbook' else 'micro'] = module.run({
                    'rpc':rpc, 'solve':solve, 'grade':base.grade, 'formatter':base.formatter,
                    'container':base.container, 'engine':base.engine, 'root':base.ROOT,
                    'out':phase, 'config':config, 'generations':generations, 'coach_arm':arm})
                progress()
            summary['acceptance_passed'] = summary['headroom_passed'] and summary['textbook']['acceptance_passed'] and summary['micro']['acceptance_passed']
            summary['status'] = 'rev2_experiments_complete'
            code = 0
    except Exception as error:
        summary.update(status='infrastructure_failed', error_type=type(error).__name__, error_message=str(error)[:200])
    finally:
        summary['elapsed_seconds'] = round(time.monotonic() - started, 3)
        (base.OUT / 'headroom.json').write_text(json.dumps(summary, indent=2))
        package = base.ROOT / 'worker-results.tar.gz'
        with tarfile.open(package, 'w:gz') as archive:
            archive.add(base.OUT, arcname='output')
        data = package.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        base.put(base.CONFIG['results_put'], data, 'application/octet-stream')
        base.put(base.CONFIG['status_put'], json.dumps({'terminal':True, 'exit_code':code,
            'archive_sha256':digest, 'status':summary['status']}).encode(), 'application/json')
        print(json.dumps({'stage':'1A', 'revision':'Rev2', 'status':summary['status'], 'exit_code':code,
                          'archive_sha256':digest}), flush=True)
    raise SystemExit(code)


if __name__ == '__main__':
    main()
