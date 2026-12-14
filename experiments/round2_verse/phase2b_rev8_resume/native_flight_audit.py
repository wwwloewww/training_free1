"""Read-only native-frame/history audit of whole-CLI/member-verified records."""
from pathlib import Path
import hashlib,json
ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'
def main():
    raise PermissionError("Rev8 uses accepted full Gate1 carry only; use finalize_carry, never mutate or recreate old probe evidence")
    run=WORK/'verse-phase2b-rev8-resume-probes-20261214-v1';meta=run/'verified_metadata'
    if not (run/'cli_verified_receipt.json').exists():
        result={'status':'not_run','reason':'No verified Rev7 provider archive','postmortem_model_calls':0}
    else:
        index=json.loads((run/'verified_archive_member_sha256.json').read_text());proof=json.loads((run/'cli_verified_receipt.json').read_text());assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
        def read(name):
            raw=(meta/name).read_bytes();assert index['output/'+name]=={'type':'file','sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)};return json.loads(raw)
        records=[read('provider-responses/'+p.name) for p in sorted((meta/'provider-responses').glob('*.json'))]
        aggregate=read('provider_probes.private.json') if (meta/'provider_probes.private.json').exists() else {'models':[]}
        pins={r['model']:r.get('response_model_id') for r in aggregate['models'] if r.get('model')};native={};errors=[];function_responses=0
        for i,record in enumerate(records):
            response=record.get('response')
            if not response:continue
            try:
                message=response['choices'][0]['message'];seen=set()
                for call in message.get('tool_calls',[]):
                    assert call['id'] and call['id'] not in seen and call['type']=='function';seen.add(call['id']);json.loads(call['function']['arguments'])
                    native.setdefault((record['model'],call['id']),[]).append((call,message));function_responses+=1
            except (AssertionError,KeyError,TypeError,ValueError) as error:errors.append({'record':i,'model':record['model'],'phase':'response_native_fields','error_type':type(error).__name__})
        histories=0;reasoning=0;results=0;definitions=0;tools_requests=0;glm_stream=0;response_streams=0;identity_faults=0
        for i,record in enumerate(records):
            try:
                request=record['request'];assert request['enable_thinking'] is True and request['temperature']==0
                if request['model'].lower()=='glm-5' and request.get('tools'):assert request['tool_stream'] is True;glm_stream+=1
                else:assert 'tool_stream' not in request
                assert record['automatic_retries']==record['fallbacks']==0
                response=record.get('response')
                if response:
                    assert response['_transport']['upstream_stream'] is True and response['_transport']['include_usage'] is True;response_streams+=1
                    if response.get('model')!=pins.get(record['model']) or record.get('model_identity_mismatch'):identity_faults+=1
                if request.get('tools'):
                    tools_requests+=1;assert request['tool_choice'] in ('auto','none')
                    for tool in request['tools']:assert set(tool)=={'type','function'} and tool['type']=='function' and set(tool['function'])=={'name','description','parameters'};definitions+=1
                assert all('VERSE_PLAIN_TOOL_CONTRACT' not in (m.get('content') or '') for m in request['messages'] if m['role']=='system')
                pending=[]
                for message in request['messages']:
                    if message['role']=='tool':assert pending and message['tool_call_id']==pending.pop(0);results+=1
                    else:
                        assert not pending
                        if message['role']=='assistant':
                            for call in message.get('tool_calls',[]):
                                candidates=native.get((record['model'],call['id']),[]);matched=[]
                                for original,original_message in candidates:
                                    if call['function']['name']==original['function']['name'] and json.loads(call['function']['arguments'])==json.loads(original['function']['arguments']) and ('reasoning_content' in message)==('reasoning_content' in original_message) and message.get('reasoning_content')==original_message.get('reasoning_content'):matched.append(original_message)
                                assert matched;histories+=1;pending.append(call['id'])
                                if 'reasoning_content' in matched[0]:reasoning+=1
                assert not pending
            except (AssertionError,KeyError,TypeError,ValueError) as error:errors.append({'record':i,'model':record.get('model'),'phase':'request_frame_or_history','error_type':type(error).__name__})
        ledger=read('ledger_export.json') if (meta/'ledger_export.json').exists() else {'events':[]};new_calls=max(0,len(ledger['events'])-885);complete=len(records)==new_calls
        missing=sum(not r.get('response') for r in records)
        result={'schema':'verse-phase2b-rev8-resume-native-flight-audit/v1','status':'passed' if not errors and not missing and not identity_faults and complete else 'provider_failures_or_incomplete_observations','scope':'Native framing/history observations; does not override executor semantic gates','requests_verified':len(records),'ledger_new_calls':new_calls,'request_records_complete':complete,'responses_observed':len(records)-missing,'provider_responses_missing':missing,'native_tools_requests':tools_requests,'function_definitions_verified':definitions,'native_function_responses':function_responses,'assistant_history_function_entries':histories,'exact_reasoning_history_entries':reasoning,'paired_tool_result_history_entries':results,'GLM_tool_stream_requests':glm_stream,'observed_streaming_responses_with_usage':response_streams,'model_identity_faults':identity_faults,'frame_or_history_errors':errors,'content_fallback_used':False,'string_second_unescape_used':False,'automatic_retries':0,'model_fallbacks':0,'worker_archive_sha256':proof['sha256'],'postmortem_model_calls':0}
    result.update(audited_substage='2B-1',audited_run_id=run.name,
        benchmark_task_transcripts_loaded_on_Mac=False,
        later_workload_protocol_evidence='frozen broker/codec validation and worker identity checks; this synthetic probe audit does not claim to audit benchmark transcript bytes')
    if result.get('requests_verified')==0 and result.get('status')=='passed':result['status']='not_run_no_new_model_requests'
    old=ROOT/'results/round2_verse/phase2b_rev6/native_flight_audit.json'
    if old.exists():
        previous=json.loads(old.read_text());result['carried_native_evidence']={'source_commit':'eeab775c88f4d69906ea7058554dd1712c4886eb','source_work_archive_sha256':previous['worker_archive_sha256'],'prior_all_models_report_status':previous['status'],'prior_frame_or_history_errors':len(previous['frame_or_history_errors']),'prior_model_identity_faults':previous['model_identity_faults'],'E1_and_optional_results_carried_only_after_five_SHA_gate':True,'prior_coach_HTTP429_is_historical_not_new_failure':True,'new_model_calls':0}
    (PUBLIC/'native_flight_audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({k:v for k,v in result.items() if k!='frame_or_history_errors'}))
if __name__=='__main__':main()
