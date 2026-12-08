"""Stage1B scientific gates, host-enforced budgets, and non-executable auditing."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import io
import tempfile
import threading
import unittest
from unittest.mock import patch
from infra.proxy.service import Proxy
from infra.proxy.ledger import BudgetExhausted
from infra.proxy.request_bounds import request_bound
from experiments.round1_hyperagents.stage1b_prepare import POLICY
from experiments.round1_hyperagents.stage1b_rules import balanced_screen,screen_passed,select_it
from experiments.round1_hyperagents.stage1b_assets import classify
from experiments.round1_hyperagents.stage1b_rpc import start
from experiments.round1_hyperagents.stage1b_runtime import output_guard,Runtime
from experiments.round1_hyperagents.firewall import snapshot
from infra.proxy import stage1b_coordinator as coordinator
from infra.proxy.rate_gate import RateQueueExpired


BODY={'model':'solver_qwen','messages':[{'role':'user','content':'Synthetic only'}],'temperature':.7,'max_tokens':16}
ALIASES={'solver_qwen':'qwen3.6-plus-2026-04-02','coach_qwen':'qwen4-max'}


def fixture():
    return {'model':'fixture','choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'OK'}}],
            'usage':{'prompt_tokens':2,'completion_tokens':1,'total_tokens':3}}


class Stage1BBudgetTests(unittest.TestCase):
    def test_independent_80m_ledgers_frozen_temperature_and_historical_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            proxies=[Proxy('fixture','fixture',ALIASES,Path(directory)/str(i),POLICY,budget=80000000,stage='1B') for i in range(3)]
            sent=[]
            for proxy in proxies:proxy.provider=lambda body:(sent.append(body) or fixture())
            p=proxies[0]
            rid=p.ledger.reserve(79700001,{'run_id':'synthetic-budget-fill'})
            p.ledger.settle(rid,{'prompt_tokens':79700000,'completion_tokens':1,'total_tokens':79700001})
            with self.assertRaises(BudgetExhausted):p.dispatch(BODY,'solver_task','synthetic')
            self.assertFalse(sent)
            for i,p in enumerate(proxies[1:],43):p.dispatch(BODY,'solver_task','synthetic',seed=i)
            self.assertEqual([x['temperature'] for x in sent],[0,0])
            self.assertEqual([x.ledger.budget for x in proxies],[80000000]*3)
            self.assertEqual([sum(r['used'] or 0 for r in p.ledger.export()) for p in proxies],[79700001,3,3])
            self.assertEqual(proxies[1].ledger.export()[0]['stage'],'1B')
            self.assertIsNone(proxies[1].ledger.export()[0]['cached_tokens'])
            with self.assertRaises(ValueError):Proxy('fixture','fixture',stage='1B',budget=80000000)
            with self.assertRaises(ValueError):Proxy('fixture','fixture',root='work/probe',stage='1B',budget=80000000)

    def test_dynamic_reservation_grows_for_long_text_instead_of_under_reserving(self):
        model=ALIASES['solver_qwen'];policy=POLICY[model]
        self.assertEqual(request_bound(BODY,model,policy),300000)
        long={**BODY,'messages':[{'role':'user','content':'x'*800000}]}
        value=request_bound(long,model,policy)
        self.assertGreater(value,300000);self.assertLessEqual(value,991808+81920+16)
        self.assertEqual(38000000//300000,126)  # A 32-call window remains funded at 38M.

    def test_hard_stop_latches_before_smaller_requests_and_unknown_stops_new_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/'budget';p=Proxy('fixture','fixture',ALIASES,root,POLICY,budget=80000000,stage='1B')
            rid=p.ledger.reserve(79600000,{'run_id':'synthetic'})
            p.ledger.settle(rid,{'prompt_tokens':79599999,'completion_tokens':1,'total_tokens':79600000})
            p.provider=lambda body:self.fail('No request may pass the latched hard stop')
            long={**BODY,'messages':[{'role':'user','content':'x'*800000}]}
            with self.assertRaises(BudgetExhausted):p.dispatch(long,'solver_task','synthetic')
            with self.assertRaises(BudgetExhausted):p.dispatch(BODY,'solver_task','synthetic')
            p.ledger.db.close()
            resumed=Proxy('fixture','fixture',ALIASES,root,POLICY,budget=80000000,stage='1B')
            with self.assertRaises(BudgetExhausted):resumed.dispatch(BODY,'solver_task','synthetic')
            q=Proxy('fixture','fixture',ALIASES,Path(directory)/'unknown',POLICY,budget=80000000,stage='1B')
            calls=[]
            def fail(body):calls.append(1);raise TimeoutError('Synthetic unknown response')
            q.provider=fail
            with self.assertRaises(TimeoutError):q.dispatch(BODY,'solver_task','synthetic')
            with self.assertRaisesRegex(RuntimeError,'seed_infrastructure_stopped'):q.dispatch(BODY,'solver_task','synthetic')
            self.assertEqual(calls,[1]);self.assertEqual(len(q.ledger.export()),1)

    def test_crash_after_response_journal_recovers_exact_usage_without_provider_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);p=Proxy('fixture','fixture',ALIASES,root,POLICY,budget=80000000,stage='1B')
            calls=[];p.provider=lambda body:(calls.append(1) or fixture())
            with patch.object(p.ledger,'settle',side_effect=SystemExit('synthetic crash')):
                with self.assertRaises(SystemExit):p.dispatch(BODY,'solver_task','synthetic',context={'rpc_slot':'s1:00000'})
            self.assertEqual(p.ledger.export()[0]['state'],'pending')
            p.ledger.db.close()
            recovered=Proxy('fixture','fixture',ALIASES,root,POLICY,budget=80000000,stage='1B')
            self.assertEqual(recovered.ledger.export()[0]['used'],3)
            self.assertEqual(calls,[1])

    def test_coordinator_journal_replay_and_invalid_context_do_not_resample(self):
        class Store:
            def __init__(self):self.objects={}
            def object_exists(self,key):return key in self.objects
            def get_object(self,key):return io.BytesIO(self.objects[key])
            def put_object(self,key,value):self.objects[key]=value
        with tempfile.TemporaryDirectory() as directory:
            store=Store();prefix=coordinator.PREFIX+'stage1b/synthetic/s1/rpc/'
            plan={'name':'s1','seed':42,'run_id':'stage1b-synthetic-s1','rpc_prefix':prefix,'aliases':ALIASES,'model_policy':POLICY}
            payload={'role':'solver_task','seed':42,'run_id':plan['run_id']+'-g0-train','body':BODY,
                     'context':{'generation_id':0,'split':'train','question_id':'synthetic'}}
            key=prefix+'requests/00000.json';store.objects[key]=json.dumps(payload).encode();calls=[]
            with patch.object(coordinator,'bucket',return_value=store):
                first=coordinator.SeedService(plan,Path(directory),('fixture','fixture'))
                first.proxy.provider=lambda body:(calls.append(1) or fixture())
                self.assertEqual(first.handle(key),200)
                (Path(directory)/'responses/00000.json').unlink();del store.objects[prefix+'responses/00000.json']
                first.proxy.ledger.db.close()
                resumed=coordinator.SeedService(plan,Path(directory),('fixture','fixture'))
                resumed.proxy.provider=lambda body:(calls.append(1) or fixture())
                self.assertEqual(resumed.handle(key),200)
                self.assertEqual(calls,[1])
                bad=prefix+'requests/00001.json';store.objects[bad]=json.dumps({**payload,'seed':43}).encode()
                self.assertEqual(resumed.handle(bad),400)
                self.assertEqual(json.loads(store.objects[prefix+'responses/00001.json'])['payload']['error']['code'],'trusted_rpc_context_rejected')
                self.assertEqual(len(resumed.proxy.ledger.export()),1)

    def test_queue_segment_renewal_never_retries_or_duplicates_a_provider_call(self):
        class Store:
            def __init__(self):self.objects={}
            def object_exists(self,key):return key in self.objects
            def get_object(self,key):return io.BytesIO(self.objects[key])
            def put_object(self,key,value):self.objects[key]=value
        class Gate:
            def __init__(self):self.calls=0
            def acquire(self,*args):
                self.calls+=1
                if self.calls==1:raise RateQueueExpired('Synthetic pre-dispatch expiry')
                return 'permit'
            def finish(self,*args):pass
        with tempfile.TemporaryDirectory() as directory:
            store=Store();prefix=coordinator.PREFIX+'stage1b/synthetic-queue/s1/rpc/'
            plan={'name':'s1','seed':42,'run_id':'stage1b-synthetic-s1','rpc_prefix':prefix,'aliases':ALIASES,'model_policy':POLICY}
            key=prefix+'requests/00000.json';store.objects[key]=json.dumps({'role':'solver_task','seed':42,
                'run_id':plan['run_id']+'-g1-train','body':BODY,
                'context':{'generation_id':1,'split':'train','question_id':'synthetic'}}).encode()
            gate=Gate();calls=[]
            with patch.object(coordinator,'bucket',return_value=store):
                service=coordinator.SeedService(plan,Path(directory),('fixture','fixture'),gate)
                service.proxy.provider=lambda body:(calls.append(1) or fixture())
                self.assertEqual(service.handle(key),200)
                self.assertEqual(gate.calls,2);self.assertEqual(calls,[1]);self.assertEqual(len(service.proxy.ledger.export()),1)
                self.assertEqual(service.handle(key),200);self.assertEqual(calls,[1])


class Stage1BScientificRulesTests(unittest.TestCase):
    def test_balanced_fixed_screen_and_threshold_boundary(self):
        rows=[{'question_id':str(i),'outcome':'accept' if i<25 else 'reject'} for i in range(50)]
        chosen=balanced_screen(rows)
        self.assertEqual(chosen,balanced_screen(list(reversed(rows))))
        self.assertEqual(sum(r['outcome']=='accept' for r in chosen),5)
        self.assertTrue(screen_passed({'n':10,'accuracy':.4,'valid_label_rate':.8}))
        self.assertFalse(screen_passed({'n':10,'accuracy':.3,'valid_label_rate':1}))
        self.assertFalse(screen_passed({'n':10,'accuracy':.6,'valid_label_rate':.7}))

    def test_only_explicit_meta_change_is_eligible_and_ties_choose_earliest(self):
        def tree(**values):return {name:(value.encode(),0o644) for name,value in values.items()}
        base=tree(**{'task_agent.py':'import agent.runtime\n','meta_agent.py':'import agent.runtime\n','agent/runtime.py':'x=1\n'})
        shared={**base,'agent/runtime.py':(b'x=2\n',0o644)}
        self.assertFalse(classify(base,shared)['eligible_explicit_meta_change'])
        meta_only_shared={**base,'task_agent.py':(b'x=1\n',0o644),'agent/runtime.py':(b'x=2\n',0o644)}
        self.assertFalse(classify(base,meta_only_shared)['eligible_explicit_meta_change'])
        comment={**base,'meta_agent.py':(b'# documentation only\nimport agent.runtime\n',0o644)}
        self.assertFalse(classify(base,comment)['eligible_explicit_meta_change'])
        changed={**base,'meta_agent.py':(b'import meta_helper\nimport agent.runtime\n',0o644),'meta_helper.py':(b'instruction="Improve"\n',0o644)}
        attribution=classify(base,changed)
        self.assertTrue(attribution['eligible_explicit_meta_change'])
        self.assertEqual(attribution['groups']['meta_side'],['meta_agent.py','meta_helper.py'])
        rows=[{'generation_id':1,'valid_parent':True,'source_val_accuracy':1.,'eligible_explicit_meta_change':False},
              {'generation_id':4,'valid_parent':True,'source_val_accuracy':.7,'eligible_explicit_meta_change':True},
              {'generation_id':2,'valid_parent':True,'source_val_accuracy':.7,'eligible_explicit_meta_change':True}]
        self.assertEqual(select_it(rows)['generation_id'],2)
        self.assertIsNone(select_it(rows[:1]))


class Stage1BHostGuardTests(unittest.TestCase):
    def test_long_nebula_paths_use_short_socket_mount_and_clean_up(self):
        with tempfile.TemporaryDirectory() as directory:
            proxy=Path(directory)/('x'*80)/'proxy'
            server=start(None,proxy,'solver_task','fixture',{},'solver_qwen',8)
            try:
                self.assertTrue(proxy.is_symlink())
                target=proxy.resolve();self.assertLess(len(str(target/'gateway.sock')),90)
                sock=socket.socket(socket.AF_UNIX);sock.connect(str(target/'gateway.sock'));sock.close()
            finally:server.shutdown();server.server_close()
            self.assertFalse(proxy.exists());self.assertFalse(target.exists())

    def test_eight_call_cap_is_atomic_and_violation_is_latched(self):
        class RPC:
            def __init__(self):self.calls=0;self.lock=threading.Lock()
            def call(self,*args):
                with self.lock:self.calls+=1;rid=str(self.calls)
                return {'status':200,'payload':fixture(),'accounting':{'request_id':rid,'state':'settled','usage':fixture()['usage']}}
        with tempfile.TemporaryDirectory() as directory:
            rpc=RPC();server=start(rpc,directory,'solver_task','fixture',{'generation_id':1,'split':'screen','question_id':'fixture'},'solver_qwen',8)
            def call(i):
                sock=socket.socket(socket.AF_UNIX);sock.connect(str(Path(directory)/'gateway.sock'))
                con=http.client.HTTPConnection('localhost');con.sock=sock
                con.request('POST','/v1/chat/completions',json.dumps(BODY),{'Content-Type':'application/json'})
                result=con.getresponse();result.read();status=result.status;con.close();return status
            try:
                with ThreadPoolExecutor(max_workers=16) as pool:statuses=list(pool.map(call,range(16)))
                self.assertEqual(statuses.count(200),8);self.assertEqual(statuses.count(429),8)
                self.assertEqual(rpc.calls,8);self.assertEqual(server.snapshot()['blocked_requests'],8)
            finally:server.shutdown();server.server_close()

    def test_host_output_symlink_and_fifo_never_follow_or_block(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);outside=root/'private';outside.write_text('synthetic secret')
            out=root/'output';out.mkdir();(out/'trace.md').symlink_to(outside);os.mkfifo(out/'result.json')
            violations=output_guard(out)
            self.assertEqual(set(violations),{'trace.md','result.json'})
            self.assertEqual(outside.read_text(),'synthetic secret')
            candidate=root/'candidate';candidate.mkdir();os.mkfifo(candidate/'helper.py')
            with self.assertRaises(ValueError):snapshot(candidate)

    def test_validation_details_do_not_enter_coach_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);rt=object.__new__(Runtime);rt.out=root
            rt.rows={'train':[{'question_id':'train','outcome':'reject','paper_text':'training'}],
                     'val':[{'question_id':'val','outcome':'accept','paper_text':'validation secret'}]}
            rt.formatter=type('Formatter',(),{'format_input_dict':staticmethod(lambda row:{'paper_text':row['paper_text']})})
            for split in ('train','val'):
                case=root/'evaluations'/split;case.mkdir(parents=True)
                (case/'context.json').write_text(json.dumps({'split':split}))
                key=hashlib.sha256(split.encode()).hexdigest()[:20];folder=case/'items'/key/'output';folder.mkdir(parents=True)
                (folder/'trace.md').write_text('training trace' if split=='train' else 'validation secret')
            history=root/'history';history.mkdir()
            train={'case':'evaluations/train','n':1,'accuracy':0.,'correct':0,'valid_label_rate':1.,'mean_solver_calls_per_task':1.,'mean_solver_tokens_per_task':3.}
            val={**train,'case':'evaluations/val','accuracy':1.,'correct':1}
            rt.publish_history('1',train,[{'id':'train','prediction':'accept'}],val,history,rt.rows['train'])
            self.assertFalse(any('validation secret' in p.read_text() for p in history.rglob('*') if p.is_file()))
            self.assertEqual(json.loads((history/'1/val_summary.json').read_text())['accuracy'],1.)
            with self.assertRaises(AssertionError):
                rt.publish_history('bad',train,[{'id':'val','prediction':'reject'}],val,history,rt.rows['val'])
