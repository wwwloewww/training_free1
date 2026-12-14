"""Rev7 source/carry/pacing/epoch contracts. Nebula Linux only."""
from pathlib import Path
import concurrent.futures
import copy
import json
import shutil
import tempfile
import threading
import time
import unittest
from .budget import Phase2BBudget,BudgetStop
from .epoch_budget import EpochBudget
from .carry_policy import FIVE,hashes,decide,qualification_zero_unknown
from .scheduler import POLICY,validate_policy,DispatchSmoother,cool_down,two_pipelines

ROOT=Path('/code/phase2b_rev8_resume')
def evidence():return json.loads((ROOT/'carried_probe_evidence.json').read_text())
def old_fixture(path,limit=100):
    b=Phase2BBudget(path,simulation_only=True,fixture_limit=limit)
    rid=b.reserve('2B-0','optimizer','qwen4-max',20,{})
    b.settle(rid,{'prompt_tokens':19,'completion_tokens':1,'total_tokens':20})
    rid=b.reserve('2B-0','optimizer','qwen4-max',30,{})
    b.unknown(rid,'historical429');rows=b.db.execute('SELECT * FROM events ORDER BY rowid').fetchall();b.db.execute('PRAGMA wal_checkpoint(TRUNCATE)');b.db.close();return rows

class Rev7Contracts(unittest.TestCase):
    def test_rev7_01_actual_five_SHA_and_archives_carry(self):
        e=evidence();d=decide(hashes(ROOT),e['archive_receipts'],e['aggregate']);self.assertEqual(hashes(ROOT),FIVE);self.assertTrue(d['E1_result_carried']);self.assertTrue(d['optional_diagnostics_carried'])
    def test_rev7_02_any_byte_drift_requires_full_E1(self):
        e=evidence()
        for name in FIVE:
            d=decide({**FIVE,name:'0'*64},e['archive_receipts'],e['aggregate']);self.assertFalse(d['E1_result_carried']);self.assertTrue(d['E1_full_probe_required']);self.assertIsNone(d['prior_solver_lock'])
    def test_rev7_03_missing_archive_or_member_proof_refuses_carry(self):
        e=evidence();self.assertFalse(decide(FIVE,[],e['aggregate'])['E1_result_carried'])
        rs=copy.deepcopy(e['archive_receipts'])
        for r in rs:r['all_member_sha256_verified']=False
        self.assertFalse(decide(FIVE,rs,e['aggregate'])['E1_result_carried'])
    def test_rev7_04_coach_never_carried_and_optional_failclosed(self):
        e=evidence();d=decide(FIVE,e['archive_receipts'],e['aggregate']);self.assertFalse(d['coach_result_carried']);self.assertTrue(d['coach_full_probe_required']);self.assertEqual(d['optional_formal_evolution'],'fail_closed_pending_human_review')
    def test_rev7_05_bad_E1_or_optional_evidence_refuses_carry(self):
        e=evidence();a=copy.deepcopy(e['aggregate']);a['solver_lock']['gate_facts']['unknown_requests']=1;self.assertFalse(decide(FIVE,e['archive_receipts'],a)['E1_result_carried'])
        a=copy.deepcopy(e['aggregate']);next(r for r in a['models'] if r.get('candidate','').startswith('optional:'))['formal_evolution']='allowed';self.assertFalse(decide(FIVE,e['archive_receipts'],a)['optional_diagnostics_carried'])
    def test_rev7_06_pacing_configuration_exact(self):
        self.assertTrue(validate_policy(POLICY));self.assertEqual(POLICY['coach_dialog_concurrency'],2);self.assertEqual(POLICY['calibration_task_concurrency'],2);self.assertEqual(POLICY['automatic_retries'],0)
        with self.assertRaises(PermissionError):validate_policy({**POLICY,'coach_dialog_concurrency':5})
    def test_rev7_07_dispatch_gap_coach_only_and_no_retry(self):
        now=[0.0];s=DispatchSmoother(2.0,clock=lambda:now[0],sleep=lambda delay:now.__setitem__(0,now[0]+delay));s.before_dispatch('qwen4-max');now[0]+=.25;s.before_dispatch('qwen3.7-plus-2026-05-26');self.assertEqual(now[0],.25);s.before_dispatch('qwen4-max');self.assertEqual(len(s.receipts),2);self.assertEqual(s.receipts[-1]['previous_dispatch_gap_seconds'],2.0)
    def test_rev7_08_thirty_second_cooldown_no_model_calls(self):
        now=[0.0];proof=cool_down(30.0,clock=lambda:now[0],sleep=lambda delay:now.__setitem__(0,now[0]+delay));self.assertEqual(proof['elapsed_seconds'],30);self.assertEqual(proof['model_calls'],0)
        with self.assertRaises(PermissionError):cool_down(0)
    def test_rev7_09_qualification_unknown_scope_not_history(self):
        self.assertTrue(qualification_zero_unknown({'unknown_requests':0},{'unknown_requests':0}));self.assertFalse(qualification_zero_unknown({'unknown_requests':1},{'unknown_requests':0}));self.assertFalse(qualification_zero_unknown({'unknown_requests':0},{'unknown_requests':1}))
    def test_rev7_10_historical_unknown_remains_and_new_coach_can_run(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'production-ledger.sqlite';before=old_fixture(p);b=EpochBudget(p,historical_count=2,simulation_only=True,fixture_limit=100)
            rid=b.reserve('2B-0','optimizer','qwen4-max',30,{});b.settle(rid,{'prompt_tokens':9,'completion_tokens':1,'total_tokens':10});e=b.export();self.assertEqual(e['historical_unknown_requests'],1);self.assertEqual(e['historical_retained_unknown_reservations'],30);self.assertEqual(e['revision_unknown_requests'],0);self.assertEqual(e['confirmed_plus_retained_reservations'],60);self.assertEqual(b.db.execute('SELECT * FROM events ORDER BY rowid LIMIT2'.replace('LIMIT2','LIMIT 2')).fetchall(),before);b.close()
    def test_rev7_11_aggregate_historical_cost_cannot_reset(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'production-ledger.sqlite';old_fixture(p);b=EpochBudget(p,historical_count=2,simulation_only=True,fixture_limit=100)
            with self.assertRaises(BudgetStop):b.reserve('2B-0','optimizer','qwen4-max',51,{})
            self.assertEqual(len(b.export()['events']),2);b.close()
    def test_rev7_12_substage_cap_counts_historical_reservation(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'production-ledger.sqlite';b=Phase2BBudget(p,simulation_only=True);rid=b.reserve('2B-1','optimizer','qwen4-max',3700000,{});b.settle(rid,{'prompt_tokens':3699999,'completion_tokens':1,'total_tokens':3700000});rid=b.reserve('2B-1','optimizer','qwen4-max',100000,{});b.unknown(rid,'old');b.db.close();b=EpochBudget(p,historical_count=2,simulation_only=True)
            with self.assertRaises(BudgetStop):b.reserve('2B-1','optimizer','qwen4-max',200001,{})
            b.reserve('2B-1','optimizer','qwen4-max',200000,{});self.assertEqual(b.export()['confirmed_plus_retained_reservations'],4000000);b.close()
    def test_rev7_13_new_unknown_blocks_new_model_and_cannot_settle_old(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'production-ledger.sqlite';old_fixture(p);b=EpochBudget(p,historical_count=2,simulation_only=True,fixture_limit=100);rid=b.reserve('2B-0','optimizer','qwen4-max',20,{});b.unknown(rid,'new429')
            with self.assertRaises(BudgetStop):b.reserve('2B-0','optimizer','qwen4-max',1,{})
            with self.assertRaises(BudgetStop):b.settle(b.historical[-1][0],{'prompt_tokens':0,'completion_tokens':0,'total_tokens':0})
            self.assertEqual(b.export()['revision_unknown_requests'],1);b.close()
    def test_rev7_14_concurrent_reservation_is_atomic(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'production-ledger.sqlite';old_fixture(p);b=EpochBudget(p,historical_count=2,simulation_only=True,fixture_limit=100)
            def one(i):
                try:b.reserve('2B-0','executor','solver-'+str(i),40,{});return True
                except BudgetStop:return False
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(one,range(2)))
            self.assertEqual(sum(result),1);self.assertEqual(b.export()['confirmed_plus_retained_reservations'],90);b.close()
    def test_rev7_15_next_stage_restores_same_epoch_rows_and_unknown(self):
        with tempfile.TemporaryDirectory() as t:
            first=Path(t)/'one';second=Path(t)/'two';first.mkdir();second.mkdir();p=first/'production-ledger.sqlite';old_fixture(p);b=EpochBudget(p,historical_count=2,simulation_only=True,fixture_limit=100);rid=b.reserve('2B-0','optimizer','qwen4-max',20,{});b.unknown(rid,'new');before=b.export();b.close();shutil.copyfile(p,second/p.name);b=EpochBudget(second/p.name,historical_count=2,simulation_only=True,fixture_limit=100);self.assertEqual(b.export()['events'],before['events'])
            with self.assertRaises(BudgetStop):b.reserve('2B-0','optimizer','qwen4-max',1,{})
            b.close()
    def test_rev7_16_failed_mirror_never_authorizes_provider_or_loses_reserve(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'production-ledger.sqlite';old_fixture(p);b=EpochBudget(p,historical_count=2,simulation_only=True,fixture_limit=100);original=b._sync;calls=[0]
            def fail_second():
                calls[0]+=1
                if calls[0]==2:raise RuntimeError('synthetic pre-provider mirror failure')
                original()
            b._sync=fail_second
            with self.assertRaises(RuntimeError):b.reserve('2B-0','optimizer','qwen4-max',20,{})
            b._sync=original;self.assertEqual(b.export()['confirmed_plus_retained_reservations'],70);self.assertEqual(b.export()['revision_unknown_requests'],1);b.close()
    def test_rev7_17_parallel_episode_attribution_is_disjoint(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'production-ledger.sqlite';old_fixture(p);b=EpochBudget(p,historical_count=2,simulation_only=True,fixture_limit=100);barrier=threading.Barrier(2)
            def one(name):
                b.context.episode_id=name;barrier.wait(timeout=5);return b.reserve('2B-0','executor','solver-'+name,20,{})
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(one,('swe','imo')))
            events=b.export()['events'][2:];self.assertEqual({e['episode_id'] for e in events},{'swe','imo'});self.assertTrue(all(e['model']=='solver-'+e['episode_id'] for e in events));b.close()
    def test_rev7_18_two_domain_overlap_and_fault_closes_admission(self):
        barrier=threading.Barrier(2)
        def run(name):
            def fn(abort):barrier.wait(timeout=5);return name
            return fn
        result=two_pipelines({'swe':run('swe'),'imo_grading':run('imo')},lambda:None);self.assertEqual(result,{'swe':'swe','imo_grading':'imo'})
        barrier=threading.Barrier(2);fault=threading.Event()
        def broken(abort):barrier.wait(timeout=5);raise RuntimeError('synthetic infrastructure fault')
        def other(abort):barrier.wait(timeout=5);self.assertTrue(abort.wait(5));return 'no further request'
        with self.assertRaises(RuntimeError):two_pipelines({'swe':broken,'imo_grading':other},fault.set)
        self.assertTrue(fault.is_set())
    def test_rev7_19_inflight_reservation_waits_without_provider_retry(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'production-ledger.sqlite';old_fixture(p);b=EpochBudget(p,historical_count=2,simulation_only=True,fixture_limit=100);rid=b.reserve('2B-0','executor','solver-a',30,{})
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(b.reserve,'2B-0','executor','solver-b',30,{})
                deadline=time.monotonic()+1
                while b.waiting_requests==0 and time.monotonic()<deadline:time.sleep(.005)
                self.assertEqual(b.waiting_requests,1);self.assertFalse(future.done())
                b.settle(rid,{'prompt_tokens':0,'completion_tokens':1,'total_tokens':1});self.assertTrue(future.result(timeout=2))
            self.assertEqual(b.export()['confirmed_plus_retained_reservations'],81);self.assertEqual(b.export()['historical_retained_unknown_reservations'],30);b.close()
