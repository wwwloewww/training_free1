"""Rev7 orchestration gates, zero model requests, Nebula execution only."""
from pathlib import Path
import copy,hashlib,json,tempfile,unittest
from .model_policy import (CORE_FILES,FROZEN_CODEC_FILES,E1_SNAPSHOT,E1_ALIAS,E2_ALIAS,OPTIONALS,ExecutorLadder,resolve_catalog,coach_reuse_decision,executor_pass,new_qwen_bound,is_executor_id)
from .budget import Phase2BBudget,OptionalModelStop

def good(model=E1_SNAPSHOT):
    return {'model':model,'response_model_id':model,'dialogs_completed':20,'attempted_dialogs':20,'closed_loop_rate':1.0,'all_standard_dialogs_reached_own_terminal_state':True,'censored_by_other_dialog':0,'uncensored_measurement_complete':True,'long_stress_passed':True,'boundary_summary':[{'passed':True} for _ in range(3)],'unknown_requests':0,'automatic_retries':0,'fallbacks':0,'model_identity_mismatch':False,'budget_guard_blocked_requests':0}

class LadderContracts(unittest.TestCase):
    def test_ladder_01_same_core_and_verified_archive_carry(self):
        hashes={n:'a'*64 for n in CORE_FILES};d=coach_reuse_decision(hashes,hashes,True);self.assertTrue(d['coach_result_carried']);self.assertFalse(d['coach_full_probe_required'])
    def test_ladder_02_any_core_difference_forces_full_coach_probe(self):
        hashes={n:'a'*64 for n in CORE_FILES}
        for name in CORE_FILES:
            changed={**hashes,name:'b'*64};d=coach_reuse_decision(hashes,changed,True);self.assertFalse(d['coach_result_carried']);self.assertTrue(d['coach_full_probe_required'])
    def test_ladder_03_missing_evidence_or_hash_never_carries(self):
        hashes={n:'a'*64 for n in CORE_FILES}
        self.assertTrue(coach_reuse_decision(hashes,hashes,False)['coach_full_probe_required']);self.assertTrue(coach_reuse_decision(hashes,{},True)['coach_full_probe_required'])
    def test_ladder_04_E1_snapshot_preferred(self):
        self.assertEqual(resolve_catalog([E1_ALIAS,E1_SNAPSHOT,E2_ALIAS])['E1'],E1_SNAPSHOT)
    def test_ladder_05_E1_only_alias_fallback_and_ambiguity(self):
        self.assertEqual(resolve_catalog([E1_ALIAS])['E1'],E1_ALIAS);self.assertIsNone(resolve_catalog([E1_ALIAS,'qwen3.7-plus-2026-06-08'])['E1']);self.assertIsNone(resolve_catalog([])['E1'])
    def test_ladder_06_E2_unique_latest_snapshot_else_alias(self):
        self.assertEqual(resolve_catalog([E2_ALIAS,E2_ALIAS+'-2026-09-01',E2_ALIAS+'-2026-09-02'])['E2'],E2_ALIAS+'-2026-09-02');self.assertEqual(resolve_catalog([E2_ALIAS,E2_ALIAS+'-2026-09-02',E2_ALIAS+'-0902'])['E2'],E2_ALIAS)
    def test_ladder_07_E1_pass_locks_and_skips_E2(self):
        ladder=ExecutorLadder({'E1':E1_SNAPSHOT,'E2':E2_ALIAS});self.assertEqual(ladder.next_candidate(),('E1',E1_SNAPSHOT));lock=ladder.record('E1',good());self.assertEqual(lock['model'],E1_SNAPSHOT);self.assertIsNone(ladder.next_candidate());self.assertTrue(ladder.diagnostics_allowed());self.assertFalse(ladder.can_enter_stage2(True,[]));self.assertTrue(ladder.can_enter_stage2(True,OPTIONALS))
    def test_ladder_08_E1_failure_then_E2_success_exact_order(self):
        ladder=ExecutorLadder({'E1':E1_SNAPSHOT,'E2':E2_ALIAS})
        with self.assertRaises(PermissionError):ladder.record('E2',good(E2_ALIAS))
        ladder.record('E1',{**good(),'dialogs_completed':18,'closed_loop_rate':.9});self.assertEqual(ladder.next_candidate(),('E2',E2_ALIAS));lock=ladder.record('E2',good(E2_ALIAS));self.assertEqual(lock['candidate'],'E2')
    def test_ladder_09_both_fail_allow_diagnostics_never_stage2(self):
        ladder=ExecutorLadder({'E1':None,'E2':E2_ALIAS});ladder.record('E1',{'model':None,'status':'unavailable'});self.assertFalse(ladder.diagnostics_allowed());ladder.record('E2',{**good(E2_ALIAS),'long_stress_passed':False});self.assertTrue(ladder.diagnostics_allowed());self.assertIsNone(ladder.locked);self.assertFalse(ladder.can_enter_stage2(True,OPTIONALS));self.assertIsNone(ladder.next_candidate())
    def test_ladder_10_stress_and_95pct_are_mandatory(self):
        self.assertTrue(executor_pass({**good(),'dialogs_completed':19,'closed_loop_rate':.95}))
        for change in ({'dialogs_completed':18,'closed_loop_rate':.9},{'long_stress_passed':False}):self.assertFalse(executor_pass({**good(),**change}))
    def test_ladder_11_unknown_identity_retry_fallback_censor_refused(self):
        for change in ({'unknown_requests':1},{'model_identity_mismatch':True},{'automatic_retries':1},{'fallbacks':1},{'uncensored_measurement_complete':False},{'censored_by_other_dialog':1},{'budget_guard_blocked_requests':1},{'boundary_summary':[{'passed':True},{'passed':True},{'passed':False}]}):self.assertFalse(executor_pass({**good(),**change}))
    def test_ladder_12_only_registered_Qwen_no_retired_or_coach_solver(self):
        for name in ('qwen4-max','qwen3.6-plus-2026-04-02','glm-5','qwen3.7-plus-2026-06-08'):self.assertFalse(is_executor_id(name));self.assertFalse(executor_pass(good(name)))
        self.assertTrue(is_executor_id(E2_ALIAS+'-0902'))
    def test_ladder_13_primary_not_optional_600K_and_bounds_cover_reasoning(self):
        with tempfile.TemporaryDirectory() as t:
            b=Phase2BBudget(Path(t)/'b.sqlite');rid=b.reserve('2B-1','executor',E1_SNAPSHOT,700000,{});b.settle(rid,{'prompt_tokens':649999,'completion_tokens':1,'total_tokens':650000});b.reserve('2B-1','executor',E1_SNAPSHOT,300000,{})
            with self.assertRaises(OptionalModelStop):b.reserve('2B-1','executor','glm-5',600001,{})
            b.db.close()
        body={'model':E1_SNAPSHOT,'messages':[{'role':'user','content':'x'}],'max_tokens':32768};bound=new_qwen_bound(body);self.assertGreaterEqual(bound,262144+32768+4096);self.assertGreaterEqual(bound,300000)
    def test_ladder_14_real_codec_SHA_frozen_and_changed_proxy_cannot_carry(self):
        root=Path('/code/phase2b_rev8_resume');d=json.loads((root/'coach_carry_decision.json').read_text());current={n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in CORE_FILES}
        for name in FROZEN_CODEC_FILES:self.assertEqual(current[name],d['expected_core_sha256'][name])
        decision=coach_reuse_decision(d['expected_core_sha256'],current,True);self.assertTrue(decision['coach_full_probe_required']);self.assertFalse(decision['coach_result_carried']);self.assertEqual(set(decision['changed_core_files']),{'broker.py','budget.py','model_policy.py','gate_policy.py'})
