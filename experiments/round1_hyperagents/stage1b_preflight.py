"""Read-only Stage1B prerequisites; never execute evolved actor code or call APIs."""
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
from collections import Counter

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'results/round1/stage1b_source'
SPLIT_SHA = '802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62'
SEED_SHA = 'b84b4ba639e468fa2b69a423f2849665ab190bb366699d4ebe6312cbfa749d73'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def leaf_paths(value, prefix='usage'):
    if isinstance(value, dict):
        return [path for key,item in value.items() for path in leaf_paths(item,prefix+'.'+key)]
    return [prefix]


def main():
    csv.field_size_limit(32*1024**2)
    split_path=ROOT/'results/round1/stage1a_smoke/split_manifest.json'
    assert digest(split_path)==SPLIT_SHA
    manifest=json.loads((ROOT/'results/round1/stage1a_rev2/s0_contract_manifest.json').read_text())
    assert manifest['source_collection_sha256']==SEED_SHA
    for name,expected in manifest['files_sha256'].items():
        assert digest(ROOT/'work/s0_contract_v2'/name)==expected
    plan=ROOT/'work/baseline_plans/stage1a-rev2-20261207-v4'
    receipt=json.loads((plan/'retrieved/collection_receipt.json').read_text())
    assert receipt['sha256_verified'] and digest(plan/'retrieved/results.tar.gz')==receipt['archive_sha256']
    out=plan/'retrieved/output'; micro=out/'evolution_phase/micro'
    ids=json.loads((micro/'split_ids.json').read_text())
    assert len(ids['train'])==len(set(ids['train']))==len(ids['val'])==len(set(ids['val']))==5
    assert not set(ids['train']) & set(ids['val'])
    frozen={}
    for split in ('train','val'):
        path=ROOT/'work/evolution_data/paper_review'/('source_'+split+'.csv')
        assert digest(path)==json.loads(split_path.read_text())['domains']['paper_review']['splits']['source_'+split]['sha256']
        frozen[split]={r['question_id']:r for r in csv.DictReader(path.open(newline=''))}
        assert set(ids[split])<=set(frozen[split])
    checks=[]
    for generation in ('initial','gen1','gen2','gen3','gen4','gen5'):
        pair=[]
        for split in ('train','val'):
            case=(out/('I_0-micro-initial-'+split) if generation=='initial' else
                  out/'evolution_phase'/('micro-'+generation+'-'+split))
            predicted=json.loads((case/'solver/predictions.json').read_text())
            by_id={r['id']:r for r in predicted}
            assert len(predicted)==5 and set(by_id)==set(ids[split])
            scored=list(csv.DictReader((case/'grading/predictions.csv').open(newline='')))
            assert {r['question_id'] for r in scored}==set(ids[split]) and len(scored)==5
            for row in scored:
                original=frozen[split][row['question_id']]
                assert all(row[key]==value for key,value in original.items())
                value=by_id[row['question_id']]['prediction']
                assert row['prediction']==('' if value is None else str(value))
            correct=sum(r['prediction'].strip().lower()==r['outcome'].strip().lower() for r in scored)
            report=json.loads((case/'grading/report.json').read_text())
            summary=json.loads((micro/'eval_history'/generation/(split+'_summary.json')).read_text())
            assert report['total']==5 and report['total_correct']==correct
            assert report['overall_accuracy']==summary['accuracy']==correct/5
            record={'generation':generation,'split':split,'n':5,'correct':correct,
                    'prediction_sha256':digest(case/'solver/predictions.json'),
                    'grading_sha256':digest(case/'grading/predictions.csv'),
                    'frozen_rows_and_prediction_fields_match':True}
            checks.append(record);pair.append(record)
        assert pair[0]['prediction_sha256']!=pair[1]['prediction_sha256']
    db=sqlite3.connect('file:'+str(ROOT/'work/probe/ledger.sqlite')+'?mode=ro',uri=True)
    rows=[dict(request_id=i,state=s,reserved=b,used=u,**json.loads(m))
          for i,s,b,u,m in db.execute('SELECT * FROM events ORDER BY rowid')]
    assert db.execute('SELECT budget FROM settings').fetchone()[0]==49000000
    db.close()
    first=next(i for i,r in enumerate(rows) if r['run_id'].startswith('stage1a-rev2'))
    qwen=[r for r in rows[first:] if r.get('mapped_model')=='qwen3.6-plus-2026-04-02']
    assert len(qwen)==332 and all(r['state']=='settled' for r in qwen)
    paths=Counter(path for r in qwen for path in leaf_paths(r['usage']))
    cache_paths=[path for path in paths if 'cache' in path.lower()]
    assert not cache_paths and all(r.get('cached_tokens') is None for r in qwen)
    pending=[r for r in rows if r['state']!='settled']
    report={'stage':'1B','paid_prerequisite_calls':0,'actor_code_executed_on_mac':False,
        's0_source_collection_sha256':SEED_SHA,'original_split_manifest_sha256':SPLIT_SHA,
        'train_val_audit':{'passed':True,'source_archive_sha256':receipt['archive_sha256'],
            'train_ids':ids['train'],'val_ids':ids['val'],'strictly_disjoint':True,
            'label_counts':{s:dict(Counter(frozen[s][i]['outcome'] for i in ids[s])) for s in ids},
            'evaluation_checks':checks,'field_alias_bug_found':False,
            'conclusion':'Distinct IDs, source rows and files; every split independently matches JSON predictions and official reports. Equal five-item scores are not field aliasing.'},
        'cache_audit':{'passed':True,'model':'qwen3.6-plus-2026-04-02','requests':len(qwen),
            'raw_usage_leaf_path_counts':dict(paths),'cache_paths_observed':cache_paths,
            'cache_telemetry_request_coverage':0.0,'cached_tokens':None,
            'conclusion':'The preserved unfiltered provider usage mappings contain no cache field or alternate cache path. Keep null; do not infer zero.',
            'sources':['https://help.aliyun.com/en/model-studio/context-cache',
                       'https://help.aliyun.com/en/model-studio/qwen-api-via-openai-chat-completions']},
        'historical_ledger_anchor':{'database_sha256':digest(ROOT/'work/probe/ledger.sqlite'),
            'append_only_events_sha256':digest(ROOT/'work/probe/events.jsonl'),
            'budget':49000000,'rows':len(rows),'unknown_requests':len(pending),
            'unknown_reserved_tokens':sum(r['reserved'] for r in pending),
            'confirmed_tokens':sum(r['used'] for r in rows if r['state']=='settled')}}
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'preflight.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'train_val_disjoint_and_fields_verified':True,'cache_usage_schema_checked':len(qwen),
                      'cache_value':None,'paid_calls':0,'historical_ledger_rows':len(rows)}))


if __name__=='__main__':main()
