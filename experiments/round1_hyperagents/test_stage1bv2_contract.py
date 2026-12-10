"""Remote-only synthetic V2 gateway tests; every provider is a fake."""
import http.client
import ast
import hashlib
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest

# Packaged runtime is the actual frozen worker runtime, not a Mac execution path.
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'runtime'))
from stage1bv2_rpc import start

class FakeRPC:
    def __init__(self):self.calls=[]
    def call(self,body,role,run_id,context,requested):
        self.calls.append((body,role,requested))
        return {'status':200,'payload':{'choices':[{'message':{'content':'synthetic'}}]},
                'accounting':{'request_id':str(len(self.calls)),'state':'settled','usage':{'total_tokens':3}}}

def send(server,body):
    data=json.dumps(body).encode();conn=http.client.HTTPConnection('localhost')
    conn.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);conn.sock.connect(server.server_address)
    conn.request('POST','/v1/chat/completions',body=data,headers={'Content-Type':'application/json'})
    response=conn.getresponse();status=response.status;response.read();conn.close();return status,data

class ApprovedGatewayTests(unittest.TestCase):
    def test_actual_seed_prompt_is_byte_exact_template_and_only_instruction_changes(self):
        root=Path(__file__).resolve().parents[2]
        old=ast.parse((root/'experiments/round1_hyperagents/proposals/step2a/official_meta_agent.py.txt').read_text())
        new=ast.parse((root/'official_meta_agent.py').read_text())
        def instruction(tree):
            return next(n for n in ast.walk(tree) if isinstance(n,ast.Assign)
                and any(isinstance(t,ast.Name) and t.id=='instruction' for t in n.targets))
        assignment=instruction(new);values={'repo_path':'/workspace','eval_path':'/eval_history','iterations_left':15}
        rendered=''.join(n.value if isinstance(n,ast.Constant) else str(values[n.value.id]) for n in assignment.value.values)
        template=(root/'approved_prompt.txt').read_text()
        self.assertEqual(rendered,template.format(**values))
        assignment.value=instruction(old).value
        self.assertEqual(ast.dump(new,include_attributes=False),ast.dump(old,include_attributes=False))

    def test_exact_same_role_prefix_without_role_or_parameter_changes(self):
        for role,alias in [('coach_meta','coach_qwen'),('solver_task','solver_qwen')]:
            with self.subTest(role=role),tempfile.TemporaryDirectory() as d:
                rpc=FakeRPC();s=start(rpc,Path(d)/'proxy',role,'synthetic',{'generation_id':0},alias,8)
                try:
                    body={'model':'openai/'+alias,'messages':[{'role':'user','content':'synthetic'}],'temperature':0}
                    self.assertEqual(send(s,body)[0],200)
                    self.assertEqual(rpc.calls,[({**body,'model':alias},role,'openai/'+alias)])
                finally:s.shutdown();s.server_close()
    def test_cross_role_unmapped_legacy_prefix_and_nested_prefix_stay_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            rpc=FakeRPC();s=start(rpc,Path(d)/'proxy','coach_meta','synthetic',{'generation_id':0},'coach_qwen',85)
            hashes=[]
            try:
                for model in ['solver_qwen','openai/solver_qwen','openai/gpt-4o','claude-4-sonnet-genai','openai/openai/coach_qwen']:
                    status,data=send(s,{'model':model,'messages':[{'role':'user','content':'private-synthetic-text'}]})
                    self.assertEqual(status,400);hashes.append(hashlib.sha256(data).hexdigest())
                self.assertFalse(rpc.calls)
                rows=[json.loads(l) for l in (Path(d)/'policy_rejections.jsonl').read_text().splitlines()]
                self.assertEqual([r['request_sha256'] for r in rows],hashes)
                self.assertTrue(all(set(r)=={'category','requested_model','request_sha256'} for r in rows))
                self.assertNotIn('private-synthetic-text',json.dumps(rows))
            finally:s.shutdown();s.server_close()
    def test_http_86_and_solver_9_are_blocked_before_rpc(self):
        for role,alias,n in [('coach_meta','coach_qwen',85),('solver_task','solver_qwen',8)]:
            with self.subTest(role=role),tempfile.TemporaryDirectory() as d:
                rpc=FakeRPC();s=start(rpc,Path(d)/'proxy',role,'synthetic',{'generation_id':0},alias,41 if role=='coach_meta' else 8)
                try:
                    for _ in range(n):self.assertEqual(send(s,{'model':alias,'messages':[]})[0],200)
                    self.assertEqual(send(s,{'model':alias,'messages':[]})[0],429);self.assertEqual(len(rpc.calls),n)
                finally:s.shutdown();s.server_close()

if __name__=='__main__':unittest.main()
