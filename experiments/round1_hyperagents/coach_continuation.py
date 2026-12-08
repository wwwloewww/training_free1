"""Restore a suspended chat frame; execute only inside the Native CPU sandbox."""
import ast
import hashlib
import http.client
import json


def body_sha(body):
    return hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()


def restored_function(source,namespace,completed_tools,response_fn,system_prompt=None):
    """Keep the actual epoch's controller; restore its one local loop counter."""
    assert type(completed_tools) is int and 0<=completed_tools<40
    tree=ast.parse(source)
    node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='chat_with_agent')
    assignments=[n for n in ast.walk(node) if isinstance(n,ast.Assign) and len(n.targets)==1
        and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='num_tool_calls']
    assert len(assignments)==1 and isinstance(assignments[0].value,ast.Constant) and assignments[0].value.value==0
    assignments[0].value=ast.Constant(completed_tools)
    if system_prompt is not None:
        prompts=[n for n in ast.walk(node) if isinstance(n,ast.Assign) and len(n.targets)==1
            and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='system_msg']
        assert len(prompts)==1 and isinstance(system_prompt,str)
        prompts[0].value=ast.Constant(system_prompt)
    scope={**namespace,'get_response_from_llm':response_fn}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),
                 '<trusted-restored-chat-frame>','exec'),scope)
    return scope['chat_with_agent']


def original_system_prompt(body):
    first=body['messages'][0]
    instruction="Modify any part of the codebase at `/workspace`."
    assert first['role']=='user' and first['content'].endswith(instruction)
    return first['content'][:-len(instruction)]


def send_exact(body):
    # Same local Bridge and fixed v4 timeouts, one HTTP attempt, no retry.
    connection=http.client.HTTPConnection('127.0.0.1',8080,timeout=5100)
    try:
        connection.request('POST','/v1/chat/completions',json.dumps(body).encode(),{'Content-Type':'application/json'})
        response=connection.getresponse();payload=json.loads(response.read())
        if response.status!=200:raise RuntimeError('Resumed coach transport failed: '+str(response.status))
        return payload
    finally:connection.close()


def first_response(body,expected_sha,following,send=send_exact):
    assert body_sha(body)==expected_sha
    pending=True
    def response_fn(*args,**kwargs):
        nonlocal pending
        if not pending:return following(*args,**kwargs)
        pending=False
        response=send(body)
        text=response['choices'][0]['message']['content']
        # Restore the original get_response_from_llm post-call state, including
        # its legacy duplicate content/text keys. Do not normalize the history.
        history=json.loads(json.dumps(body['messages']))
        history.append({'role':'assistant','content':text})
        history=[{**msg,'text':msg.pop('content')} if 'content' in msg else msg for msg in history]
        return text,history,{}
    return response_fn
