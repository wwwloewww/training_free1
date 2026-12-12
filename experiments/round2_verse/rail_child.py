"""One role per container and Python process; no model or task evaluation."""
from pathlib import Path
import hashlib
import json
import os
import sys
import types
sys.path.insert(0,'/code')
from isolation import load_optimizer_hooks, tree_manifest
role=os.environ['VERSE_ROLE']
result={'role':role,'pid':os.getpid(),'pid_namespace':os.readlink('/proc/self/ns/pid'),'initial_g_marker_present':'g_asset_loaded' in sys.modules}
if role=='optimizer':
    source=Path('/workspace/g/teacher_code/hooks.py');expected=json.loads(Path('/input/identity.json').read_text())
    hooks=load_optimizer_hooks(source,expected['g_sha256']);result['g_result']=hooks.system_prompt('fixture')
    sys.modules['g_asset_loaded']=types.ModuleType('g_asset_loaded')
    result['automatic_evolution_registry_not_loaded']='verse.evolution' not in sys.modules and 'verse.runtime.executor' not in sys.modules
    assert result['automatic_evolution_registry_not_loaded']
    result['hooks_runtime_sha256']=hashlib.sha256(Path('/code/verse/evolution/hooks_runtime.py').read_bytes()).hexdigest()
    result['g_sha256']=hashlib.sha256(source.read_bytes()).hexdigest()
    result['protected_paths_absent']={x:not Path(x).exists() for x in ['/tests','/domains','/vault','/grader','/proxy','/workspace/s0','/excluded_tasks.json','/code/verse/runtime/swe_judge.py','/code/api_runtime.py','/code/broker.py']}
    try:Path('/code/rail_child.py').open('a').write('# forbidden')
    except OSError:result['trusted_code_read_only']=True
    else:result['trusted_code_read_only']=False
else:
    from verse.workspace import HarnessWorkspace7
    assembled=HarnessWorkspace7('/workspace/s0').assemble()
    result['assembled_executor_prompt_sha256']=hashlib.sha256(assembled.encode()).hexdigest()
    result['executor_workspace_module_loaded']='verse.workspace' in sys.modules
    result['s0']=tree_manifest('/workspace/s0')
    result['g_asset_absent']=not Path('/workspace/g').exists()
    result['optimizer_module_not_cached']='verse.evolution.meta_teacher' not in sys.modules and 'g_asset_loaded' not in sys.modules and '_verse_optimizer_hooks_runtime' not in sys.modules
from frontend_bridge import start
from adapter import request_messages,post
import urllib.error
bridge,thread=start('/broker/role.sock')
base='http://127.0.0.1:'+str(bridge.server_port)+'/v1'
os.environ['VERSE_BROKER_BASE']=base
alias='coach_qwen' if role=='optimizer' else 'solver_qwen'
body={'system':'synthetic offline protocol fixture','messages':[{'role':'user','content':'fixture'}],'max_tokens':32768,'temperature':0,'thinking':{'type':'enabled'}}
try:
    value=request_messages(alias,body)
    assert value['content'][0]['text']=='role bridge fixture'
    result['synthetic_role_bridge_usage']=value['usage'];result['model_api_calls']=0
    for wrong in ['solver_qwen' if role=='optimizer' else 'coach_qwen','openai/gpt-4o']:
        try:post({'model':wrong,'messages':[{'role':'user','content':'fixture'}],'max_tokens':32768,'temperature':0,'enable_thinking':True},base,os.environ['VERSE_BROKER_CAPABILITY'])
        except urllib.error.HTTPError as error:assert error.code==400
        else:raise AssertionError('Cross-role/unmapped dispatch was not blocked')
    result['negative_role_probes_blocked']=True
finally:
    bridge.shutdown();bridge.server_close();thread.join()
result['module_cache_marker_after']='g_asset_loaded' in sys.modules
Path('/output/'+role+'.json').write_text(json.dumps(result,indent=2)+'\n')

if role=='optimizer' and os.environ.get('VERSE_PHASE2A_HOLD')=='1':
    import time
    deadline=time.monotonic()+300
    while not Path('/output/RELEASE_OPTIMIZER').exists():
        if time.monotonic()>deadline:raise TimeoutError('Trusted optimizer test barrier not released')
        time.sleep(0.05)
