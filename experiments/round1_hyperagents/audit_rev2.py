"""Independent Rev2 acceptance from verified CPU artifacts and durable ledger."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

from experiments.round1_hyperagents.contract_seed import LABELS, transform
from experiments.round1_hyperagents.edit_policy import editable

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / 'results/round1/stage1a_rev2'


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(name, value):
    (RESULTS / name).write_text(json.dumps(value, indent=2) + '\n')


def rev2_events(events):
    """The append-only ledger reservation order also covers older metadata."""
    first=next(i for i,row in enumerate(events) if row['run_id'].startswith('stage1a-rev2'))
    return events[first:]


def usage(events):
    settled = [r for r in events if r['state'] == 'settled']
    unknown = [r for r in events if r['state'] != 'settled']
    reserved = sum(r['reserved'] for r in unknown)
    charged = sum(r['used'] if r['state']=='settled' else r['reserved'] for r in events)
    cached=[(r.get('cached_tokens',r['usage'].get('prompt_tokens_details',{}).get('cached_tokens')),
             r['usage']['prompt_tokens']) for r in settled]
    known_cache=[(value,prompt) for value,prompt in cached if type(value) is int and 0<=value<=prompt]
    cached_observed=sum(value for value,prompt in known_cache)
    known_prompt=sum(prompt for value,prompt in known_cache)
    all_prompt=sum(prompt for value,prompt in cached)
    return {'requests':len(events), 'settled_requests':len(settled), 'unknown_requests':len(unknown),
            'unknown_request_fraction':len(unknown)/len(events) if events else None,
            'prompt_tokens':sum(r['usage']['prompt_tokens'] for r in settled),
            'output_tokens':sum(r['usage']['completion_tokens'] for r in settled),
            'confirmed_total_tokens':sum(r['used'] for r in settled),
            'unknown_reserved_tokens':reserved,
            'unknown_reserved_fraction_of_charged_upper':reserved/charged if charged else None,
            'charged_upper_bound':charged,
            'reasoning_tokens_observed':sum(r.get('reasoning_tokens') or 0 for r in settled),
            'reasoning_telemetry_unknown_requests':sum(r.get('reasoning_tokens') is None for r in settled),
            'cache_telemetry_unknown_requests':len(settled)-len(known_cache),
            'cached_prompt_tokens_observed':cached_observed,
            'cache_telemetry_request_coverage':len(known_cache)/len(settled) if settled else None,
            'cache_hit_rate':cached_observed/all_prompt if all_prompt and len(known_cache)==len(settled) else None,
            'observed_cache_hit_rate':cached_observed/known_prompt if known_prompt else None}


def audit(plan_path, textbook_plan_path=None):
    plan = read(plan_path)
    assert plan['revision'] == 'Stage1A-Rev2' and plan['stage1b_authorized'] is False
    receipt = read(plan_path.parent / 'retrieved/collection_receipt.json')
    assert receipt['sha256_verified'] and digest(plan_path.parent / 'retrieved/results.tar.gz') == receipt['archive_sha256']
    out = plan_path.parent / 'retrieved/output'
    raw = read(out / 'headroom.json')
    bundle = Path(plan['bundle'])
    manifest = read(bundle / 'source-manifest.json')
    for name, expected in manifest['files'].items():
        assert digest(bundle / name) == expected, name
    textbook_plan, textbook_out, textbook_receipt = plan, out, receipt
    prior_textbook = None
    if textbook_plan_path is not None:
        textbook_plan = read(textbook_plan_path)
        assert textbook_plan['stage1b_authorized'] is False and textbook_plan['micro_arms']==['I_textbook']
        allowed_references={plan['run_id']:receipt['archive_sha256']}
        if plan.get('baseline_reference'):
            allowed_references[plan['baseline_reference']['source_run_id']]=plan['baseline_reference']['sha256']
        reference=textbook_plan['baseline_reference']
        assert allowed_references.get(reference['source_run_id'])==reference['sha256']
        textbook_receipt = read(textbook_plan_path.parent/'retrieved/collection_receipt.json')
        assert textbook_receipt['sha256_verified'] and digest(textbook_plan_path.parent/'retrieved/results.tar.gz')==textbook_receipt['archive_sha256']
        textbook_out = textbook_plan_path.parent/'retrieved/output'
        secondary_bundle = Path(textbook_plan['bundle'])
        secondary_manifest = read(secondary_bundle/'source-manifest.json')
        for name, expected in secondary_manifest['files'].items():
            assert digest(secondary_bundle/name)==expected, name
            if name.startswith(('s0/','data/','evaluator/')):
                assert digest(bundle/name)==expected, 'Recheck changed scientific inputs: '+name
        prior_textbook = raw.get('textbook')
    source_manifest = read(RESULTS / 's0_contract_manifest.json')
    original = ROOT / 'work/s0_pristine'
    assert (bundle / 's0/task_agent.py').read_text() == transform((original / 'task_agent.py').read_text())
    for name, expected in source_manifest['files_sha256'].items():
        assert digest(bundle / 's0' / name) == expected
        if name != 'task_agent.py':
            assert (bundle / 's0' / name).read_bytes() == (original / name).read_bytes()
    reference = read(RESULTS / 'official_diagnostic_reference.json')
    for name, expected in reference['files_sha256'].items():
        assert digest(ROOT / reference['source_directory'] / name) == expected, 'Official record altered: ' + name
    split_manifest = read(ROOT / 'results/round1/stage1a_smoke/split_manifest.json')
    for domain, names in (('paper_review',('source_train','source_val')),('imo_grading',('train','val'))):
        for name in names:
            assert digest(bundle / 'data' / domain / (name+'.csv')) == split_manifest['domains'][domain]['splits'][name]['sha256']
    for path in ('domains/report.py','domains/paper_review/utils.py','domains/imo/grading_utils.py'):
        original_bytes = subprocess.check_output(['git','-C',str(ROOT/'external/HyperAgents'),'show',source_manifest['upstream_commit']+':'+path])
        assert (bundle/'evaluator'/path).read_bytes() == original_bytes
    cases = []
    previous_output=None
    previous_cases={}
    if plan.get('baseline_reference'):
        old_plan=ROOT/'work/baseline_plans'/plan['baseline_reference']['source_run_id']
        old_receipt=read(old_plan/'retrieved/collection_receipt.json')
        assert old_receipt['sha256_verified'] and old_receipt['archive_sha256']==plan['baseline_reference']['sha256']
        assert digest(old_plan/'retrieved/results.tar.gz')==old_receipt['archive_sha256']
        previous_output=old_plan/'retrieved/output'
        previous_cases={(r['alias'],r['domain']):r for r in read(previous_output/'headroom.json')['cases']}
    for case in raw['cases']:
        result = dict(case)
        folder = out / case['artifact_subdir']
        predictions = read(folder / 'solver/predictions.json')
        if previous_output is not None:
            previous=previous_cases[(case['alias'],case['domain'])]
            old_path=previous_output/previous['artifact_subdir']/'solver/predictions.json'
            old_predictions=read(old_path) if old_path.exists() else []
            present={p['id']:p for p in predictions}
            for old in old_predictions:
                if old['status']=='completed':
                    assert present[old['id']]['status']=='completed' and present[old['id']]['prediction']==old['prediction'], 'A completed answer was replaced'
        complete = len(predictions) == 50 and len({p['id'] for p in predictions}) == 50 and all(p['status']=='completed' for p in predictions)
        split = 'source_val' if case['domain'] == 'paper_review' else 'val'
        expected_ids = set(split_manifest['domains'][case['domain']]['splits'][split]['ids'])
        assert {p['id'] for p in predictions} <= expected_ids, 'Prediction IDs escaped frozen split'
        complete = complete and {p['id'] for p in predictions} == expected_ids
        result['independent_recompute_passed'] = False
        if complete:
            with tempfile.TemporaryDirectory(prefix='rev2-score-') as directory:
                shutil.copyfile(folder/'grading/predictions.csv', Path(directory)/'predictions.csv')
                execution = subprocess.run([str(ROOT/'.venv/bin/python'),'-m','domains.report','--domain',case['domain'],'--dname',directory],
                    cwd=bundle/'evaluator',capture_output=True,text=True,timeout=120)
                assert execution.returncode == 0, 'Frozen scorer recomputation failed'
                report = read(Path(directory)/'report.json')
            assert report['total'] == case['n_scored'] == 50
            assert report['total_correct'] == case['correct']
            assert abs(report['overall_accuracy'] - case['accuracy']) < 1e-12
            legal = sum(isinstance(p['prediction'],str) and p['prediction'] in LABELS[case['domain']] for p in predictions)
            assert legal == case['legal_label_count']
            result.update(independent_recompute_passed=True, legal_label_rate=legal/50,
                          contract_passed=legal/50 >= .95,
                          headroom_passed=.35 <= report['overall_accuracy'] <= .70 and legal/50 >= .95,
                          screening='saturated' if case['accuracy']>.75 else 'too_weak' if case['accuracy']<.30 else 'in_band' if .35<=case['accuracy']<=.70 else 'outside_admission_band')
            if case['domain'] == 'imo_grading':
                assert abs(report['normalized_mean_absolute_error'] - case['normalized_mae']) < 1e-12
        else:
            result['headroom_passed'] = False
        cases.append(result)
    expected = {(alias,domain) for alias in plan['solver_candidates'] for domain in LABELS}
    coverage = {(r['alias'],r['domain']) for r in cases} == expected and len(cases) == len(expected)
    qualified = [alias for alias in plan['solver_candidates'] if coverage and all(
        r['headroom_passed'] and r['independent_recompute_passed'] for r in cases if r['alias']==alias)]
    headroom_ok = 'solver_qwen' in qualified and any(a in qualified for a in ('solver_glm','solver_deepseek'))
    write('headroom.json', {'cases':cases,'qualified_aliases':qualified,'coverage_complete':coverage,
                           'acceptance_passed':headroom_ok,'seed':'S0_contract','official_records_preserved':True})
    with (RESULTS/'headroom_calibration.csv').open('w',newline='') as file:
        fields=['alias','model','domain','n_requested','n_completed','n_scored','correct','accuracy','legal_label_rate','normalized_mae','screening','headroom_passed']
        writer=csv.DictWriter(file,fieldnames=fields,extrasaction='ignore',lineterminator='\n')
        writer.writeheader();writer.writerows(cases)
    db=sqlite3.connect('file:'+str(ROOT/'work/probe/ledger.sqlite')+'?mode=ro',uri=True)
    assert db.execute('SELECT budget FROM settings').fetchone()[0] == 49000000
    events=[dict(request_id=r[0],state=r[1],reserved=r[2],used=r[3],**json.loads(r[4])) for r in db.execute('SELECT * FROM events ORDER BY rowid')]
    db.close()
    legacy_unknown=read(RESULTS/'historical_connection_audit.json')['historical_unknown_requests']
    assert {r['request_id'] for r in legacy_unknown} <= {r['request_id'] for r in events if r['state']!='settled'}
    for row in events:
        if row['state']=='settled':
            assert row['used']==row['usage']['total_tokens']==row['usage']['prompt_tokens']+row['usage']['completion_tokens']
    # Include real hard-cutoff measurements, whose IDs start with cutoff-.
    # They share this project ledger but are outside the comparison run tags.
    incremental=rev2_events(events)
    rev2_start=datetime.fromisoformat(incremental[0]['timestamp_utc'])
    def primary_component(row):
        if textbook_plan_path is None:
            return row['run_id'].startswith(plan['run_id'])
        return ((row['run_id'].startswith(plan['run_id']) and
                 not row['run_id'].startswith(plan['run_id']+'-I_textbook')) or
                row['run_id'].startswith(textbook_plan['run_id']+'-I_textbook'))
    primary=[r for r in incremental if primary_component(r)]
    totals={'global':usage(events),'rev2_incremental':usage(incremental),
            'primary_revalidation':usage(primary),
            'technical_diagnostics_and_probes':usage([r for r in incremental if not primary_component(r)]),
            'component_run_ids':{'calibration_and_five_generations':plan['run_id'],
                                 'textbook_two_generations':textbook_plan['run_id']},
            'rev2_window_started_utc':rev2_start.isoformat(),
            'rev2_cost_scope':'All append-only project-ledger rows reserved since the first Rev2 request, including real cutoff diagnostics',
            'hard_token_budget':49000000,
            'budget_ledger_reset':False,'legacy_unknown_reservations_preserved':True,
            'by_role':{role:usage([r for r in incremental if r['role']==role]) for role in ('coach_meta','solver_task','grader_eval')},
            'by_model':{model:usage([r for r in incremental if r.get('mapped_model')==model]) for model in set(plan['aliases'].values())}}
    assert totals['global']['charged_upper_bound'] <= 49000000
    write('token_summary.json',totals)
    fields=['request_id','timestamp_utc','run_id','stage','seed','role','original_model','routing_alias',
            'mapped_model','returned_model','thinking_enabled','thinking_policy','state',
            'request_sha256','normalized_request_sha256','prompt_tokens','cached_tokens',
            'output_tokens','reasoning_tokens','used','reserved','latency_ms','finish_reason']
    with (RESULTS/'request_ledger.csv').open('w',newline='') as file:
        writer=csv.DictWriter(file,fieldnames=fields,extrasaction='ignore',lineterminator='\n');writer.writeheader();writer.writerows(incremental)
    arms={}
    for key,folder,arm,generations in (('textbook','textbook_phase','I_textbook',2),('micro','evolution_phase','I_0',5)):
        phase_out = textbook_out if key=='textbook' else out
        phase_plan = textbook_plan if key=='textbook' else plan
        micro=phase_out/folder/'micro'
        rows=[json.loads(line) for line in (micro/'admission_manifest.jsonl').read_text().splitlines()] if (micro/'admission_manifest.jsonl').exists() else []
        assert [r['generation_id'] for r in rows] == list(range(1,len(rows)+1))
        if (micro/'initial_code').exists():
            for name,expected_hash in source_manifest['files_sha256'].items():
                assert digest(micro/'initial_code'/name)==expected_hash
        split_ids=read(micro/'split_ids.json') if (micro/'split_ids.json').exists() else {}
        if split_ids:
            assert all(len(ids)==len(set(ids))==5 for ids in split_ids.values())
            assert set(split_ids['train'])<=set(split_manifest['domains']['paper_review']['splits']['source_train']['ids'])
            assert set(split_ids['val'])<=set(split_manifest['domains']['paper_review']['splits']['source_val']['ids'])
        for path in (micro/'eval_history').rglob('*'):
            if path.is_file() and 'val' in path.name:
                assert path.name=='val_summary.json', 'Detailed validation data exposed to coach'
        for row in rows:
            assert row['coach_arm']==arm and row['parent_selection']=='score_child_prop' and row['edit_select_parent'] is False
            stage=micro/('generation_'+str(row['generation_id']))
            patch=stage/'model_patch.diff'
            parent=micro/'initial_code' if row['parent_id']=='initial' else micro/('generation_'+row['parent_id'])/'admitted_source'
            if row['effective_valid_diff']:
                assert all(editable(name,arm) for name in row['modified_files'])
                assert row['git_apply_check_passed'] and row['syntax_and_import_smoke_passed'] and not row['firewall_violation']
                assert patch.stat().st_size > 0
                # Never import or execute evolved actor source on the Mac.
                execution=subprocess.run(['git','-c','core.hooksPath=/dev/null','apply','--check',str(patch.resolve())],cwd=parent,capture_output=True,text=True,timeout=30)
                assert execution.returncode==0, 'Patch does not apply to recorded parent'
                if row['valid_parent']:
                    recomputed={}
                    for split,field in (('train','full_train_score'),('val','validation_score')):
                        case=phase_out/folder/('micro-gen'+str(row['generation_id'])+'-'+split)
                        predictions=read(case/'solver/predictions.json')
                        assert {p['id'] for p in predictions}==set(split_ids[split])
                        assert len(predictions)==5 and all(p['status']=='completed' for p in predictions)
                        with tempfile.TemporaryDirectory(prefix='rev2-micro-score-') as directory:
                            shutil.copyfile(case/'grading/predictions.csv',Path(directory)/'predictions.csv')
                            execution=subprocess.run([str(ROOT/'.venv/bin/python'),'-m','domains.report','--domain','paper_review','--dname',directory],cwd=bundle/'evaluator',capture_output=True,text=True,timeout=120)
                            assert execution.returncode==0
                            scored=read(Path(directory)/'report.json')
                        assert scored['total']==5 and abs(scored['overall_accuracy']-row[field])<1e-12
                        recomputed[split]=scored['overall_accuracy']
                    row['independent_recomputed_scores']=recomputed
            ended=datetime.fromisoformat(row['ended_utc']).timestamp()
            prefix=phase_plan['run_id']+'-'+arm
            costs=[r for r in incremental if r['run_id'].startswith(prefix) and datetime.fromisoformat(r['timestamp_utc']).timestamp()<=ended]
            row['authoritative_cumulative_usage']=usage(costs)
            row['cumulative_tokens']=row['authoritative_cumulative_usage']['confirmed_total_tokens']
            row['cache_hit_rate']=row['authoritative_cumulative_usage']['cache_hit_rate']
            row['token_reconciliation']='reconciled_against_unchanged_global_ledger_with_unknown_reservations_retained'
            row['model_patch_sha256']=digest(patch)
        valid=[r for r in rows if r['effective_valid_diff']]
        ok=(len(rows)==generations and len(valid)/generations>=.8 and all(r['valid_parent'] and r['full_train_score']>0 and r['validation_score']>0 for r in valid))
        if arm=='I_textbook':
            ok=ok and all(not r['meta_agent_modified'] and set(r['modified_files'])<={'task_agent.py'} for r in rows)
        arms[key]={'coach_arm':arm,'requested_generations':generations,'attempted_generations':len(rows),
                   'valid_diff_count':len(valid),'valid_diff_rate':len(valid)/generations,'acceptance_passed':ok,'admissions':rows,
                   'source_run_id':phase_plan['run_id']}
        if key=='textbook' and prior_textbook is not None:
            arms[key]['prior_infrastructure_diagnostic']={
                'source_run_id':plan['run_id'],'archive_sha256':receipt['archive_sha256'],
                'attempted_generations':prior_textbook['generations'],
                'valid_diff_count':prior_textbook['valid_diff_count'],
                'admissions':prior_textbook['admissions'],
                'reason':'Evolved parent ID 1 was looked up as directory 1 instead of gen1; failed before any generation-2 model call'}
            attempts=generations+prior_textbook['generations']
            arms[key]['including_technical_diagnostic']={'attempted_generations':attempts,
                'valid_diff_count':len(valid)+prior_textbook['valid_diff_count'],
                'valid_diff_rate':(len(valid)+prior_textbook['valid_diff_count'])/attempts}
        write(key+'_smoke.json',arms[key])
        (RESULTS/(key+'_admission_manifest.jsonl')).write_text(''.join(json.dumps(row)+'\n' for row in rows))
    setup={r['label']:r for r in raw['setup']['records']}
    line=next(line for line in setup['container_firewall']['stdout_tail'].splitlines() if line.startswith('STAGE1A_FIREWALL '))
    firewall=json.loads(line[len('STAGE1A_FIREWALL '):])
    firewall_ok=firewall['container_negative_tests_passed'] and not firewall['post_guard']['accepted'] and firewall['post_guard']['restored']
    write('firewall.json',{**firewall,'acceptance_passed':bool(firewall_ok),'revision':'Stage1A-Rev2'})
    tests=read(RESULTS/'local_tests.json')
    for name,expected_hash in tests['source_sha256'].items():
        assert digest(ROOT/name)==expected_hash, 'Tests stale for '+name
    cutoff=read(RESULTS/'hard_cutoff.json')
    for name,expected_hash in cutoff['source_sha256'].items():
        assert digest(ROOT/name)==expected_hash
    gates={'contract_headroom':headroom_ok,'five_generation_micro':arms['micro']['acceptance_passed'],
           'textbook_two_generation_and_constraints':arms['textbook']['acceptance_passed'],
           'rev2_zero_unknown_usage':totals['rev2_incremental']['unknown_requests']==0,
           'firewall':bool(firewall_ok),'local_automated_tests':tests['passed'] and tests['failures']==tests['errors']==0,
           'real_hard_cutoff':cutoff['acceptance_passed'] and cutoff['retries_after_exhaustion']==0}
    report={'stage':'1A','revision':'Stage1A-Rev2','task_id':read(plan_path.parent/'task.json')['task_id'],
            'archive_sha256':receipt['archive_sha256'],'worker_exit_code':receipt['exit_code'],
            'gates':gates,'acceptance_passed':receipt['exit_code']==0 and all(gates.values()),
            'stage1b_authorized':False,'stage1b_started':False,'model_map_frozen':False}
    report['resource_profile']=plan.get('resource_profile')
    if textbook_plan_path is not None:
        report['textbook_recheck']={'task_id':read(textbook_plan_path.parent/'task.json')['task_id'],
            'run_id':textbook_plan['run_id'],'archive_sha256':textbook_receipt['archive_sha256'],
            'worker_exit_code':textbook_receipt['exit_code'],'five_generation_results_rerun':False}
        report['acceptance_passed']=report['acceptance_passed'] and textbook_receipt['exit_code']==0
    if report['acceptance_passed']:
        cross=next(a for a in ('solver_glm','solver_deepseek') if a in qualified)
        write('model_map.json',{'status':'Stage1A-Rev2 calibrated frozen','stage':'1A',
            'aliases':{'solver_qwen':plan['aliases']['solver_qwen'],'solver_cross':plan['aliases'][cross],
                       'coach_qwen':plan['aliases']['coach_qwen']},'model_policy':plan['model_policy'],
            'seed_source_collection_sha256':source_manifest['source_collection_sha256'],
            'calibration_run_id':plan['run_id'],'headroom_interval':[.35,.70], 'legal_label_minimum':.95})
        shutil.copyfile(RESULTS/'model_map.json',ROOT/'infra/proxy/model_map.json')
        report['model_map_frozen']=True
    write('acceptance.json',report)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--textbook-plan',type=Path)
    args=parser.parse_args()
    print(json.dumps(audit(args.plan,args.textbook_plan),indent=2))
