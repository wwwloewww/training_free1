"""Read-only native synthetic-argument diagnosis. Never repairs or regrades."""
from pathlib import Path
import hashlib
import json
ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'

def main():
    raise PermissionError("Rev8 uses accepted full Gate1 carry only; use finalize_carry, never mutate or recreate old probe evidence")
    run=WORK/'verse-phase2b-rev8-resume-probes-20261214-v1';meta=run/'verified_metadata'
    if not (run/'cli_verified_receipt.json').exists():
        result={'status':'not_run','reason':'No CLI-verified native probe archive','new_model_calls':0,'response_repairs':0}
    else:
        index=json.loads((run/'verified_archive_member_sha256.json').read_text())
        def read(name):
            raw=(meta/name).read_bytes();assert index['output/'+name]=={'type':'file','sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)};return json.loads(raw)
        evidence={}
        for path in (meta/'provider-responses').glob('*.json'):
            record=read('provider-responses/'+path.name);identity=(record.get('response') or {}).get('id')
            if identity:evidence[identity]={'record':record,'member':'output/provider-responses/'+path.name,'sha256':index['output/provider-responses/'+path.name]['sha256']}
        aggregate=read('provider_probes.private.json') if (meta/'provider_probes.private.json').exists() else {'models':[]};models=[]
        for i,row in enumerate(aggregate['models']):
            folder=row.get('folder')
            name=(folder or ('model-'+str(i)))+'/result/probe_summary.json'
            if not (meta/name).exists():models.append({'model':row.get('model'),'candidate':row.get('candidate'),'declared_target':row.get('declared_target'),'status':row.get('status','no_probe_report'),'calls':row.get('calls',0)});continue
            summary=read(name);trace=read(folder+'/result/probe_result.json');bytag={e['tag']:e for e in trace['events']};failures=[]
            observations=[('standard',d) for d in summary.get('dialogs',[])]
            if summary.get('stress_dialog'):observations.append(('long_stress',summary['stress_dialog']))
            for suite,dialog in observations:
                if dialog['passed']:continue
                case=dialog['case'];turn=dialog['attempted_turns']-1;tag=dialog['channel']+'-'+str(turn);event=bytag.get(tag,{})
                failure={'suite':suite,'case':case,'turn_index':turn,'error_type':dialog.get('error_type'),'error_message':dialog.get('error_message'),'decode_valid':event.get('decode_valid'),'request_id':event.get('request_id'),'request_sha256':event.get('request_sha256'),'original_grade_unchanged':True}
                messages=dialog.get('messages',[])
                if event.get('decode_valid') and messages and messages[-1]['role']=='assistant':
                    calls=[b for b in messages[-1]['content'] if b['type']=='tool_use'];previous=messages[-2]['content']
                    requested=json.loads(previous[0]['content'])['next_instruction'] if isinstance(previous,list) and previous and previous[0].get('type')=='tool_result' else json.loads(previous)['next_instruction']
                    failure.update(expected_next_instruction=requested,observed_calls=calls)
                    differences=[]
                    def compare(a,b,path):
                        if type(a) is type(b) and isinstance(a,dict) and set(a)==set(b):
                            for k in sorted(a):compare(a[k],b[k],path+[k])
                        elif type(a) is type(b) and isinstance(a,list) and len(a)==len(b):
                            for j,(x,y) in enumerate(zip(a,b)):compare(x,y,path+[j])
                        elif type(a) is not type(b) or a!=b:differences.append({'path':path,'expected':a,'observed':b})
                    if requested is not None and len(calls)==1 and calls[0]['name']==requested[0]:compare(requested[1],calls[0]['input'],[])
                    for difference in differences:
                        expected=difference['expected'];observed=difference['observed']
                        if isinstance(expected,str) and isinstance(observed,str):
                            difference.update(expected_UTF8_SHA256=hashlib.sha256(expected.encode()).hexdigest(),observed_UTF8_SHA256=hashlib.sha256(observed.encode()).hexdigest(),expected_characters=len(expected),observed_characters=len(observed),only_terminal_LF_missing=expected.endswith('\n') and expected[:-1]==observed)
                    failure['exact_differences']=differences
                    raw=evidence.get(event.get('request_id'))
                    if raw:
                        provider_calls=raw['record']['response']['choices'][0]['message'].get('tool_calls',[])
                        assert len(provider_calls)==len(calls)
                        for actual,native in zip(calls,provider_calls):assert actual['input']==json.loads(native['function']['arguments']) and actual['id']==native['id']
                        failure.update(native_response_member=raw['member'],native_response_member_sha256=raw['sha256'],decoded_values_equal_original_native_arguments=True)

                failures.append(failure)
            models.append({'model':row['model'],'candidate':row.get('candidate'),'standard_dialogs':len(summary.get('dialogs',[])),'closed_loop_rate':summary.get('closed_loop_rate'),'failed_standard_dialogs':[f for f in failures if f['suite']=='standard'],'failed_stress_dialogs':[f for f in failures if f['suite']=='long_stress'],'single_step_decode_valid_rate':summary.get('single_step_decode_valid_rate'),'arguments_exact_steps':sum(len(d.get('steps',[])) for d in summary.get('dialogs',[]))})
        result={'schema':'verse-phase2b-rev8-resume-argument-fidelity/v1','status':'measured','protocol':'VERSE_NATIVE_OPENAI_TOOLS_V1','models':models,'benchmark_task_or_answer_content_included':False,'second_unescape_performed':False,'response_repairs':0,'original_grades_unchanged':True,'new_model_calls':0,'root_cause_counts':{'standard_terminal_LF_omissions':sum(all(x.get('only_terminal_LF_missing') for x in f.get('exact_differences',[])) and bool(f.get('exact_differences')) for m in models for f in m.get('failed_standard_dialogs',[])),'stress_terminal_LF_omissions':sum(all(x.get('only_terminal_LF_missing') for x in f.get('exact_differences',[])) and bool(f.get('exact_differences')) for m in models for f in m.get('failed_stress_dialogs',[]))},'archive_sha256':json.loads((run/'cli_verified_receipt.json').read_text())['sha256']}
    old_path=ROOT/'results/round2_verse/phase2b_rev6/argument_fidelity_diagnostic.json'
    if old_path.exists():
        old=json.loads(old_path.read_text());carried={'qwen3.7-plus-2026-05-26','deepseek-v4-pro','glm-5','MiniMax-M2.5'}
        result['carried_Rev6_diagnostics']={'source_commit':'eeab775c88f4d69906ea7058554dd1712c4886eb','source_work_archive_sha256':'064228bff7acfa55bb34ead6ac5b78c0c8a986ec437582d1efa512eace619841','new_model_calls':0,'models':[m for m in old.get('models',[]) if m.get('model') in carried],'historical_results_not_counted_as_new_observations':True}
    (PUBLIC/'argument_fidelity_diagnostic.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({'argument_fidelity_report_written':True,'new_model_calls':0}))
if __name__=='__main__':main()
