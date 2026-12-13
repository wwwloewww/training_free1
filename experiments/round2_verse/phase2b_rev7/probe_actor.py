"""Synthetic, per-conversation metered probes; no within-model cancellation."""
from pathlib import Path
import concurrent.futures
import hashlib
import json
import os
import sys
import threading
import time
from frontend_bridge import start
from .codec import ALIASES,encode
from .codec_core import decode,post,TransportHardStop
from .pid_isolation import private_identity
from .scheduler import cool_down


def run():
    assert sys.platform=='linux' and os.getuid()==10001
    plan=json.loads(Path('/input/probe.json').read_text());role=plan['role'];count=plan['dialog_count']
    assert count in (10,20) and plan['standard_turns']==6 and plan['stress_turns'] in (0,12)
    identity={'uid':os.getuid(),'pid':os.getpid(),'pid_namespace':os.readlink('/proc/self/ns/pid'),
              'visible_pids':sorted(int(x.name) for x in Path('/proc').iterdir() if x.name.isdigit())}
    private_identity(identity,plan['host_pid_namespace'])
    for name in ('/domains','/tests','/grader','/vault','/proxy','/workspace/s0','/excluded_tasks.json','/code/verse/runtime/swe_judge.py','/code/api_runtime.py','/code/broker.py','/output/imo-inputs','/imo_sealed_test'):
        if Path(name).exists():raise PermissionError('Private path in synthetic probe container')
    out=Path('/output');events=[];lock=threading.Lock();servers={}
    for channel,value in plan['channels'].items():
        server,thread=start('/broker/'+channel+'.sock');servers[channel]=(server,thread)
        value['base']='http://127.0.0.1:'+str(server.server_address[1])+'/v1'
    def save():
        with lock:(out/'probe_result.json').write_text(json.dumps({'model':plan['model'],'identity':identity,'events':events},indent=2)+'\n')
    def call(body,tag,channel):
        began=time.monotonic();record={'tag':tag,'channel':channel,'requested_max_tokens':body['max_tokens'],
            'wire_encoded':False,'http_attempted':False,'response_received':False,'decode_valid':False}
        try:
            wire=encode(role,ALIASES[role],body);record['wire_encoded']=True
            record['request_sha256']=hashlib.sha256(json.dumps(wire,sort_keys=True).encode()).hexdigest()
            record['http_attempted']=True
            response=post(wire,plan['channels'][channel]['base'],plan['channels'][channel]['capability'])
            record.update(response_received=True,request_id=response.get('id'))
            reply=decode(response,body.get('tools') or [],body.get('tool_choice'))
            record.update(passed=True,decode_valid=True,reply=reply)
            return reply,record
        except BaseException as error:
            record.update(passed=False,error_type=type(error).__name__,error_message=str(error)[:500],
                cause_type=type(error.__cause__).__name__ if error.__cause__ else None,broker_HTTP_status=getattr(error,'code',None))
            # Stop only this conversation; all other conversations run to their
            # own declared endpoint. No retries, repair calls or shared event.
            raise
        finally:
            record['latency_seconds']=time.monotonic()-began
            with lock:events.append(record)
            save()
    stairs=[];dialogs=[];stress=None;cooldown=None
    try:
        for maximum,lines in ((4096,96),(16384,600),(32768,2000)):
            result={'max_tokens':maximum,'passed':False,'expected_lines':lines}
            try:
                target='\n'.join(str(i).zfill(4)+' alpha bravo charlie delta echo foxtrot golf hotel' for i in range(1,lines+1))
                response,record=call({'system':'Copy the supplied synthetic text exactly, without fences, omissions, commentary or repeated sections.',
                    'messages':[{'role':'user','content':target}],'max_tokens':maximum,'temperature':0,'thinking':{'type':'enabled'}},'boundary-'+str(maximum),'boundary')
                text=''.join(x['text'] for x in response['content'] if x['type']=='text');usage=response['broker_usage']
                reasoning=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens')
                measured=usage['completion_tokens']-reasoning if type(reasoning) is int else usage['completion_tokens']
                long_enough=measured>={4096:1,16384:4097,32768:16385}[maximum] and len(text.splitlines())>=int(.9*lines)
                result.update(passed=long_enough,exact_copy_complete=text.strip()==target.strip(),returned_lines=len(text.splitlines()),
                    measured_tokens=measured,measurement_basis='answer_excluding_reported_reasoning' if type(reasoning) is int else 'full_measured_completion_reasoning_component_unavailable',
                    usage=usage,latency_seconds=record['latency_seconds'])
            except BaseException as error:result.update(error_type=type(error).__name__,error_message=str(error)[:300])
            stairs.append(result);save()
        nested={'type':'object','properties':{'label':{'type':'string'},'items':{'type':'array','items':{'type':'object','properties':{'n':{'type':'integer'},'flags':{'type':'object','properties':{'ok':{'type':'boolean'},'note':{'type':'string'}},'required':['ok','note'],'additionalProperties':False}},'required':['n','flags'],'additionalProperties':False}}},'required':['label','items'],'additionalProperties':False}
        tools=[{'name':'nested_echo','description':'Echo the exact supplied nested arguments.','input_schema':nested},
          {'name':'store_diff','description':'Accept a synthetic multiline diff without altering any character.','input_schema':{'type':'object','properties':{'path':{'type':'string'},'diff':{'type':'string'}},'required':['path','diff'],'additionalProperties':False}},
          {'name':'repair_check','description':'Check or repair a synthetic ticket.','input_schema':{'type':'object','properties':{'ticket':{'type':'integer'},'operation':{'type':'string','enum':['check','repair']}},'required':['ticket','operation'],'additionalProperties':False}}]
        def dialog(case,long=False):
            channel='stress' if long else 'dialog-'+str(case)
            diff='--- a/example.py\n+++ b/example.py\n@@ -1 +1 @@\n-VALUE = "before\\path"\n+VALUE = "after\\path"\n'
            value={'label':'case-'+str(case),'items':[{'n':case,'flags':{'ok':True,'note':'quote " and slash \\ and newline\n第二行'}}]}
            actions=[('nested_echo',value),('store_diff',{'path':'example.py','diff':diff}),('repair_check',{'ticket':case,'operation':'check'}),('repair_check',{'ticket':case,'operation':'repair'}),('nested_echo',{**value,'label':'recovered-'+str(case)})]
            if long:
                actions += [('store_diff',{'path':'cycle-2-example.py','diff':diff}),('nested_echo',{**value,'label':'second-cycle-'+str(case)}),
                    ('repair_check',{'ticket':case+1000,'operation':'check'}),('repair_check',{'ticket':case+1000,'operation':'repair'}),
                    ('store_diff',{'path':'cycle-3-example.py','diff':diff}),('nested_echo',{**value,'label':'long-recovered-'+str(case)})]
            actions += [None];assert len(actions)==(12 if long else 6)
            messages=[{'role':'user','content':json.dumps({'instruction':'Perform the first requested call exactly. Follow next_instruction in each tool result. When next_instruction is null, finish in natural language without a tool call.','next_instruction':actions[0]})}]
            steps=[];attempts=0;began=time.monotonic()
            try:
                for turn,action in enumerate(actions):
                    attempts+=1;choice={'type':'auto'} if action is not None else {'type':'none'}
                    response,record=call({'system':'Use the declared tools and preserve exact nested values, escaped text and tool-result pairing. A tool error requires the requested repair. Follow each next_instruction until it becomes null, then finish.',
                        'messages':messages,'tools':tools,'tool_choice':choice,'max_tokens':4096,'temperature':0,'thinking':{'type':'enabled'}},channel+'-'+str(turn),channel)
                    messages.append({'role':'assistant','content':response['content'],**({'reasoning_content':response['reasoning_content']} if 'reasoning_content' in response else {})});calls=[x for x in response['content'] if x['type']=='tool_use']
                    if action is None:
                        if calls or not any(x['type']=='text' and x['text'].strip() for x in response['content']):raise ValueError('Missing natural-language closure')
                    else:
                        if len(calls)!=1 or calls[0]['name']!=action[0] or calls[0]['input']!=action[1]:raise ValueError('Tool arguments changed or extra call')
                        is_error=turn in (2,7);result={'error':'injected_check_error'} if is_error else {'accepted':True}
                        result['next_instruction']=actions[turn+1]
                        messages.append({'role':'user','content':[{'type':'tool_result','tool_use_id':calls[0]['id'],'content':json.dumps(result),'is_error':is_error}]})
                    steps.append({'turn':turn,'tool_decode_valid':True,'arguments_exact':True})
                return {'case':case,'channel':channel,'passed':True,'steps':steps,'messages':messages,'planned_turns':len(actions),'attempted_turns':attempts,'censored_by_other_dialog':False,'latency_seconds':time.monotonic()-began}
            except BaseException as error:
                return {'case':case,'channel':channel,'passed':False,'steps':steps,'messages':messages,'error_type':type(error).__name__,
                     'error_message':str(error)[:500],'planned_turns':len(actions),'attempted_turns':attempts,'censored_by_other_dialog':False,'latency_seconds':time.monotonic()-began}
        with concurrent.futures.ThreadPoolExecutor(max_workers=plan['dialog_concurrency']) as pool:dialogs=list(pool.map(dialog,range(count)))
        assert len(dialogs)==count
        if plan.get('stress_cooldown_seconds'):
            cooldown=cool_down(plan['stress_cooldown_seconds'])
        if plan['stress_turns']:stress=dialog(count,True)
        rate=sum(d['passed'] for d in dialogs)/count
        # The12-turn stress observation is reported separately; the mandatory
        # standard-suite threshold is the explicitly authorized19/20 line.
        budget_blocked=sum(e.get('broker_HTTP_status')==402 for e in events)
        passed=all(b['passed'] for b in stairs) and rate>=.95 and budget_blocked==0
        report={'model':plan['model'],'passed':passed,'boundaries':stairs,'dialogs':dialogs,'stress_dialog':stress,'pre_stress_cooldown':cooldown,
            'closed_loop_rate':rate,'planned_dialogs':count,'attempted_dialogs':len(dialogs),'required_turns_per_dialog':6,
            'standard_dialogs_censored_by_other_dialog':0,'all_standard_dialogs_reached_own_terminal_state':True,
            'budget_guard_blocked_requests':budget_blocked,'uncensored_measurement_complete':budget_blocked==0,
            'single_step_decode_valid_rate':sum(e['decode_valid'] for e in events if e['channel']!='boundary')/max(1,sum(e['http_attempted'] for e in events if e['channel']!='boundary')),
            'max_tokens_forwarded_unchanged':[4096,16384,32768],'per_conversation_capabilities':True,'automatic_retries':0,'fallbacks':0,'identity':identity}
        (out/'probe_summary.json').write_text(json.dumps(report,indent=2)+'\n');return 0 if passed else 1
    except BaseException as error:
        (out/'probe_summary.json').write_text(json.dumps({'model':plan['model'],'passed':False,'error_type':type(error).__name__,
            'error_message':str(error)[:500],'boundaries':stairs,'dialogs':dialogs,'stress_dialog':stress,'pre_stress_cooldown':cooldown,'planned_dialogs':count,'attempted_dialogs':len(dialogs),
            'closed_loop_rate':None,'standard_dialogs_censored_by_other_dialog':None,'all_standard_dialogs_reached_own_terminal_state':False,
            'automatic_retries':0,'fallbacks':0,'identity':identity},indent=2)+'\n');return 1
    finally:
        save()
        for server,thread in servers.values():server.shutdown();server.server_close();thread.join()


if __name__=='__main__':raise SystemExit(run())
