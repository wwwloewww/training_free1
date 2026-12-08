"""Closed SSE failures retain billing and permit one context-bound recovery."""
import io,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from infra.proxy.service import Proxy
from infra.proxy.streaming import IncompleteStream
from infra.proxy.recovery_policy import closed_response_failure
from infra.proxy import stage1b_coordinator as coordinator
from experiments.round1_hyperagents.stage1b_prepare import POLICY

BODY={'model':'solver_qwen','messages':[{'role':'user','content':'synthetic fixture only'}]}
ALIASES={'solver_qwen':'qwen3.6-plus-2026-04-02'}
def answer():return {'model':'fixture','choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'accept'}}],
    'usage':{'prompt_tokens':2,'completion_tokens':1,'total_tokens':3}}


class StreamRecoveryTests(unittest.TestCase):
    def test_provider_context_is_closed_and_headers_survive_without_inventing_usage(self):
        class Response:
            status=200;headers={'x-request-id':'provider-fixture'};closed=False
            def __enter__(self):return self
            def __exit__(self,*args):self.closed=True
            def __iter__(self):return iter([b'data: {"choices":[{"index":0,"delta":{"content":"synthetic"}}]}\n'])
        with tempfile.TemporaryDirectory() as directory:
            proxy=Proxy('https://fixture.invalid','fixture',ALIASES,Path(directory),POLICY,budget=80000000,stage='1B')
            response=Response();calls=[]
            proxy.opener=SimpleNamespace(open=lambda *a,**k:(calls.append(1) or response))
            with self.assertRaises(IncompleteStream):proxy.dispatch(BODY,'solver_task','fixture',43,
                context={'generation_id':14,'split':'val','question_id':'fixture'})
            self.assertTrue(response.closed);self.assertEqual(calls,[1])
            row=proxy.ledger.export()[0];self.assertEqual(row['state'],'pending');self.assertIsNone(row['used'])
            event=json.loads(proxy.audit.read_text().splitlines()[-1])
            self.assertTrue(closed_response_failure(event));self.assertEqual(event['upstream_http_status'],200)
            self.assertEqual(event['provider_request_id'],'provider-fixture')
            self.assertFalse(event['partial_transport']['usage_observed'])
            self.assertEqual(event['partial_transport']['partial_content_characters'],9)
            proxy.ledger.db.close()
            resumed=Proxy('fixture','fixture',ALIASES,Path(directory),POLICY,budget=80000000,stage='1B',retained_pending_ids=[row['request_id']])
            resumed.provider=lambda b:answer()
            resumed.dispatch(BODY,'solver_task','fixture',43,context={'generation_id':14,'split':'val',
                'question_id':'fixture','replacement_of':row['request_id']})
            records=resumed.ledger.export();self.assertEqual(records[0]['state'],'pending')
            self.assertEqual(sum(r['used'] if r['state']=='settled' else r['reserved'] for r in records),300003)
            with self.assertRaises(ValueError):resumed.dispatch(BODY,'solver_task','fixture',43,
                context={'replacement_of':records[1]['request_id']})
            with self.assertRaises(ValueError):resumed.dispatch(BODY,'solver_task','fixture',43,
                context={'replacement_of':row['request_id']})
            self.assertEqual(len(resumed.ledger.export()),2)

    def test_generational_replacement_requires_same_generation_question_and_body(self):
        with tempfile.TemporaryDirectory() as directory:
            prefix=coordinator.PREFIX+'stage1b/fixture-stream/';objects={};dispatches=[]
            class Store:
                def object_exists(self,key):return key in objects
                def get_object(self,key):return io.BytesIO(objects[key])
                def put_object(self,key,data):objects[key]=data
            store=Store();plan={'name':'s2','seed':43,'run_id':'fixture-s2','rpc_prefix':prefix,'aliases':ALIASES,'model_policy':POLICY}
            context={'generation_id':14,'split':'val','question_id':'fixture'}
            def payload(slot,ctx,replace=None,body=BODY):
                value={'role':'solver_task','seed':43,'run_id':'fixture-s2-g14-val','body':body,'context':ctx}
                if replace:value['replacement_of']=replace
                key=prefix+f'requests/{slot:05d}.json';objects[key]=json.dumps(value).encode();return key
            with patch.object(coordinator,'bucket',return_value=store):
                initial=coordinator.SeedService(plan,Path(directory),('fixture','fixture'))
                def fail(body):dispatches.append(1);raise IncompleteStream('synthetic closed stream')
                initial.proxy.provider=fail
                self.assertEqual(initial.handle(payload(0,context)),502)
                original=initial.proxy.ledger.export()[0]['request_id'];initial.proxy.ledger.db.close()
                resumed=coordinator.SeedService({**plan,'retained_pending_ids':[original],'replacement_request_ids':[original]},Path(directory),('fixture','fixture'))
                resumed.proxy.provider=lambda body:(dispatches.append(1) or answer())
                self.assertEqual(resumed.handle(payload(1,{**context,'generation_id':15},original)),400)
                self.assertEqual(resumed.handle(payload(2,{**context,'question_id':'different'},original)),400)
                self.assertEqual(resumed.handle(payload(3,context,original,{**BODY,'messages':[{'role':'user','content':'changed'}]})),400)
                self.assertEqual(len(dispatches),1)
                self.assertEqual(resumed.handle(payload(4,context,original)),200)
                self.assertEqual(resumed.handle(payload(5,context,original)),400)
                self.assertEqual(len(dispatches),2)
                records=resumed.proxy.ledger.export();self.assertEqual(records[0]['state'],'pending')
                self.assertEqual(records[1]['replacement_of'],original)

    def test_live_or_unrecognized_transport_failures_are_not_implicitly_retained(self):
        self.assertTrue(closed_response_failure({'error_type':'IncompleteStream','partial_transport':None}))
        self.assertTrue(closed_response_failure({'error_type':'IncompleteStream','partial_transport':{'response_closed':True}}))
        self.assertFalse(closed_response_failure({'error_type':'IncompleteStream','partial_transport':{'response_closed':False}}))
        self.assertFalse(closed_response_failure({'error_type':'IncompleteStream','partial_transport':'untrusted'}))
        self.assertFalse(closed_response_failure({'error_type':'TimeoutError','partial_transport':None}))
        self.assertFalse(closed_response_failure({'error_type':'HTTPError','partial_transport':{'usage_observed':False}}))


if __name__=='__main__':unittest.main()
