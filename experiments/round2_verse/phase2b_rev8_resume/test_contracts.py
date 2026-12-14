"""Offline acceptance contracts, executed only by the Nebula test worker."""
from pathlib import Path
import concurrent.futures
import copy
import hashlib
import json
import os
import tempfile
import unittest
from unittest import mock
from isolation import audit_asset, fresh_s0, tree_manifest, validate_blocks
from .budget import BudgetStop, Phase2BBudget
from .broker import Phase2BBroker, Rejected
from .legacy_v2_frontend import ALIASES, MESSAGE_CAPS, encode
from .legacy_v2_codec import ContractError
from .coordinator import assert_identity, structural_blocks, tools_for
from .gate_policy import authorize_provider, validate_config
from .imo_domain import IMOGradingAdapter, POINTS, TaskView, normalized_label
from .prompts import ARMS, COMMON_SHA, FORBIDDEN_GENERIC, assemble
from .visibility import PROBES, ProbeFirewall, scalar_feedback

ROOT=Path('/code');CONFIG=json.loads((ROOT/'phase2b_rev8_resume/config.json').read_text())


def response(text='fixture',used=18):
    return {'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':text}}],
            'usage':{'prompt_tokens':used-7,'completion_tokens':7,'total_tokens':used}}


def plain(role='executor',count=2):
    return {'model':ALIASES[role],'messages':[{'role':'user','content':'fixture'} for _ in range(count)],
            'max_tokens':32768,'temperature':0,'enable_thinking':True}


class Contracts(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def broker(self,limit=10000,bound=100,provider=None,path=None):
        if provider is None:
            def provider(body):return response()
            provider.synthetic_fixture=True
        ledger=Phase2BBudget(path or self.root/'ledger.db',simulation_only=True,fixture_limit=limit)
        broker=Phase2BBroker(ledger,'2B-0',CONFIG,synthetic_provider=provider,synthetic_request_bound=bound)
        self.addCleanup(ledger.db.close);return broker

    def test_executor_66_tool_rounds_without_message_loss(self):
        b=self.broker();cap=b.issue('executor');messages=[{'role':'user','content':'start'}]
        tool={'name':'echo','input_schema':{'type':'object','properties':{'value':{'type':'string'}},'required':['value'],'additionalProperties':False}}
        for turn in range(66):
            wire=encode('executor','solver_qwen',{'system':'common','messages':messages,'tools':[tool],'max_tokens':32768})
            self.assertEqual(len(wire['messages']),2+2*turn)
            b.dispatch(cap,wire)
            messages.extend([{'role':'assistant','content':[{'type':'tool_use','id':str(turn),'name':'echo','input':{'value':'unchanged'}}]},
                {'role':'user','content':[{'type':'tool_result','tool_use_id':str(turn),'content':'unchanged','is_error':False}]}])
        self.assertEqual(b.fixture_provider_calls,66)
        final=encode('executor','solver_qwen',{'system':'common','messages':messages,'tools':[tool]})
        self.assertEqual(len(final['messages']),134)
        self.assertEqual(json.loads(final['messages'][-1]['content'])['user_tool_results'],messages[-1]['content'])

    def test_all_three_exact_message_boundaries(self):
        for role,maximum in MESSAGE_CAPS.items():
            b=self.broker(path=self.root/(role+'.db'));cap=b.issue(role)
            b.dispatch(cap,plain(role,maximum))
            with self.assertRaises(Rejected):b.dispatch(cap,plain(role,maximum+1))
            value={'system':'s','messages':[{'role':'user','content':'untouched'}]*(maximum-1)}
            self.assertEqual(len(encode(role,ALIASES[role],value)['messages']),maximum)
            value['messages'].append({'role':'user','content':'untouched'})
            with self.assertRaises(ContractError):encode(role,ALIASES[role],value)
            self.assertEqual(b.fixture_provider_calls,1)

    def test_output_ceiling_does_not_clamp_small_or_32k_requests(self):
        b=self.broker();cap=b.issue('executor')
        for maximum in (4096,16384,32768):
            wire=encode('executor','solver_qwen',{'messages':[{'role':'user','content':'x'}],'max_tokens':maximum})
            self.assertEqual(wire['max_tokens'],maximum);b.dispatch(cap,wire)
        with self.assertRaises(Rejected):b.dispatch(cap,{**plain(),'max_tokens':32769})
        self.assertEqual(b.fixture_provider_calls,3)

    def test_frozen_policy_cannot_be_relaxed_by_bool_float_or_environment(self):
        validate_config(CONFIG)
        for name,value in [('hard_token_budget_phase2b',20000001),('gpu',True),('sdk_retries',1),('stage1c_authorized',True),('native_driver_direct_execution_allowed',True),('chroot_enabled',True),('micro_rounds',6)]:
            with self.subTest(name=name),self.assertRaises(PermissionError):validate_config({**CONFIG,name:value})
        for name in ('role_max_turns','substage_token_caps'):
            changed=copy.deepcopy(CONFIG);key=next(iter(changed[name]));changed[name][key]=float(changed[name][key])
            with self.assertRaises(PermissionError):validate_config(changed)
        with mock.patch.dict(os.environ,{'VERSE_REMOTE_API_AUTHORIZED':'1'}),self.assertRaises(PermissionError):
            authorize_provider(ROOT/'phase2b_rev8_resume/config.json','2B-0',{}, {})

    def test_500_synthetic_fuse_stops_cleanly_without_retry(self):
        b=self.broker(limit=500,bound=300);cap=b.issue('executor')
        for _ in range(12):b.dispatch(cap,plain())
        with self.assertRaises(BudgetStop):b.dispatch(cap,plain())
        self.assertEqual(b.fixture_provider_calls,12);export=b.budget.export()
        self.assertEqual(export['confirmed_plus_retained_reservations'],216)
        self.assertEqual(export['unknown_requests'],0)

    def test_concurrent_reservations_share_atomic_global_fuse(self):
        b=self.broker(limit=500,bound=300)
        def reserve(n):
            try:return b.budget.reserve('2B-0','executor','model',300,{})
            except BudgetStop:return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:results=list(pool.map(reserve,range(12)))
        self.assertEqual(sum(x is not None for x in results),1)
        self.assertEqual(b.budget.export()['confirmed_plus_retained_reservations'],300)

    def test_unknown_reservation_retained_on_restart_and_model_quarantined(self):
        def fail(body):raise TimeoutError('synthetic-only timeout')
        fail.synthetic_fixture=True;b=self.broker(provider=fail);cap=b.issue('executor')
        with self.assertRaises(TimeoutError):b.dispatch(cap,plain())
        with self.assertRaises(BudgetStop):b.dispatch(cap,plain())
        export=b.budget.export();self.assertEqual(export['confirmed_plus_retained_reservations'],100)
        self.assertEqual(export['unknown_requests'],1);self.assertEqual(b.fixture_provider_calls,1)
        again=Phase2BBudget(self.root/'ledger.db',simulation_only=True,fixture_limit=10000);self.addCleanup(again.db.close)
        self.assertEqual(again.export()['confirmed_plus_retained_reservations'],100)
        with self.assertRaises(BudgetStop):Phase2BBudget(self.root/'ledger.db',simulation_only=True,fixture_limit=20000)

    def test_cross_role_unknown_alias_and_new_family_refused_before_provider(self):
        b=self.broker();cap=b.issue('optimizer')
        for model in ('solver_qwen','unknown','deepseek-v4-pro'):
            with self.assertRaises(Rejected):b.dispatch(cap,{**plain('optimizer'),'model':model})
        self.assertEqual(b.fixture_provider_calls,0);self.assertEqual(b.budget.export()['events'],[])
        with self.assertRaises(Rejected):Phase2BBroker(b.budget,'2B-0',CONFIG,synthetic_provider=b.provider,bindings={'executor':'glm-5'})

    def test_validation_firewall_and_train_only_interventions(self):
        f=ProbeFirewall(['t1','t2'],['v1'])
        for name in PROBES-{'validation_aggregate'}:
            f.accept(name,{'task_id':'t1'})
            with self.assertRaises(PermissionError):f.accept(name,{'task_id':'v1'})
        f.accept('validation_aggregate',{})
        with self.assertRaises(PermissionError):f.accept('validation_aggregate',{'task_id':'v1'})
        self.assertEqual(len(f.training_evidence({'t1':'agent-only'})),1)
        with self.assertRaises(PermissionError):f.training_evidence({'v1':'private'})
        for _ in range(2):f.accept('training_fix_probe',{'task_id':'t1'})
        with self.assertRaises(PermissionError):f.accept('training_fix_probe',{'task_id':'t1'})

    def test_generic_guide_positive_and_negative_vocabulary(self):
        generic=(ROOT/'phase2b_rev8_resume/generic_coach.txt').read_text();self.assertIsNone(FORBIDDEN_GENERIC.search(generic))
        self.assertIsNone(FORBIDDEN_GENERIC.search('Do not embed answers.'))
        for term in ('SWE','Terminal-Bench','Git','Python','pytest','IMO','mathematics','proof','review','grading','rubric','数学证明','审稿','评分量表'):
            self.assertIsNotNone(FORBIDDEN_GENERIC.search(term),term)

    def test_three_arms_share_exact_common_contract_and_five_probe_tools(self):
        common=ROOT/'neutral_optimizer_contract.txt';seed=ROOT/'control-seed-wisdom';generic=ROOT/'phase2b_rev8_resume/generic_coach.txt'
        expected=hashlib.sha256(common.read_bytes()).hexdigest();self.assertEqual(expected,COMMON_SHA)
        for arm in ARMS:
            text=assemble(arm,common,seed,generic,hashlib.sha256(generic.read_bytes()).hexdigest())
            self.assertTrue(text.startswith(common.read_text()))
            self.assertEqual(text[:len(common.read_text())].encode(),common.read_bytes())
            self.assertTrue(PROBES <= {tool['name'] for tool in tools_for('optimizer')})
            self.assertFalse({'write_asset','delete_asset','finish_asset_update'} & {tool['name'] for tool in tools_for('optimizer')})
            if arm!=ARMS[0]:
                self.assertIn('read-only',text)
                self.assertNotIn('_TASK_BRIEF_SELF',text);self.assertNotIn('_CODE_SECTION_SELF',text)
        self.assertEqual(assemble(ARMS[0],common,seed,generic,hashlib.sha256(generic.read_bytes()).hexdigest()),common.read_text())

    def test_static_g_audit_and_complete_abc_structure(self):
        g=self.root/'g';g.mkdir();(g/'notes.md').write_text('General process observation.\n')
        self.assertEqual(audit_asset(g),[]);abc=structural_blocks(g);self.assertTrue(validate_blocks(g,abc))
        broken=copy.deepcopy(abc);broken['blocks'][0]['end_byte']-=1
        with self.assertRaises(ValueError):validate_blocks(g,broken)
        (g/'notes.md').write_text('/vault/private');self.assertTrue(audit_asset(g))


class IMONineContracts(Contracts):
    """Exactly nine named IMO contracts; the shared tests run only once."""
    @classmethod
    def setUpClass(cls):
        cls.adapter=IMOGradingAdapter(ROOT/'frozen-imo-split-manifest.json',ROOT/'pinned-evaluators')
        cls.train=cls.adapter.load_partition('imo_swap_train',Path('/output/imo-inputs/train.csv'))
        cls.val=cls.adapter.load_partition('imo_swap_validation',Path('/output/imo-inputs/val.csv'))

    def test_imo_01_grader_is_separate_trusted_process(self):
        key=self.train[0];label=self.adapter.rows[key]['Reward']
        result=self.adapter.grade_many([key],{key:label})
        self.assertNotEqual(result['evaluator_pid'],os.getpid());self.assertTrue(result['offline_grader'])
        self.assertEqual(result['grader_llm_calls'],0);self.assertEqual(result['exact_label_accuracy'],1)
        with mock.patch.dict(os.environ,{'VERSE_ROLE':'optimizer'}),self.assertRaises(PermissionError):self.adapter.grade_many([key],{})

    def test_imo_02_malformed_missing_exception_keep_denominator_and_error_one(self):
        ids=list(self.train[:6]);bad=['','CORRECT.','```incorrect```',None,RuntimeError('fixture')]
        result=self.adapter.grade_many(ids,dict(zip(ids,bad)))
        self.assertEqual(result['n'],6);self.assertEqual(result['exact_label_accuracy'],0)
        self.assertEqual(result['valid_label_rate'],0);self.assertEqual(result['normalized_MAE'],1)
        self.assertEqual(normalized_label(' Partial \n'),'partial')
        self.assertNotIn(normalized_label('partial.'),POINTS)

    def test_imo_03_taskview_recursive_scan_excludes_metadata(self):
        for key in self.train+self.val:
            value=self.adapter.public_task(key).serialize()
            self.assertEqual(set(value),{'problem','solution','grading_guidelines','student_answer','output_contract'})
        for marker in ('Reward','Grading ID','imo_swap_train','split_metadata'):
            with self.assertRaises(ValueError):TaskView(marker,'s','g','a').serialize()

    def test_imo_04_validation_only_three_scalars(self):
        ids=self.val[:4];result=self.adapter.grade_many(ids,{})
        visible=self.adapter.validation_feedback(result);self.assertEqual(scalar_feedback(visible),visible)
        self.assertEqual(set(visible),{'exact_label_accuracy','valid_label_rate','normalized_MAE'})
        with self.assertRaises(PermissionError):scalar_feedback({**visible,'per_item':[]})

    def test_imo_05_s0_bytes_modes_and_g_mismatch_before_model(self):
        seed=self.root/'s0';seed.mkdir();(seed/'memory.md').write_text('')
        g=self.root/'g';g.mkdir();(g/'notes.md').write_text('')
        s0=tree_manifest(seed);gm=tree_manifest(g);assert_identity(seed,s0,g,gm)
        for change in ('byte','mode','g'):
            if change=='byte':(seed/'memory.md').write_text('x')
            elif change=='mode':(seed/'memory.md').write_text('');(seed/'memory.md').chmod(0o600)
            else:(seed/'memory.md').chmod(s0['files']['memory.md']['mode']);(g/'notes.md').write_text('x')
            with self.assertRaises(PermissionError):assert_identity(seed,s0,g,gm)

    def test_imo_06_helpers_have_role_bound_accounted_capabilities(self):
        b=self.broker();cap=b.issue('executor',8)
        with self.assertRaises(Rejected):b.dispatch(cap,plain('optimizer'))
        self.assertEqual(b.fixture_provider_calls,0)
        b.dispatch(cap,plain());self.assertEqual(len(b.budget.export()['events']),1)
        self.assertEqual(b.budget.export()['events'][0]['role'],'executor')

    def test_imo_07_eight_call_ceiling_refuses_ninth_without_provider(self):
        b=self.broker();cap=b.issue('executor',8)
        for _ in range(8):b.dispatch(cap,plain())
        with self.assertRaises(Rejected):b.dispatch(cap,plain())
        self.assertEqual(b.fixture_provider_calls,8)

    def test_imo_08_every_cell_fresh_full_tree_and_mode_clone(self):
        seed=self.root/'s0';seed.mkdir();(seed/'memory.md').write_text('');(seed/'memory.md').chmod(0o640)
        expected=tree_manifest(seed)
        for i in range(6):
            target=self.root/('cell-'+str(i));self.assertEqual(fresh_s0(seed,target,expected),expected)
            (target/'memory.md').write_text('previous episode');(target/'memory.md').chmod(0o600)
        self.assertEqual(tree_manifest(seed),expected)

    def test_imo_09_sealed_partition_zero_path_access(self):
        class ForbiddenPath:
            def __fspath__(self):raise AssertionError('Sealed path accessed')
        with self.assertRaises(PermissionError):self.adapter.load_partition('imo_sealed_test',ForbiddenPath())
        self.assertEqual(self.adapter.opened_roles,['imo_swap_train','imo_swap_validation'])
        self.assertEqual(len(self.train),50);self.assertEqual(len(self.val),50)


class PIDContracts(unittest.TestCase):
    def identity(self,namespace='pid:[22]',pid=1,visible=None):
        return {'pid_namespace':namespace,'pid':pid,'visible_pids':[1] if visible is None else visible}
    def record(self,name,role,start,end,namespace,concurrent):
        return {'run':name,'role':role,'started_monotonic_ns':start,'exited_monotonic_ns':end,
                'identity':self.identity(namespace),'concurrent_runs':concurrent}
    def test_pid_host_namespace_is_rejected(self):
        from .pid_isolation import private_identity
        with self.assertRaises(PermissionError):private_identity(self.identity('pid:[1]'),'pid:[1]')
    def test_pid_concurrent_same_namespace_is_rejected(self):
        from .pid_isolation import overlapping_pairs
        rows=[self.record('g','optimizer',10,40,'pid:[22]',['h']),self.record('h','executor',20,30,'pid:[22]',['g'])]
        with self.assertRaises(PermissionError):overlapping_pairs(rows,'pid:[1]')
    def test_pid_serial_reuse_is_allowed(self):
        from .pid_isolation import overlapping_pairs
        rows=[self.record('g','optimizer',10,20,'pid:[22]',[]),self.record('h','executor',30,40,'pid:[22]',[])]
        self.assertEqual(overlapping_pairs(rows,'pid:[1]'),[])
    def test_pid_non_init_and_external_processes_rejected(self):
        from .pid_isolation import private_identity
        for value in (self.identity(pid=2),self.identity(visible=[1,22]),self.identity(visible=[])):
            with self.assertRaises(PermissionError):private_identity(value,'pid:[1]')
    def test_pid_distinct_concurrent_roles_and_exact_sets(self):
        from .pid_isolation import overlapping_pairs
        rows=[self.record('g','optimizer',10,40,'pid:[22]',['h']),self.record('h','executor',20,30,'pid:[23]',['g'])]
        self.assertEqual(len(overlapping_pairs(rows,'pid:[1]')),1)
        rows[0]['concurrent_runs']=[]
        with self.assertRaises(PermissionError):overlapping_pairs(rows,'pid:[1]')


class CodecSymmetryContracts(Contracts):
    # Only these seven new tests are selected; do not duplicate inherited77.
    @staticmethod
    def tools():
        return [{'name':'echo','input_schema':{'type':'object','properties':{'value':{'type':'string'}},'required':['value'],'additionalProperties':False}}]
    def test_codec_01_decode_encode_multiturn_symmetry(self):
        from .legacy_v2_codec import decode
        tools=self.tools();messages=[{'role':'user','content':'start'}]
        for i in range(3):
            obj={'text':'Observation '+str(i)+'\n','tool_calls':[{'id':'unique-'+str(i),'name':'echo','input':{'value':'quote " slash \\ newline\n第二行'}}]}
            decoded=decode(response(json.dumps(obj,ensure_ascii=False)),tools)
            messages += [{'role':'assistant','content':decoded['content']},{'role':'user','content':[{'type':'tool_result','tool_use_id':'unique-'+str(i),'content':'unchanged','is_error':i==1}]}]
            wire=encode('optimizer','coach_qwen',{'messages':messages,'tools':tools})
            self.assertNotIn('verse_content_blocks',json.dumps(wire))
            history=[json.loads(m['content']) for m in wire['messages'] if m['role']=='assistant']
            self.assertEqual(len(history),i+1)
            self.assertTrue(all(set(x)=={'text','tool_calls'} for x in history))
            self.assertEqual(history[-1],obj)
    def test_codec_02_plain_assistant_and_text_fragments(self):
        messages=[{'role':'user','content':'plain user'}, {'role':'assistant','content':'plain assistant'},
                  {'role':'assistant','content':[{'type':'text','text':'first\n'},{'type':'text','text':'second "\\'}]}]
        wire=encode('optimizer','coach_qwen',{'messages':messages,'tools':self.tools()})
        self.assertEqual(wire['messages'][1]['content'],'plain user')
        self.assertEqual(json.loads(wire['messages'][2]['content']),{'text':'plain assistant','tool_calls':[]})
        self.assertEqual(json.loads(wire['messages'][3]['content']),{'text':'first\nsecond "\\','tool_calls':[]})
        self.assertIn('VERSE_PLAIN_TOOL_CONTRACT_V2',wire['messages'][0]['content'])
    def test_codec_03_user_results_are_not_assistant_envelopes(self):
        results=[{'type':'tool_result','tool_use_id':'a','content':'result A','is_error':True},{'type':'tool_result','tool_use_id':'b','content':'result B'}]
        messages=[{'role':'user','content':'unchanged'},{'role':'assistant','content':[{'type':'tool_use','id':i,'name':'echo','input':{'value':i}} for i in ('a','b')]},
                  {'role':'user','content':[{'type':'text','text':'before\n'},results[0],{'type':'text','text':'after'},results[1]]}]
        wire=encode('optimizer','coach_qwen',{'messages':messages,'tools':self.tools()})
        result=json.loads(wire['messages'][-1]['content'])
        self.assertEqual(result,{'user_tool_results':results,'user_text':'before\nafter'})
        self.assertTrue(set(result).isdisjoint({'text','tool_calls','verse_content_blocks'}))
        self.assertEqual(set(json.loads(wire['messages'][-2]['content'])),{'text','tool_calls'})
    def test_codec_04_pending_ids_schema_and_names_remain_strict(self):
        tool={'type':'tool_use','id':'a','name':'echo','input':{'value':'a'}}
        valid=[{'role':'user','content':'x'},{'role':'assistant','content':[tool]},{'role':'user','content':[{'type':'tool_result','tool_use_id':'a','content':'done'}]}]
        cases=[valid[:-1],valid+[{'role':'assistant','content':[tool]}],valid+[{'role':'user','content':[{'type':'tool_result','tool_use_id':'wrong','content':'x'}]}]]
        for patch in ({'id':''},{'id':7},{'name':'unknown'},{'input':{'extra':'x'}}):
            bad=copy.deepcopy(valid);bad[1]['content'][0].update(patch);cases.append(bad)
        for messages in cases:
            with self.subTest(messages=messages),self.assertRaises(ContractError):encode('optimizer','coach_qwen',{'messages':messages,'tools':self.tools()})
    def test_codec_05_old_or_mixed_output_envelope_rejected(self):
        from .legacy_v2_codec import decode
        for value in ({'verse_content_blocks':[]},{'text':'','tool_calls':[],'verse_content_blocks':[]},{'user_tool_results':[]}):
            with self.subTest(value=value),self.assertRaises(ContractError):decode(response(json.dumps(value)),self.tools())
        with self.assertRaises(ContractError):decode(response('```json\n{"text":"","tool_calls":[]}\n```'),self.tools())
    def test_codec_06_decode_choice_ids_and_schema_unchanged(self):
        from .legacy_v2_codec import decode
        call={'id':'a','name':'echo','input':{'value':'good'}}
        for obj,choice in [({'text':'','tool_calls':[]},{'type':'any'}),({'text':'','tool_calls':[call]},{'type':'none'}),
                           ({'text':'','tool_calls':[call,call]},None),({'text':'','tool_calls':[{**call,'input':{'extra':'bad'}}]},None),
                           ({'text':'','tool_calls':[{**call,'name':'unknown'}]},None)]:
            with self.subTest(obj=obj),self.assertRaises(ContractError):decode(response(json.dumps(obj)),self.tools(),choice)
        self.assertEqual(decode(response(json.dumps({'text':'','tool_calls':[call]})),self.tools(),{'type':'tool','name':'echo'})['content'][0]['id'],'a')
    def test_codec_07_probe_conversation_capabilities_keep_turn_caps(self):
        broker=self.broker(limit=100000)
        for _ in range(2):
            cap=broker.issue('optimizer')
            for turn in range(60):broker.dispatch(cap,plain('optimizer'))
            with self.assertRaises(Rejected):broker.dispatch(cap,plain('optimizer'))
        self.assertEqual(broker.fixture_provider_calls,120)


def suite():
    # Explicitly select only the nine IMO-specific methods, not inherited ones.
    result=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(Contracts))
    result.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(PIDContracts))
    for name in sorted(n for n in dir(CodecSymmetryContracts) if n.startswith('test_codec_')):result.addTest(CodecSymmetryContracts(name))
    for name in sorted(n for n in dir(IMONineContracts) if n.startswith('test_imo_')):result.addTest(IMONineContracts(name))
    return result
