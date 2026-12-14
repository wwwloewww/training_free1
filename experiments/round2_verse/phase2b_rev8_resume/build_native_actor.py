"""AST-only build of the pinned executor loop for an untrusted role container.

Keep native tool/hook/turn semantics. Move grading to the trusted coordinator,
route the only model transport to the role broker, and remove native history
masking/problem clipping. No imported upstream code executes during this build.
"""
from pathlib import Path
import argparse
import ast
import copy
import difflib
import hashlib
import json


def build(source, expected_sha256):
    raw=Path(source).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected_sha256:raise ValueError('Pinned executor source mismatch')
    text=raw.decode();tree=ast.parse(text)
    original=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='run_task')
    function=copy.deepcopy(original);retained=[];grader_removed=False;mask_removed=0
    for node in function.body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='node_ids' for t in node.targets):
            grader_removed=True;break
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='image' for t in node.targets):
            node=ast.parse("image=inst['bound_image']").body[0]
        elif isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='problem' for t in node.targets):
            node=ast.parse("problem=inst.get('problem_statement') or ''").body[0]
        elif isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='region' for t in node.targets):
            node=ast.parse("region='bound_role_broker'").body[0]
        elif isinstance(node,ast.If) and isinstance(node.test,ast.Compare) and isinstance(node.test.left,ast.Name) and node.test.left.id=='url':
            node=ast.parse("if url != 'metered-messages':\n    raise RuntimeError('Only the role-bound Messages broker is allowed')").body[0]
        retained.append(node)
    if not grader_removed:raise ValueError('Pinned grading tail not found')
    function.body=retained+[ast.parse('return patch, transcript').body[0]]
    function.returns=ast.parse('tuple[str | None, list]',mode='eval').body
    # Keyword-only defaults are AST constants in the pinned function.
    for index,arg in enumerate(function.args.kwonlyargs):
        if arg.arg=='max_turns':function.args.kw_defaults[index]=ast.Constant(100)
    class Lossless(ast.NodeTransformer):
        def visit_Subscript(self,node):
            # The original private transcript also clipped observations at
            # 1,000 characters. Preserve that evidence as well as model input.
            if isinstance(node.value,ast.Name) and node.value.id=='obs_t' and isinstance(node.slice,ast.Slice):
                return ast.copy_location(ast.Name(id='obs_t',ctx=ast.Load()),node)
            return self.generic_visit(node)
        def visit_Call(self,node):
            self.generic_visit(node)
            if isinstance(node.func,ast.Attribute) and isinstance(node.func.value,ast.Name) and node.func.value.id=='msgs' and node.func.attr=='append' and len(node.args)==1 and isinstance(node.args[0],ast.Dict):
                value=node.args[0]
                pairs={k.value:v for k,v in zip(value.keys,value.values) if isinstance(k,ast.Constant)}
                if isinstance(pairs.get('role'),ast.Constant) and pairs['role'].value=='assistant':
                    var='resp'
                    extra=ast.parse("({'reasoning_content': "+var+"['reasoning_content']} if 'reasoning_content' in "+var+" else {})",mode='eval').body
                    value.keys.append(None);value.values.append(extra)
            return node
        def visit_If(self,node):
            nonlocal mask_removed
            # Remove precisely the periodic native observation-mask branch.
            direct=any(isinstance(item,ast.Expr) and isinstance(item.value,ast.Call) and isinstance(item.value.func,ast.Name) and item.value.func.id=='_shrink_old_observations' for item in node.body)
            if direct:mask_removed+=1;return None
            return self.generic_visit(node)
        def visit_Return(self,node):
            if isinstance(node.value,ast.Tuple) and node.value.elts and isinstance(node.value.elts[0],ast.Call) and isinstance(node.value.elts[0].func,ast.Name) and node.value.elts[0].func.id=='float':
                node.value.elts[0]=ast.Constant(None)
            return self.generic_visit(node)
    function=Lossless().visit(function)
    if ast.get_docstring(function) is not None:
        function.body[0]=ast.Expr(value=ast.Constant('Run the pinned native executor tool loop through the metered role transport; return patch and complete private transcript. Grading is outside this process.'))
    if mask_removed!=1:raise ValueError('Native observation masking changed; review before building')
    guard=ast.parse("if type(max_turns) is not int or not 1 <= max_turns <= 100:\n    raise ValueError('Frozen executor turn boundary')").body[0]
    function.body.insert(1,guard)
    if any(isinstance(n,ast.Name) and n.id in ('_judge','_run_task_text','_shrink_old_observations') for n in ast.walk(function)):
        raise ValueError('Private grader, fallback or masking reference survived')
    wanted={'_BASH_TOOL','_SUBMIT_TOOL','_EXECUTOR_TOOLS','_KEEP_FULL_TURNS','_TEMP_DEPRECATED','_FAKE_TOOLCALL_RE'}
    constants=[]
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id in wanted for t in node.targets):constants.append(copy.deepcopy(node))
    present={t.id for node in constants for t in node.targets if isinstance(t,ast.Name)}
    if present!=wanted:raise ValueError('Pinned loop/tool constants changed')
    helper=copy.deepcopy(next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_looks_like_failed_toolcall'))
    preamble=ast.parse('''from __future__ import annotations
import os
import re
import time
from phase2b_rev8_resume.codec import request_messages

_SESSION_FACTORY = None

def install_session_factory(factory):
    global _SESSION_FACTORY
    if os.environ.get('VERSE_ROLE') != 'executor' or _SESSION_FACTORY is not None:
        raise PermissionError('One executor-only session binding')
    _SESSION_FACTORY = factory

def make_session(*, image):
    if _SESSION_FACTORY is None:
        raise PermissionError('No trusted task-session capability')
    return _SESSION_FACTORY(image)

def truncate_observation(value, unused_native_cap):
    # Deliberately lossless. Wire/context overflow is a hard recorded refusal,
    # never a silent trim of the model's messages or observations.
    if not isinstance(value, str):
        raise TypeError('Text observation required')
    return value

def _invoke_bedrock_raw(model, region, body, *, max_retries=0):
    # Compatibility name only; no AWS import, client, fallback or retry exists.
    if region != 'bound_role_broker' or max_retries != 0:
        raise PermissionError('Unapproved transport path')
    return request_messages(model, body, max_retries=0)
''').body
    module=ast.fix_missing_locations(ast.Module(body=preamble+constants+[helper,function],type_ignores=[]))
    data=(ast.unparse(module)+'\n').encode();ast.parse(data)
    proof={'source_executor_sha256':expected_sha256,'actor_executor_sha256':hashlib.sha256(data).hexdigest(),
           'native_tool_hook_and_turn_loop_retained':True,'grader_moved_outside_role':True,
           'only_role_broker_transport':True,'periodic_observation_mask_removed':True,'problem_8000_character_clip_removed':True,
           'messages_and_observations_not_silently_clipped':True,'wire_overflow_policy':'hard refusal before provider; preserve private raw trace',
           'runtime_execution_performed_by_builder':False,'model_api_calls':0,'api_tokens':0}
    return data,proof,'\n'.join(difflib.unified_diff(text.splitlines(),data.decode().splitlines(),fromfile='pinned/verse/runtime/executor.py',tofile='phase2b_rev8_resume/native_executor.py'))+'\n'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--source',type=Path,required=True);ap.add_argument('--source-sha256',required=True);ap.add_argument('--output',type=Path,required=True);args=ap.parse_args()
    assert not args.output.exists(),'Never replace an executed actor version'
    data,proof,diff=build(args.source,args.source_sha256);args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_bytes(data)
    args.output.with_suffix('.source-proof.json').write_text(json.dumps(proof,indent=2)+'\n');args.output.with_suffix('.patch').write_text(diff)
    print(json.dumps(proof))


if __name__=='__main__':main()
