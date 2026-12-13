"""Storage-only comparison of verified native provider records and histories."""
from pathlib import Path
import hashlib
import json
ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev5';PUBLIC=ROOT/'results/round2_verse/phase2b_rev5'
def main():
    run=WORK/'verse-phase2b-rev5-probes-20261213-v1';meta=run/'verified_metadata';index=json.loads((run/'verified_archive_member_sha256.json').read_text());proof=json.loads((run/'cli_verified_receipt.json').read_text());assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    records=[]
    for path in sorted((meta/'provider-responses').glob('*.json')):
        raw=path.read_bytes();assert index['output/provider-responses/'+path.name]=={'type':'file','sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)};records.append(json.loads(raw))
    native={};function_calls=0
    for record in records:
        for call in record['response']['choices'][0]['message'].get('tool_calls',[]):
            assert call['id'] not in native;native[call['id']]=(call,record['response']['choices'][0]['message']);function_calls+=1
    history_count=0;reasoning_count=0;tool_results=0;definitions=0;tools_requests=0
    for record in records:
        request=record['request'];assert request['enable_thinking'] is True and request['temperature']==0 and 'tool_stream' not in request
        response=record['response'];assert response['_transport']['upstream_stream'] is True and response['_transport']['include_usage'] is True
        assert record['automatic_retries']==record['fallbacks']==0 and response['choices'][0]['finish_reason'] in ('stop','tool_calls')
        if request.get('tools'):
            tools_requests+=1;assert request['tool_choice'] in ('auto','none')
            for tool in request['tools']:assert set(tool)=={'type','function'} and tool['type']=='function' and set(tool['function'])=={'name','description','parameters'};definitions+=1
        assert all('VERSE_PLAIN_TOOL_CONTRACT' not in m.get('content','') for m in request['messages'] if m['role']=='system')
        pending=[]
        for message in request['messages']:
            if message['role']=='tool':assert pending and message['tool_call_id']==pending.pop(0);tool_results+=1
            else:
                assert not pending
                if message['role']=='assistant':
                    for call in message.get('tool_calls',[]):
                        original,original_message=native[call['id']];assert call['function']['name']==original['function']['name'];assert json.loads(call['function']['arguments'])==json.loads(original['function']['arguments']);history_count+=1;pending.append(call['id'])
                        assert ('reasoning_content' in message)==('reasoning_content' in original_message)
                        if 'reasoning_content' in original_message:assert message['reasoning_content']==original_message['reasoning_content'];reasoning_count+=1
        assert not pending
    result={'schema':'verse-phase2b-rev5-native-flight-audit/v1','status':'passed','scope':'Actual native framing/history fidelity only; not a model semantic-fidelity acceptance','requests_verified':len(records),'native_tools_requests':tools_requests,'function_definitions_verified':definitions,'native_function_responses':function_calls,'assistant_history_function_entries':history_count,'exact_reasoning_history_entries':reasoning_count,'paired_tool_result_history_entries':tool_results,'content_fallback_used':False,'string_second_unescape_used':False,'primary_tool_stream_fields_sent':0,'all_streaming_with_usage':True,'automatic_retries':0,'model_fallbacks':0,'worker_archive_sha256':proof['sha256'],'postmortem_model_calls':0}
    (PUBLIC/'native_flight_audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
if __name__=='__main__':main()
