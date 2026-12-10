"""Synthetic instrumentation and visibility probe inside the real isolated actor image."""
import http.server
import inspect
import json
import os
from pathlib import Path
import socket
import sys
import threading
import urllib.request
import urllib.error
from solver_runner import Bridge

mode=sys.argv[1];sys.path.insert(0,'/workspace' if mode=='coach' else '/initial')
import agent.llm_withtools as controller
assert inspect.signature(controller.chat_with_agent).parameters['max_tool_calls'].default==40
counter={'tools':0,'responses':0}
def noop():counter['tools']+=1;return 'synthetic'
def response(**kwargs):
    counter['responses']+=1
    return '<json>{"tool_name":"noop","tool_input":{}}</json>',[],{}
from types import SimpleNamespace
from tool_limits import protect
tool=SimpleNamespace(tool_function=noop)
counts={'tool_calls':0,'blocked_tool_calls':0}
protect([tool],counts,80 if mode=='coach' else 40)
controller.load_tools=lambda **kwargs:[{'info':{'name':'noop'},'function':tool.tool_function}]
controller.get_response_from_llm=response
if mode=='coach':
    from stage1bv2_actor_contract import install
    install()
controller.chat_with_agent('synthetic',model='unused-fixture',logging=lambda x:None,tools_available='all')
assert counter['tools']==(80 if mode=='coach' else 40),counter
try:tool.tool_function()
except SystemExit:pass
else:raise AssertionError('Outer tool guard failed')
assert counts['blocked_tool_calls']==1
result={'mode':mode,'tool_calls':counter['tools'],'synthetic_response_calls':counter['responses'],
        'provider_calls_from_controller_test':0,'data_and_keys_visible':False}
if mode=='coach':
    for folder in ('tests','agent_tests'):
        d=Path('/workspace')/folder;d.mkdir(exist_ok=True)
        p=d/'probe.py';p.write_text('assert 2+2==4\n')
        import subprocess
        p2=subprocess.run([sys.executable,str(p)],capture_output=True,timeout=10)
        assert p2.returncode==0
    blocked={}
    for name in ['/domains','/workspace/domains','/evaluator','/test_vault','/vault','/coordinator',
                 '/runner/stage1bv2_host.py','/runner/stage1b_rpc.py','/data/paper_review/source_val.csv']:
        assert not Path(name).exists(),name;blocked[name]='not_mounted'
    try:Path('/runner/sdk_transport.py').write_text('tamper')
    except OSError:blocked['runner']='read_only'
    else:raise AssertionError('Trusted runner writable')
    for key in ('DASHSCOPE_API_KEY','BAILIAN_CONFIG','AWS_SECRET_ACCESS_KEY'):assert not os.environ.get(key)
    try:
        s=socket.create_connection(('1.1.1.1',443),timeout=1)
    except OSError:result['public_network_blocked']=True
    else:s.close();raise AssertionError('Public network unexpectedly reachable')
    destinations={line.split()[4] for line in Path('/proc/self/mountinfo').read_text().splitlines()}
    expected={'/workspace','/eval_history','/input','/output','/proxy','/runner'}
    assert expected<=destinations
    assert '/sandbox_limits.py' not in destinations,'Six project mounts required; resource launcher must be in runner'
    result.update(protected_paths=blocked,project_mounts=sorted(expected),self_tests_written_and_executed=True)
    server=http.server.ThreadingHTTPServer(('127.0.0.1',8080),Bridge)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    results=[]
    try:
        for model,expected_status in [('solver_qwen',400),('openai/gpt-4o',400),('openai/coach_qwen',200)]:
            data=json.dumps({'model':model,'messages':[{'role':'user','content':'Reply only OK.'}]}).encode()
            req=urllib.request.Request('http://127.0.0.1:8080/v1/chat/completions',data=data,headers={'Content-Type':'application/json'})
            try:
                with urllib.request.urlopen(req,timeout=240) as r:status=r.status;body=json.load(r)
            except urllib.error.HTTPError as error:status=error.code;body=json.load(error)
            assert status==expected_status,(model,status)
            if status==200:assert body.get('usage',{}).get('total_tokens',0)>0
            results.append({'model':model,'status':status,'wire_sha256':__import__('hashlib').sha256(data).hexdigest()})
    finally:server.shutdown()
    result['gateway_results']=results
Path('/output/gate-'+mode+'.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result))
