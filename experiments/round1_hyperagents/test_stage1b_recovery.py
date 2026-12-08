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


if __name__=='__main__':unittest.main()
