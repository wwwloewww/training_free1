"""Regressions for actual transport and normal-container cleanup failures."""
import io
import json
from email.message import Message
from pathlib import Path
import subprocess
import tempfile
import unittest
import urllib.error
from unittest.mock import patch
from infra.proxy.service import Proxy
from experiments.round1_hyperagents.stage1b_prepare import POLICY
from experiments.round1_hyperagents.stage1b_runtime import Runtime
from infra.proxy.rate_gate import RateGate,RateBoundExceedsQuota
from experiments.round1_hyperagents.stage1b_replay_driver import ReplayRPC
import hashlib
import http.client
import socket
from concurrent.futures import ThreadPoolExecutor
from experiments.round1_hyperagents.stage1b_rpc import RPC,start
from experiments.round1_hyperagents.stage1b_reconcile_audit import canonical_usage,match


class HTTPFailureTests(unittest.TestCase):
    def test_error_status_request_id_and_body_survive_without_inventing_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Proxy('fixture','fixture',{'solver_qwen':'qwen3.6-plus-2026-04-02'},Path(directory),POLICY,budget=80000000,stage='1B')
            headers=Message();headers['x-request-id']='provider-fixture';headers['retry-after']='30'
            error=urllib.error.HTTPError('fixture',429,'fixture rejection',headers,
                io.BytesIO(b'{"error":{"code":"Throttling.AllocationQuota","message":"Synthetic"}}'))
            def reject(body):raise error
            p.provider=reject
            body={'model':'solver_qwen','messages':[{'role':'user','content':'Synthetic'}]}
            with self.assertRaises(urllib.error.HTTPError):p.dispatch(body,'solver_task','fixture')
            row=p.ledger.export()[0];self.assertEqual(row['state'],'pending');self.assertIsNone(row['used'])
            saved=json.loads((Path(directory)/'http_failures'/(row['request_id']+'.json')).read_text())
            self.assertEqual(saved['http_status'],429);self.assertEqual(saved['provider_request_id'],'provider-fixture')
            self.assertIsNone(saved['usage'])
            event=json.loads(p.audit.read_text().splitlines()[-1]);self.assertEqual(event['upstream_error_code'],'Throttling.AllocationQuota')
            self.assertEqual(event['upstream_http_status'],429)
            with self.assertRaisesRegex(RuntimeError,'seed_infrastructure_stopped'):p.dispatch(body,'solver_task','fixture')

    def test_closed_failed_request_can_be_replaced_once_while_full_unknown_reservation_remains(self):
        with tempfile.TemporaryDirectory() as directory:
            cfg={'solver_qwen':'qwen3.6-plus-2026-04-02'}
            p=Proxy('fixture','fixture',cfg,Path(directory),POLICY,budget=80000000,stage='1B')
            error=urllib.error.HTTPError('fixture',429,'fixture',Message(),io.BytesIO(b'{"error":{"code":"fixture"}}'))
            def fail(body):raise error
            p.provider=fail;body={'model':'solver_qwen','messages':[{'role':'user','content':'Synthetic'}]}
            with self.assertRaises(urllib.error.HTTPError):p.dispatch(body,'solver_task','original')
            ident=p.ledger.export()[0]['request_id'];p.ledger.db.close()
            recovered=Proxy('fixture','fixture',cfg,Path(directory),POLICY,budget=80000000,stage='1B',retained_pending_ids=[ident])
            recovered.provider=lambda b:{'model':'fixture','choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'accept'}}],
                'usage':{'prompt_tokens':2,'completion_tokens':1,'total_tokens':3}}
            recovered.dispatch(body,'solver_task','replacement',context={'replacement_of':ident})
            rows=recovered.ledger.export();self.assertEqual(rows[0]['state'],'pending');self.assertIsNone(rows[0]['used'])
            self.assertEqual(rows[1]['replacement_of'],ident);self.assertEqual(rows[1]['used'],3)
            self.assertEqual(sum(r['used'] if r['state']=='settled' else r['reserved'] for r in rows),300003)
            with self.assertRaises(ValueError):recovered.dispatch(body,'solver_task','duplicate',context={'replacement_of':ident})
            self.assertEqual(len(recovered.ledger.export()),2)


class ContainerCleanupTests(unittest.TestCase):
    def runtime(self,root):
        rt=object.__new__(Runtime);rt.root=Path(root);rt.uid=10001;rt.name='fixture';rt.engine=lambda:['fixture-engine'];return rt

    def test_normal_auto_removed_container_never_issues_redundant_rm(self):
        class Process:
            stdout=io.BytesIO(b'fixture output');stderr=io.BytesIO();returncode=0
            def poll(self):return 0
        with tempfile.TemporaryDirectory() as directory,patch('experiments.round1_hyperagents.stage1b_runtime.subprocess.Popen',return_value=Process()),patch('experiments.round1_hyperagents.stage1b_runtime.subprocess.run') as run:
            result=self.runtime(directory).container('normal',[],['fixture'])
            self.assertEqual(result['exit_code'],0);self.assertIsNone(result['cleanup_error']);run.assert_not_called()

    def test_timed_out_cleanup_is_reported_without_masking_execution_result(self):
        class Process:
            stdout=io.BytesIO();stderr=io.BytesIO();returncode=None
            def poll(self):return self.returncode
            def wait(self,timeout=None):self.returncode=-9;return -9
        with tempfile.TemporaryDirectory() as directory,patch('experiments.round1_hyperagents.stage1b_runtime.subprocess.Popen',return_value=Process()),patch('experiments.round1_hyperagents.stage1b_runtime.subprocess.run',side_effect=subprocess.TimeoutExpired('fixture-rm',180)):
            result=self.runtime(directory).container('timeout',[],['fixture'],timeout=-1)
            self.assertEqual(result['error'],'actor_wall_timeout');self.assertEqual(result['cleanup_error'],'container_cleanup_timeout')

    def test_reuse_completed_case_rejects_changed_input_or_source(self):
        from types import SimpleNamespace
        from experiments.round1_hyperagents.firewall import snapshot,hashes
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source';source.mkdir();(source/'task_agent.py').write_text('x=1\n')
            case=root/'previous';case.mkdir();ident='fixture';rows=[{'question_id':ident,'text':'Synthetic'}]
            key=hashlib.sha256(ident.encode()).hexdigest()[:20];item=case/'items'/key/'input/item.json';item.parent.mkdir(parents=True)
            item.write_text(json.dumps({'source_hashes':hashes(snapshot(source)),'item':{'id':ident,'inputs':'Synthetic'}}))
            (case/'context.json').write_text(json.dumps({'generation_id':0,'split':'train','question_ids':[ident]}))
            (case/'predictions.json').write_text(json.dumps([{'id':ident,'prediction':'accept','status':'completed'}]))
            (case/'summary.json').write_text(json.dumps({'n':1,'accuracy':1.0}))
            rt=self.runtime(root);rt.out=root/'new';(rt.out/'evaluations').mkdir(parents=True)
            rt.formatter=SimpleNamespace(format_input_dict=lambda r:r['text'])
            with patch.object(rt,'container',side_effect=AssertionError('Completed answers cannot be rerun')):
                result=rt.reuse_completed_case(source,rows,0,'train','g0-train',case)
                self.assertEqual(result[0]['accuracy'],1.0)
                (source/'task_agent.py').write_text('x=2\n')
                with self.assertRaises(AssertionError):rt.reuse_completed_case(source,rows,0,'train','tampered',case)
                self.assertFalse((rt.out/'evaluations/tampered').exists())

    def test_partial_evaluation_preserves_completed_answers_and_model_failures(self):
        from types import SimpleNamespace
        from experiments.round1_hyperagents.firewall import snapshot,hashes
        import threading
        for prior_status in ('completed','actor_process_error'):
            with self.subTest(prior_status=prior_status),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);source=root/'source';source.mkdir();(source/'task_agent.py').write_text('x=1\n')
                previous=root/'previous';previous.mkdir();rows=[{'question_id':i,'text':i} for i in ('old','missing')]
                (previous/'context.json').write_text(json.dumps({'generation_id':2,'split':'train','question_ids':['old','missing']}))
                old={'id':'old','status':prior_status,'prediction':'accept' if prior_status=='completed' else None,
                     'valid_label':prior_status=='completed','usage':{'provider_requests':1,'confirmed_tokens':4}}
                for ident,result in (('old',old),('missing',{'status':'infrastructure_error'})):
                    key=hashlib.sha256(ident.encode()).hexdigest()[:20];folder=previous/'items'/key;(folder/'input').mkdir(parents=True)
                    (folder/'result.json').write_text(json.dumps(result))
                    (folder/'input/item.json').write_text(json.dumps({'source_hashes':hashes(snapshot(source)),
                        'item':{'id':ident,'inputs':ident}}))
                rt=self.runtime(root);rt.out=root/'new';rt.out.mkdir();rt.config={'question_concurrency':2}
                rt.rpc=SimpleNamespace(exhausted=threading.Event(),failed=threading.Event())
                rt.formatter=SimpleNamespace(format_input_dict=lambda r:r['text'])
                fresh={'id':'missing','status':'completed','prediction':'reject','valid_label':True,
                       'usage':{'provider_requests':1,'confirmed_tokens':6}}
                with patch.object(rt,'question',return_value=fresh) as question,patch.object(rt,'grade',return_value={'overall_accuracy':.5,'total_correct':1}):
                    summary,predictions=rt.evaluate(source,rows,2,'train','g2-train-remaining',previous)
                self.assertEqual(question.call_count,1);self.assertEqual(question.call_args.args[1]['question_id'],'missing')
                self.assertEqual(predictions[0],old);self.assertEqual(summary['mean_solver_calls_per_task'],1)
                self.assertEqual(summary['mean_solver_tokens_per_task'],5)


class TrafficGateTests(unittest.TestCase):
    def gate(self):
        self.now=1000
        return RateGate({'fixture':{'request_limit':60,'request_limit_period':6,'usage_limit':100,
            'usage_limit_field':'total_tokens','usage_limit_period':30}},clock=lambda:self.now)

    def test_inflight_upper_bounds_and_exact_settlements_share_one_window(self):
        gate=self.gate();first=gate.try_acquire('fixture',40);second=gate.try_acquire('fixture',40)
        self.assertIsNone(gate.try_acquire('fixture',40))
        gate.finish(first,actual=3);self.assertIsNotNone(gate.try_acquire('fixture',40))
        gate.finish(second,actual=4)
        self.assertLessEqual(sum(r['amount'] for r in gate.entries.values()),100)

    def test_unknown_traffic_is_not_expired_or_assumed_zero(self):
        gate=self.gate();first=gate.try_acquire('fixture',100);gate.finish(first)
        self.now+=1000;self.assertIsNone(gate.try_acquire('fixture',1))
        self.assertEqual(gate.entries[first]['amount'],100)

    def test_terminal_http_error_retains_upper_for_full_window(self):
        gate=self.gate();first=gate.try_acquire('fixture',100);gate.finish(first,terminal=True)
        self.now+=29;self.assertIsNone(gate.try_acquire('fixture',1))
        self.now+=1;self.assertIsNotNone(gate.try_acquire('fixture',100))

    def test_larger_than_verified_window_is_rejected_without_dispatch(self):
        gate=self.gate()
        with self.assertRaises(RateBoundExceedsQuota):gate.try_acquire('fixture',101)

    def test_large_wire_bound_is_serialized_without_being_falsely_charged_as_measured_usage(self):
        gate=self.gate();gate.allow_serialized_oversized=True
        active=gate.try_acquire('fixture',40)
        self.assertIsNone(gate.try_acquire('fixture',150))
        gate.finish(active,actual=3);self.now+=30
        large=gate.try_acquire('fixture',150);self.assertIsNotNone(large)
        self.assertIsNone(gate.try_acquire('fixture',1));self.assertIsNone(gate.try_acquire('fixture',150))
        self.assertEqual(gate.entries[large]['upper'],150)
        gate.finish(large,actual=20)
        self.assertEqual(gate.entries[large]['amount'],20)
        self.assertIsNotNone(gate.try_acquire('fixture',50))

    def test_older_large_request_cannot_be_starved_by_new_small_requests(self):
        import threading,time
        gate=self.gate();active=gate.try_acquire('fixture',50)
        order=[];large_cancel=threading.Event()
        def acquire_large():
            permit=gate.acquire('fixture',100,large_cancel.is_set)
            order.append('large');gate.finish(permit,actual=0)
        thread=threading.Thread(target=acquire_large);thread.start()
        deadline=time.monotonic()+2
        while not gate.waiters['fixture'] and time.monotonic()<deadline:time.sleep(.001)
        self.assertTrue(gate.waiters['fixture'])
        self.assertIsNone(gate.try_acquire('fixture',1))
        gate.finish(active,actual=0);thread.join(timeout=2)
        self.assertFalse(thread.is_alive());self.assertEqual(order,['large'])
        self.assertIsNotNone(gate.try_acquire('fixture',1))


class ExactReplayTests(unittest.TestCase):
    def test_exact_response_is_reused_once_and_altered_request_never_dispatches(self):
        body={'model':'solver_qwen','messages':[{'role':'user','content':'Synthetic'}]}
        records={'fixture-question':{'body_sha256':hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest(),
            'get':'https://fixture.invalid/cached','request_id':'original-id','total_tokens':3}}
        context={'question_id':'fixture-question','generation_id':0,'split':'train'}
        envelope={'status':200,'payload':{'usage':{'total_tokens':3}},
            'accounting':{'state':'settled','request_id':'original-id','usage':{'total_tokens':3}}}
        rpc=ReplayRPC(records)
        with patch.object(rpc.opener,'open',return_value=io.BytesIO(json.dumps(envelope).encode())) as open:
            self.assertEqual(rpc.call(body,'solver_task','fixture',context,None),envelope)
            with self.assertRaises(AssertionError):rpc.call(body,'solver_task','fixture',context,None)
            self.assertEqual(open.call_count,1)
        fresh=ReplayRPC(records)
        with patch.object(fresh.opener,'open') as open:
            with self.assertRaises(AssertionError):fresh.call({**body,'temperature':1},'solver_task','fixture',context,None)
            open.assert_not_called();self.assertFalse(fresh.calls)

    def test_continuation_rpc_reuses_original_identity_without_consuming_a_new_slot(self):
        body={'model':'solver_qwen','messages':[{'role':'user','content':'Synthetic'}]}
        context={'question_id':'fixture','generation_id':0,'split':'train'}
        envelope={'status':200,'payload':{},'accounting':{'state':'settled','request_id':'original','usage':{'total_tokens':3}}}
        cfg={'seed':42,'slots':[],'start_slot':10,'replay_by_question':{'fixture':{
            'body_sha256':hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest(),
            'get':'https://fixture.invalid/response','request_id':'original','original_slot':2}}}
        with tempfile.TemporaryDirectory() as directory:
            rpc=RPC(cfg,Path(directory)/'audit.jsonl')
            with patch.object(rpc.opener,'open',return_value=io.BytesIO(json.dumps(envelope).encode())):
                self.assertEqual(rpc.call(body,'solver_task','fixture',context,None),envelope)
            self.assertEqual(rpc.slot,10)
            with self.assertRaises(AssertionError):rpc.call(body,'solver_task','fixture',context,None)
            saved=json.loads(rpc.audit_path.read_text());self.assertTrue(saved['exact_response_replay'])
            self.assertEqual(saved['accounting']['request_id'],'original')

    def test_validation_response_is_replayed_without_provider_dispatch(self):
        body={'model':'solver_qwen','messages':[{'role':'user','content':'Synthetic validation'}]}
        context={'question_id':'validation-fixture','generation_id':0,'split':'val'}
        envelope={'status':200,'payload':{},'accounting':{'state':'settled','request_id':'original-val','usage':{'total_tokens':3}}}
        cfg={'seed':42,'slots':[],'start_slot':100,'replay_by_question':{'validation-fixture':{
            'body_sha256':hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest(),
            'get':'https://fixture.invalid/response','request_id':'original-val','original_slot':50}}}
        with tempfile.TemporaryDirectory() as directory:
            rpc=RPC(cfg,Path(directory)/'audit.jsonl')
            with patch.object(rpc.opener,'open',return_value=io.BytesIO(json.dumps(envelope).encode())):
                self.assertEqual(rpc.call(body,'solver_task','fixture',context,None),envelope)
            self.assertEqual(rpc.slot,100)
            self.assertEqual(json.loads(rpc.audit_path.read_text())['split'],'val')

    def test_prior_failed_dispatch_consumes_one_of_the_eight_question_calls(self):
        class Fixture:
            def __init__(self):self.calls=0;self.lock=__import__('threading').Lock()
            def call(self,*args):
                with self.lock:self.calls+=1;ident='fresh-'+str(self.calls)
                return {'status':200,'payload':{},'accounting':{'state':'settled','request_id':ident,
                    'usage':{'total_tokens':3}}}
        with tempfile.TemporaryDirectory() as directory:
            rpc=Fixture();folder=Path(directory)/'gate'
            server=start(rpc,folder,'solver_task','fixture',{},'solver_qwen',7,
                prior_accounting=[{'state':'pending','request_id':'prior-failed','reserved':300000,'usage':None}])
            def call(i):
                sock=socket.socket(socket.AF_UNIX);sock.connect(str(folder.resolve()/'gateway.sock'))
                con=http.client.HTTPConnection('localhost');con.sock=sock
                con.request('POST','/v1/chat/completions',json.dumps({'model':'solver_qwen','messages':[]}))
                response=con.getresponse();response.read();status=response.status;con.close();return status
            try:
                with ThreadPoolExecutor(max_workers=8) as pool:statuses=list(pool.map(call,range(8)))
                self.assertEqual(statuses.count(200),7);self.assertEqual(statuses.count(429),1)
                self.assertEqual(server.snapshot()['provider_requests'],8);self.assertEqual(rpc.calls,7)
                self.assertEqual(server.snapshot()['prior_unknown_reserved_tokens'],300000)
                self.assertEqual(server.snapshot()['prior_unknown_usage_requests'],1)
                self.assertEqual(server.snapshot()['unknown_usage_requests'],0)
            finally:server.shutdown();server.server_close()


class ProviderAuditTests(unittest.TestCase):
    def test_missing_usage_never_becomes_zero(self):
        with self.assertRaises(AssertionError):canonical_usage({'usage':{'input_tokens':0,'output_tokens':0}})

    def test_complete_overlapping_all_zero_audit_has_unambiguous_billing(self):
        unknown=[{'request_id':'c'+str(i),'timestamp_utc':'2026-12-08T05:01:15+00:00',
                  'mapped_model':'fixture-model'} for i in range(2)]
        failures={r['request_id']:{'error_type':'HTTPError','partial_transport':None,'latency_ms':4000} for r in unknown}
        records=[{'request_id':'p'+str(i),'apikey_id':'fixture-key-id','workspace_id':'fixture-space',
            'status_code':429,'model':'fixture-model','start_time':'2026-12-08 13:01:16',
            'usage':{'input_tokens':0,'output_tokens':0,'total_tokens':0}} for i in range(2)]
        decisions=match(unknown,records,failures)
        self.assertEqual(len(decisions),2)
        self.assertTrue(all(d['usage']['total_tokens']==0 for d in decisions.values()))
        self.assertTrue(all(len(d['possible_provider_request_ids'])==2 for d in decisions.values()))
        records[1]['usage']={'input_tokens':1,'output_tokens':0,'total_tokens':1}
        with self.assertRaises(AssertionError):match(unknown,records,failures)


if __name__=='__main__':unittest.main()
