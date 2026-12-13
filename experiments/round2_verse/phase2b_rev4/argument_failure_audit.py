"""Postmortem comparison of frozen synthetic arguments; never repairs responses."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev4';PUBLIC=ROOT/'results/round2_verse/phase2b_rev4'


def main():
    run=WORK/'verse-phase2b-rev4-probes-20261213-v1';meta=run/'verified_metadata';index=json.loads((run/'verified_archive_member_sha256.json').read_text())
    def read(name):
        raw=(meta/name).read_bytes();assert index['output/'+name]=={'type':'file','sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)};return json.loads(raw)
    summary=read('model-1/result/probe_summary.json');assert len(summary['dialogs'])==20 and summary['closed_loop_rate']==.75
    evidence={}
    for p in (meta/'provider-responses').glob('*.json'):
        r=read('provider-responses/'+p.name);response=r.get('response') or {}
        if response.get('id'):evidence[response['id']]={'member':'output/provider-responses/'+p.name,'sha256':index['output/provider-responses/'+p.name]['sha256']}
    trace=read('model-1/result/probe_result.json');by_tag={e['tag']:e for e in trace['events']};findings=[]
    for dialog in summary['dialogs']:
        if dialog['passed']:continue
        turn=dialog['attempted_turns']-1;case=dialog['case'];tag='dialog-'+str(case)+'-'+str(turn)
        record=by_tag[tag];assert record['decode_valid'] is True
        calls=[x for x in dialog['messages'][-1]['content'] if x['type']=='tool_use'];assert len(calls)==1
        last=dialog['messages'][-2]['content'];assert len(last)==1 and last[0]['type']=='tool_result'
        # Parse the actual frozen environment instruction as analysis only.
        requested=json.loads(last[0]['content'])['next_instruction'];assert calls[0]['name']==requested[0]
        expected=requested[1];actual=calls[0]['input'];differences=[]
        def compare(a,b,path):
            if isinstance(a,dict) and isinstance(b,dict) and set(a)==set(b):
                for k in sorted(a):compare(a[k],b[k],path+[k])
            elif isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
                for i,(x,y) in enumerate(zip(a,b)):compare(x,y,path+[i])
            elif a!=b:
                decoded=None
                if isinstance(b,str):
                    try:decoded=json.loads('"'+b+'"')
                    except ValueError:pass
                differences.append({'path':path,'expected':a,'observed':b,'one_extra_JSON_unescape_matches_expected':decoded==a,
                    'unescape_performed_only_for_forensics':True,'response_was_not_repaired_or_regraded':True})
        compare(expected,actual,[]);assert len(differences)==1 and differences[0]['one_extra_JSON_unescape_matches_expected']
        findings.append({'case':case,'turn_index':turn,'tool':calls[0]['name'],'request_id':record['request_id'],
            'response_evidence':evidence[record['request_id']],'exact_differences':differences})
    assert len(findings)==5
    result={'schema':'verse-phase2b-rev4-argument-fidelity-audit/v1','status':'failed_original_gate_unchanged','model':'qwen3.6-plus-2026-04-02',
        'standard_closed_dialogs':15,'standard_dialogs':20,'standard_closed_loop_rate':.75,'required_minimum_closed_dialogs':19,
        'all_provider_responses_decode_valid':True,'top_level_V2_envelope_or_JSON_Schema_failures':0,
        'argument_fidelity_failures':5,'source_diff_overescaping_cases':3,'nested_note_overescaping_cases':2,
        'failure_mechanism':'String values retained an extra JSON escaping layer: literal backslash-n/escaped quotes or Unicode escape sequences instead of required decoded values.',
        'synthetic_case_details':findings,'benchmark_task_or_answer_content_included':False,
        'model_prompts_decoder_or_probe_targets_changed_after_failure':False,'provider_retries':0,'response_repairs':0,'new_model_calls':0,
        'native_OpenAI_tools_protocol_started':False}
    (PUBLIC/'argument_fidelity_diagnostic.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    p=PUBLIC/'phase2b_acceptance.json';acceptance=json.loads(p.read_text());acceptance.update(failed_gate='2B-1',overall_acceptance_passed=False,
       root_cause='qwen3.6-plus over-escaped five synthetic tool argument strings; JSON/V2/schema decode remained valid',stop_loss_honored=True,
       later_stages_started=False,native_OpenAI_tools_protocol_started=False);p.write_text(json.dumps(acceptance,indent=2)+'\n')
    print(json.dumps({'failed_standard_dialogs':5,'diff_string_overescaping':3,'nested_note_overescaping':2,'decode_failures':0,'response_repairs':0,'new_model_calls':0}))


if __name__=='__main__':main()
