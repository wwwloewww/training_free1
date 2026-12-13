"""Synthetic-only, offline probe client. No model key, tasks or grader mount."""
from pathlib import Path
import concurrent.futures
import json
import os
import sys
import threading
import time
from frontend_bridge import start
from .codec import ALIASES,request_messages
from .pid_isolation import private_identity


def run():
    assert sys.platform=='linux' and os.getuid()==10001
    plan=json.loads(Path('/input/probe.json').read_text());role=plan['role']
    identity={'uid':os.getuid(),'pid':os.getpid(),'pid_namespace':os.readlink('/proc/self/ns/pid'),
              'visible_pids':sorted(int(x.name) for x in Path('/proc').iterdir() if x.name.isdigit())}
    private_identity(identity,plan['host_pid_namespace'])
    for name in ('/domains','/tests','/grader','/vault','/output/imo-inputs','/imo_sealed_test'):
        if Path(name).exists():raise PermissionError('Private path in synthetic probe container')
    server,thread=start('/broker/role.sock');os.environ['VERSE_BROKER_BASE']='http://127.0.0.1:'+str(server.server_address[1])+'/v1'
    out=Path('/output');events=[];stop=threading.Event();lock=threading.Lock()
    def save():
        with lock:(out/'probe_result.json').write_text(json.dumps({'model':plan['model'],'identity':identity,'events':events},indent=2)+'\n')
    def call(body,tag):
        if stop.is_set():raise RuntimeError('Probe stopped: no further calls')
        began=time.monotonic();record={'tag':tag,'requested_max_tokens':body['max_tokens']}
        try:
            reply=request_messages(ALIASES[role],body);record.update(passed=True,reply=reply,latency_seconds=time.monotonic()-began)
            return reply,record
        except BaseException as error:
            record.update(passed=False,error_type=type(error).__name__,latency_seconds=time.monotonic()-began)
            stop.set();raise
        finally:
            with lock:events.append(record)
            save()
    try:
        stairs=[]
        # Frozen synthetic copy targets: large complete replies expose silent
        # 4K/16K clamping while leaving headroom below the requested 32K cap.
        for maximum,lines in ((4096,96),(16384,600),(32768,2000)):
            target='\n'.join(str(i).zfill(4)+' alpha bravo charlie delta echo foxtrot golf hotel' for i in range(1,lines+1))
            response,record=call({'system':'Copy the supplied synthetic text exactly, without fences, omissions, commentary or repeated sections.',
                'messages':[{'role':'user','content':target}],'max_tokens':maximum,'temperature':0,'thinking':{'type':'enabled'}},'boundary-'+str(maximum))
            text=''.join(x['text'] for x in response['content'] if x['type']=='text')
            match=text.strip()==target.strip();usage=response['broker_usage'];reasoning=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens')
            measured=usage['completion_tokens']-reasoning if type(reasoning) is int else usage['completion_tokens']
            minimum={4096:1,16384:4097,32768:16385}[maximum]
            long_enough=measured>=minimum and len(text.splitlines())>=int(0.9*lines)
            record.update(exact_copy_complete=match,copy_fidelity_is_diagnostic_only=True,expected_lines=lines,returned_lines=len(text.splitlines()),returned_characters=len(text),long_output_verified=long_enough)
            stairs.append({'max_tokens':maximum,'passed':long_enough,'exact_copy_complete':match,'returned_lines':len(text.splitlines()),'measured_tokens':measured,'measurement_basis':'answer_excluding_reported_reasoning' if type(reasoning) is int else 'full_measured_completion_reasoning_component_unavailable','usage':usage,'latency_seconds':record['latency_seconds']})
            save()
            if not long_enough:stop.set();raise RuntimeError('Nontruncated long-output staircase did not reach declared threshold; no repeat')
        nested={'type':'object','properties':{'label':{'type':'string'},'items':{'type':'array','items':{'type':'object','properties':{'n':{'type':'integer'},'flags':{'type':'object','properties':{'ok':{'type':'boolean'},'note':{'type':'string'}},'required':['ok','note'],'additionalProperties':False}},'required':['n','flags'],'additionalProperties':False}}},'required':['label','items'],'additionalProperties':False}
        tools=[{'name':'nested_echo','description':'Echo the exact supplied nested arguments.','input_schema':nested},
          {'name':'store_diff','description':'Accept a synthetic multiline diff without altering any character.','input_schema':{'type':'object','properties':{'path':{'type':'string'},'diff':{'type':'string'}},'required':['path','diff'],'additionalProperties':False}},
          {'name':'repair_check','description':'Check or repair a synthetic ticket.','input_schema':{'type':'object','properties':{'ticket':{'type':'integer'},'operation':{'type':'string','enum':['check','repair']}},'required':['ticket','operation'],'additionalProperties':False}}]
        def dialog(case):
            diff='--- a/example.py\n+++ b/example.py\n@@ -1 +1 @@\n-VALUE = "before\\path"\n+VALUE = "after\\path"\n'
            value={'label':'case-'+str(case),'items':[{'n':case,'flags':{'ok':True,'note':'quote " and slash \\ and newline\n第二行'}}]}
            actions=[('nested_echo',value),('store_diff',{'path':'example.py','diff':diff}),('repair_check',{'ticket':case,'operation':'check'}),('repair_check',{'ticket':case,'operation':'repair'}),('nested_echo',{**value,'label':'recovered-'+str(case)}),None]
            messages=[{'role':'user','content':json.dumps({'instruction':'Perform the first requested call exactly. Follow next_instruction in each tool result. After all calls, finish in natural language without any tool call.','next_instruction':actions[0]})}]
            steps=[]
            try:
                for turn,action in enumerate(actions):
                    choice={'type':'tool','name':action[0]} if action is not None else {'type':'none'}
                    response,record=call({'system':'Use the declared tools and preserve exact nested values, escaped text and tool-result pairing. A tool error requires the requested repair. Follow the next instruction. Finish after the fifth tool result.',
                       'messages':messages,'tools':tools,'tool_choice':choice,'max_tokens':4096,'temperature':0,'thinking':{'type':'enabled'}},'dialog-'+str(case)+'-'+str(turn))
                    messages.append({'role':'assistant','content':response['content']});calls=[x for x in response['content'] if x['type']=='tool_use']
                    if action is None:
                        if calls or not any(x['type']=='text' and x['text'].strip() for x in response['content']):raise ValueError('Missing natural-language closure')
                    else:
                        if len(calls)!=1 or calls[0]['name']!=action[0] or calls[0]['input']!=action[1]:raise ValueError('Tool arguments changed or extra call')
                        callid=calls[0]['id'];is_error=turn==2
                        result={'error':'injected_check_error'} if is_error else {'accepted':True}
                        result['next_instruction']=actions[turn+1]
                        messages.append({'role':'user','content':[{'type':'tool_result','tool_use_id':callid,'content':json.dumps(result),'is_error':is_error}]})
                    steps.append({'turn':turn,'tool_decode_valid':True,'arguments_exact':True})
                return {'case':case,'passed':True,'steps':steps,'messages':messages}
            except BaseException as error:
                stop.set();return {'case':case,'passed':False,'steps':steps,'error_type':type(error).__name__,'messages':messages}
        with concurrent.futures.ThreadPoolExecutor(max_workers=plan['dialog_concurrency']) as pool:dialogs=list(pool.map(dialog,range(5)))
        passed=all(d['passed'] for d in dialogs)
        (out/'probe_summary.json').write_text(json.dumps({'model':plan['model'],'passed':passed,'boundaries':stairs,'dialogs':dialogs,
            'closed_loop_rate':sum(d['passed'] for d in dialogs)/5,'planned_dialogs':5,'required_turns_per_dialog':6,'max_tokens_forwarded_unchanged':[4096,16384,32768],
            'automatic_retries':0,'fallbacks':0,'identity':identity},indent=2)+'\n')
        return 0 if passed else 1
    except BaseException as error:
        (out/'probe_summary.json').write_text(json.dumps({'model':plan['model'],'passed':False,'error_type':type(error).__name__,
            'boundaries':locals().get('stairs',[]),'dialogs':locals().get('dialogs',[]),'planned_dialogs':5,'closed_loop_rate':None,'automatic_retries':0,'fallbacks':0,'identity':identity},indent=2)+'\n')
        return 1
    finally:save();server.shutdown();server.server_close();thread.join()


if __name__=='__main__':raise SystemExit(run())
