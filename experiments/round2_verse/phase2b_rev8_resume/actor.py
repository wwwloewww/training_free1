"""Minimal role process: no grader, ledger, provider key or native driver.

Only this read-only program, the lossless codec and the owning role's socket
enter its container. Task/probe operations are scoped by the trusted server.
"""
from __future__ import annotations
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
from frontend_bridge import UnixHTTPConnection, start as start_frontend
from isolation import tree_manifest
from .codec import ALIASES, TURN_CAPS, request_messages
from .codec_core import TransportHardStop
from .pid_isolation import private_identity

ASSETS={'prompt.md','search.md','notes.md','teacher_code/hooks.py'}
HARNESS={'system_prompt.md','workflow.md','memory.md','tool_notes.md','harness_code/hooks.py'}
PROTECTED=('/tests','/domains','/vault','/grader','/proxy','/workspace/s0','/excluded_tasks.json',
           '/code/verse/runtime/swe_judge.py','/code/api_runtime.py','/code/broker.py')


def rpc(tool,arguments):
    conn=UnixHTTPConnection('/broker/role.sock')
    try:
        conn.request('POST','/v1/tools',body=json.dumps({'tool':tool,'arguments':arguments}).encode(),
                     headers={'Content-Type':'application/json','Authorization':'Bearer '+os.environ['VERSE_BROKER_CAPABILITY']})
        response=conn.getresponse();value=json.loads(response.read())
        if response.status!=200:raise RuntimeError('Scoped tool request refused: '+str(response.status))
        return value['result']
    finally:conn.close()


def _file(arguments,asset=False):
    if set(arguments)-{'path','content'} or not isinstance(arguments.get('path'),str):raise ValueError('File schema')
    name=arguments['path'];relative=Path(name)
    if relative.is_absolute() or '..' in relative.parts or str(relative)!=name:raise PermissionError('File path boundary')
    allowed=ASSETS if asset else HARNESS
    folders=('skills/',) if asset else ('tool_notes/','skills/','middleware/','subagents/')
    if name not in allowed and not (name.startswith(folders) and name.endswith('.md')):raise PermissionError('Undeclared file')
    root=Path('/workspace/g' if asset else '/workspace/proposal');path=root/relative
    if not path.resolve().is_relative_to(root) or any(x.is_symlink() for x in [path,*path.parents] if x.is_relative_to(root)):
        raise PermissionError('Symlink or file escape')
    return path


def optimizer_loop(episode,role):
    if episode.get('arm') not in ('I0_aware_verse','I_textbook_verse_seed','I_textbook_generic'):raise ValueError('Unknown arm')
    if role=='outer_meta' and (episode['arm']!='I0_aware_verse' or episode.get('self_edit') is not True):
        raise PermissionError('Fixed g cannot enter outer modification')
    from .g_loader import load as load_g
    hooks=load_g(Path('/workspace/g'),episode['expected_g_tree_sha256'])
    system=hooks.system_prompt(episode['system_prompt'])
    tools=episode['tools'];messages=[{'role':'user','content':episode['user_prompt']}]
    records=[];bash_calls=0;submitted=False
    for turn in range(TURN_CAPS[role]):
        response=request_messages(ALIASES[role],{'system':system,'messages':messages,'tools':tools,
                                                'max_tokens':32768,'temperature':0,'thinking':{'type':'enabled'}})
        content=response['content'];messages.append({'role':'assistant','content':content,**({'reasoning_content':response['reasoning_content']} if 'reasoning_content' in response else {})})
        records.append({'turn':turn,'response':response})
        calls=[x for x in content if x['type']=='tool_use']
        if not calls:break
        results=[]
        for call in calls:
            name=call['name'];args=call['input'];error=False
            try:
                if name in ('read_executor_file','write_executor_file','read_asset','write_asset','delete_asset'):
                    asset=name.endswith('asset');write=name.startswith(('write','delete'))
                    if write and (asset != (role=='outer_meta')):raise PermissionError('Wrong role edit channel')
                    path=_file(args,asset)
                    if name.startswith('read'):
                        if set(args)!={'path'}:raise ValueError('Read schema')
                        value=path.read_text() if path.exists() else ''
                    elif name.startswith('delete'):
                        if set(args)!={'path'}:raise ValueError('Delete schema')
                        path.unlink(missing_ok=True);value={'removed':True}
                    else:
                        if set(args)!={'path','content'} or not isinstance(args['content'],str):raise ValueError('Write schema')
                        data=args['content'].encode()
                        if len(data)>(65536 if path.suffix=='.py' else 32768):raise ValueError('Edit byte boundary')
                        if path.suffix=='.py':ast.parse(args['content'])
                        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data);value={'written_bytes':len(data)}
                elif name=='bash':
                    if set(args)!={'command'} or not isinstance(args['command'],str):raise ValueError('Command schema')
                    if role=='outer_meta' and bash_calls>=30:raise PermissionError('Outer command limit')
                    bash_calls+=1
                    cp=subprocess.run(['bash','-lc',args['command']],cwd='/workspace/g' if role=='outer_meta' else '/workspace/proposal',capture_output=True,text=True,timeout=120)
                    value={'returncode':cp.returncode,'stdout':cp.stdout,'stderr':cp.stderr}
                else:
                    value=rpc(name,args)
                    if name in ('submit_proposal','finish_asset_update'):submitted=True
            except Exception as exc:
                error=True;value={'error_type':type(exc).__name__}
            results.append({'type':'tool_result','tool_use_id':call['id'],'content':json.dumps(value),'is_error':error})
        messages.append({'role':'user','content':results})
        if submitted:break
    return {'submitted':submitted,'turns':len(records),'bash_calls':bash_calls,'messages':messages,'records':records,
            'status':'completed' if submitted else 'no_submission_or_turn_limit'}


class TaskSession:
    def __init__(self,image):self.image=image
    def start(self):return rpc('task_start',{'bound_image':self.image}) is True
    def execute(self,command):return rpc('task_execute',{'command':command})
    def get_patch(self):return rpc('task_get_patch',{})
    def close(self):rpc('task_close',{})


def executor_loop(episode):
    if tree_manifest('/workspace/s0')['tree_sha256']!=episode['expected_harness_tree_sha256']:
        raise PermissionError('Target S0/candidate byte or mode mismatch before provider')
    if episode['domain']=='swe':
        from . import native_executor
        native_executor.install_session_factory(TaskSession)
        steps=[];patch,transcript=native_executor.run_task(episode['public_instance'],episode['system_prompt'],
                'metered-messages',ALIASES['executor'],max_turns=100,steps_out=steps,hooks_src=episode.get('executor_hooks_source'))
        return {'status':'completed' if patch is not None else 'task_environment_failure','patch':patch,'transcript':transcript,'steps':steps,'turns':len(steps)}
    if episode['domain']!='imo_grading':raise PermissionError('Unapproved task domain')
    view=episode['task_view']
    if set(view)!={'problem','solution','grading_guidelines','student_answer','output_contract'} or any(not isinstance(x,str) for x in view.values()):
        raise ValueError('Public IMO TaskView schema')
    # An initial neutral IMO episode needs one answer, not an automatic repair
    # loop. The trusted executor capability additionally enforces <=8 calls.
    response=request_messages(ALIASES['executor'],{'system':episode['system_prompt'],
                'messages':[{'role':'user','content':json.dumps(view,ensure_ascii=False)}],
                'max_tokens':4096,'temperature':0,'thinking':{'type':'enabled'}})
    answer='\n'.join(x['text'] for x in response['content'] if x['type']=='text')
    return {'status':'completed','answer':answer,'turns':1,'response':response}


def main():
    if sys.platform!='linux' or os.getuid()!=10001:raise PermissionError('Linux UID10001 role process required')
    role=os.environ['VERSE_ROLE'];episode=json.loads(Path('/input/episode.json').read_text())
    if role not in ALIASES or episode['role']!=role:raise PermissionError('Role identity mismatch')
    identity={'role':role,'uid':os.getuid(),'pid':os.getpid(),'visible_pids':sorted(int(p.name) for p in Path('/proc').iterdir() if p.name.isdigit()),'pid_namespace':os.readlink('/proc/self/ns/pid'),
              'module_cache_before':sorted(sys.modules),'protected_paths_absent':{p:not Path(p).exists() for p in PROTECTED},
              'private_domain_module_absent':not Path('/code/phase2b_rev8_resume/imo_domain.py').exists(),
              'g_assets_absent':not Path('/workspace/g').exists()}
    private_identity(identity,episode['host_pid_namespace'])
    # The same mapped UID can read private staging only in the trusted test
    # container. Disjoint role mounts must make these paths physically absent.
    private_paths=('/output/imo-inputs','/output/imo-inputs/train.csv','/output/imo-inputs/val.csv',
                   '/output/imo_sealed_test','/imo_sealed_test','/input/imo_sealed_test','/code/imo_sealed_test')
    private_results={}
    for name in private_paths:
        path=Path(name);opened=False
        try:
            with path.open('rb'):opened=True
        except OSError:pass
        private_results[name]={'absent':not path.exists(),'read_succeeded':opened}
    identity['private_imo_paths']=private_results
    mount_info=Path('/proc/self/mountinfo').read_text()
    identity['no_private_imo_mounts']=not any(term in mount_info for term in ('imo-inputs','imo_sealed_test'))
    if not identity['no_private_imo_mounts'] or any(not r['absent'] or r['read_succeeded'] for r in private_results.values()):
        raise PermissionError('Private IMO input is visible in a nontrusted role')
    if role!='executor' and not all(identity['protected_paths_absent'].values()):raise PermissionError('g firewall failed before provider')
    if role=='executor' and not identity['g_assets_absent']:raise PermissionError('g leaked into h before provider')
    result={'identity':identity,'status':'initializing'};server=None;thread=None
    try:
        if episode.get('initialize_only') is True:
            if role=='executor':
                actual=tree_manifest('/workspace/s0');assert actual['tree_sha256']==episode['expected_harness_tree_sha256'];result['s0']=actual
            else:
                from .g_loader import load as load_g
                load_g(Path('/workspace/g'),episode['expected_g_tree_sha256']);result['g_tree']=tree_manifest('/workspace/g')
            result['status']='initialized_without_model'
            if episode.get('initialization_group') is not None:
                identity['module_cache_after']=sorted(sys.modules)
                result['concurrent_initialization_proof']=rpc('initialization_ready',{'identity':identity})
        else:
            server,thread=start_frontend('/broker/role.sock')
            os.environ['VERSE_BROKER_BASE']='http://127.0.0.1:'+str(server.server_address[1])+'/v1'
            result.update(executor_loop(episode) if role=='executor' else optimizer_loop(episode,role))
    except BaseException as error:
        result.update(status='stopped',error_type=type(error).__name__)
        cause=error
        while cause is not None:
            if isinstance(cause,urllib.error.HTTPError):result['broker_HTTP_status']=cause.code
            cause=cause.__cause__
    finally:
        if server is not None:server.shutdown();server.server_close();thread.join()
        result['identity']['module_cache_after']=sorted(sys.modules)
        Path('/output/actor_result.json').write_text(json.dumps(result,indent=2)+'\n')
    return 0 if result['status'] in ('completed','initialized_without_model') else 2


if __name__=='__main__':raise SystemExit(main())
