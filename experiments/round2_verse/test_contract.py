"""Offline-only tests executed inside a network=none Nebula Podman container."""
import copy
import hashlib
import http.server
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from adapter import ContractError, encode, decode, endpoint, validate_schema
from broker import OfflineBroker, Rejected
from infra.proxy.ledger import BudgetExhausted
from isolation import audit_text, tree_manifest, fresh_s0, validate_blocks, strip_b
from launch import validate

BASH={'name':'bash','description':'Run a command','input_schema':{'type':'object','properties':{'command':{'type':'string'}},'required':['command'],'additionalProperties':False}}
BODY={'system':'Neutral fixture system','messages':[{'role':'user','content':'synthetic task'}],'max_tokens':32768,'temperature':0,'thinking':{'type':'enabled'},'tools':[BASH]}

def response(text=None, tool=True):
    text=text if text is not None else (json.dumps({'text':'fixture','tool_calls':[{'id':'call1','name':'bash','input':{'command':'printf fixture'}}]}) if tool else 'fixture')
    return {'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':text}}],
            'usage':{'prompt_tokens':11,'completion_tokens':7,'total_tokens':18}}

class Contract(unittest.TestCase):
    def test_url_normalization(self):
        for b in ['http://127.0.0.1:4123','http://127.0.0.1:4123/','http://127.0.0.1:4123/v1/']:
            self.assertEqual(endpoint(b),'http://127.0.0.1:4123/v1/chat/completions')
    def test_external_redirect_or_double_version_url_rejected(self):
        for b in ['https://api.example/v1','http://example.com:123/v1','http://127.0.0.1:1/v1/v1','http://u:p@127.0.0.1:1/v1','http://127.0.0.1:1/v1?x=1']:
            with self.subTest(b=b),self.assertRaises((ContractError,ValueError)):endpoint(b)
    def test_model_temperature_thinking_and_32k_preserved(self):
        b=encode('openai/coach_qwen',BODY,'coach_qwen')
        self.assertEqual({k:b[k] for k in ('model','temperature','enable_thinking','max_tokens')},{'model':'coach_qwen','temperature':0,'enable_thinking':True,'max_tokens':32768})
        self.assertIn(json.dumps({'tools':[BASH],'tool_choice':{'type':'auto'}},sort_keys=True),b['messages'][0]['content'])
    def test_cross_role_and_unmapped_legacy_rejected(self):
        for m in ['solver_qwen','openai/solver_qwen','openai/gpt-4o','qwen4-max','unknown']:
            with self.subTest(m=m),self.assertRaises(ContractError):encode(m,BODY,'coach_qwen')
    def test_no_silent_temperature_or_thinking_loss(self):
        for update in [{'temperature':0.6},{'thinking':{'type':'disabled'}},{'thinking':{'type':'enabled','budget_tokens':123}},{'enable_thinking':False},{'top_p':0.5},{'model':'solver_qwen'}]:
            with self.subTest(update=update),self.assertRaises(ContractError):encode('coach_qwen',{**BODY,**update},'coach_qwen')
    def test_32k_boundary_not_clamped(self):
        for n in (0,-1,32769,True):
            with self.subTest(n=n),self.assertRaises(ContractError):encode('coach_qwen',{**BODY,'max_tokens':n},'coach_qwen')
    def test_message_boundary_includes_contract_system(self):
        b={**BODY,'messages':[{'role':'user','content':'x'}]*127}
        self.assertEqual(len(encode('coach_qwen',b,'coach_qwen')['messages']),128)
        with self.assertRaises(ContractError):encode('coach_qwen',{**b,'messages':b['messages']+[{'role':'user','content':'x'}]},'coach_qwen')
    def test_typed_history_roundtrip_without_field_loss(self):
        content=[{'type':'tool_use','id':'a','name':'bash','input':{'command':'echo x'}}]
        result=[{'type':'tool_result','tool_use_id':'a','content':[{'type':'text','text':'x'}],'is_error':False}]
        b={**BODY,'messages':[{'role':'assistant','content':content},{'role':'user','content':result}]}
        encoded=encode('coach_qwen',b,'coach_qwen')
        self.assertEqual(json.loads(encoded['messages'][1]['content'])['verse_content_blocks'],content)
        self.assertEqual(json.loads(encoded['messages'][2]['content'])['verse_content_blocks'],result)
    def test_unpaired_and_nontext_blocks_fail_closed(self):
        for content in [[{'type':'image','source':{}}],[{'type':'tool_result','tool_use_id':'missing','content':'x'}]]:
            with self.subTest(content=content),self.assertRaises(ContractError):encode('coach_qwen',{**BODY,'messages':[{'role':'user','content':content}]},'coach_qwen')
    def test_decode_typed_tool(self):
        d=decode(response(),[BASH]);self.assertEqual(d['content'][1]['type'],'tool_use');self.assertEqual(d['usage'],{'input_tokens':11,'output_tokens':7})
    def test_32k_text_not_truncated(self):
        text='x'*32768;self.assertEqual(decode(response(text,False),[])['content'][0]['text'],text)
    def test_required_tool_choice_enforced(self):
        with self.assertRaises(ContractError):decode(response(json.dumps({'text':'x','tool_calls':[]})),[BASH],{'type':'tool','name':'bash'})
        with self.assertRaises(ContractError):decode(response(),[BASH],{'type':'none'})
    def test_invalid_tool_schema_or_args_rejected(self):
        for val in ({'bad':'x'},{'command':123},{'command':'x','extra':1}):
            with self.subTest(val=val),self.assertRaises(ContractError):decode(response(json.dumps({'text':'','tool_calls':[{'id':'x','name':'bash','input':val}]})),[BASH])
        with self.assertRaises(ContractError):validate_schema('y',{'pattern':'^x'})
    def test_no_markdown_or_multiple_completion_fallback(self):
        with self.assertRaises(ContractError):decode(response('```json\n{}\n```'),[BASH])
        r=response();r['choices']*=2
        with self.assertRaises(ContractError):decode(r,[BASH])
    def test_length_and_missing_usage_fail_closed(self):
        r=response();r['choices'][0]['finish_reason']='length'
        with self.assertRaises(ContractError):decode(r,[BASH])
        r=response();r.pop('usage')
        with self.assertRaises(ContractError):decode(r,[BASH])

class Metering(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.body=encode('coach_qwen',BODY,'coach_qwen')
        def fixture(body):return response()
        fixture.synthetic_fixture=True;self.fixture=fixture
        self.bindings={'optimizer':('coach_qwen','qwen4-max'),'executor':('solver_qwen','qwen3.6-plus-2026-04-02')}
    def tearDown(self):self.temp.cleanup()
    def broker(self,budget=80000000,provider=None):return OfflineBroker(self.root,self.bindings,budget,provider or self.fixture)
    def test_zero_budget_stops_before_provider(self):
        b=self.broker(0);cap=b.issue('optimizer',85)
        with self.assertRaises(BudgetExhausted):b.dispatch(cap,self.body)
        self.assertEqual(b.synthetic_provider_calls,0);self.assertEqual(b.ledger.export(),[])
    def test_exact_hard_cutoff_and_persisted_ledger(self):
        b=self.broker(300010);cap=b.issue('optimizer',85);b.dispatch(cap,self.body)
        with self.assertRaises(BudgetExhausted):b.dispatch(cap,self.body)
        self.assertEqual(b.synthetic_provider_calls,1);self.assertEqual(b.ledger.export()[0]['used'],18)
    def test_unknown_reservation_retained_and_halts(self):
        def failure(body):raise TimeoutError('synthetic timeout')
        failure.synthetic_fixture=True;b=self.broker(provider=failure);cap=b.issue('optimizer',85)
        with self.assertRaises(TimeoutError):b.dispatch(cap,self.body)
        with self.assertRaises(Rejected):b.dispatch(cap,self.body)
        row=b.ledger.export()[0];self.assertEqual(row['state'],'pending');self.assertEqual(row['reserved'],300000);self.assertEqual(b.synthetic_provider_calls,1)
    def test_role_capability_cannot_be_swapped_by_body(self):
        b=self.broker();cap=b.issue('optimizer',85)
        for m in ['solver_qwen','openai/gpt-4o','unknown']:
            with self.subTest(m=m),self.assertRaises(Rejected):b.dispatch(cap,{**self.body,'model':m})
        self.assertEqual(len(b.rejections),3);self.assertTrue(all(set(x)=={'category','requested_model','request_sha256'} for x in b.rejections));self.assertEqual(b.ledger.export(),[])
    def test_http_step_boundary_independent_of_messages(self):
        b=self.broker();cap=b.issue('optimizer',1);b.dispatch(cap,self.body)
        with self.assertRaises(Rejected):b.dispatch(cap,self.body)
        self.assertEqual(b.synthetic_provider_calls,1)
    def test_real_provider_not_implemented_or_authorized(self):
        with self.assertRaises(Rejected):OfflineBroker(self.root,self.bindings,provider=lambda b:response())
    def test_bad_capability_cannot_reserve(self):
        b=self.broker();b.issue('optimizer',85)
        with self.assertRaises(Rejected):b.dispatch('invalid',self.body)
        self.assertEqual(b.ledger.export(),[])

class PatchedUpstream(unittest.TestCase):
    def setUp(self):
        from verse.runtime import executor
        self.ex=executor;self.saved=dict(os.environ);self.received=[]
        self.tmp=tempfile.TemporaryDirectory()
        def fixture(body):return response(tool='VERSE_PLAIN_TOOL_CONTRACT_V1' in body['messages'][0]['content'])
        fixture.synthetic_fixture=True
        self.meter=OfflineBroker(Path(self.tmp.name),{'optimizer':('coach_qwen','qwen4-max')},provider=fixture)
        self.cap=self.meter.issue('optimizer',85)
        parent=self
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                parent.received.append({'path':self.path,'body':data})
                value=parent.meter.dispatch(self.headers['Authorization'].removeprefix('Bearer '),data)
                payload=json.dumps(value).encode();self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
        self.server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)+'/v1'
        os.environ.update(VERSE_ROLE='optimizer',VERSE_BROKER_BASE=self.base,VERSE_BROKER_CAPABILITY=self.cap)
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.tmp.cleanup();os.environ.clear();os.environ.update(self.saved)
    def test_all_four_transport_paths_only_reach_loopback_broker(self):
        self.ex._invoke_bedrock_raw('coach_qwen','unused',BODY)
        self.ex._invoke_bedrock('coach_qwen','unused',{k:v for k,v in BODY.items() if k!='tools'})
        self.ex._invoke_vllm(self.base,'coach_qwen',BODY)
        self.ex._chat(self.base,'coach_qwen',[{'role':'user','content':'fixture'}])
        self.assertEqual(len(self.received),4)
        self.assertEqual(len(self.meter.ledger.export()),4)
        self.assertEqual(self.meter.actual_api_tokens,0)
        self.assertTrue(all(x['path']=='/v1/chat/completions' for x in self.received))
        self.assertTrue(all(x['body']['model']=='coach_qwen' and x['body']['temperature']==0 and x['body']['enable_thinking'] for x in self.received))
    def test_bedrock_helpers_hard_disabled(self):
        for name in ['_botocore_session','_bedrock_client','_to_converse','_from_converse']:
            with self.subTest(name=name),self.assertRaisesRegex(RuntimeError,'DISABLED'):getattr(self.ex,name)('fixture')
        self.assertNotIn('boto3',sys.modules)
    def test_no_ten_retry_or_rotation_override(self):
        from verse.runtime.bailian_adapter import ContractError as RuntimeContractError
        with self.assertRaises(RuntimeContractError):self.ex._invoke_bedrock_raw('coach_qwen','unused',BODY,max_retries=10)
        with self.assertRaises(ValueError):self.ex._vllm_base('coach_qwen',BODY,salt=1)
        self.assertEqual(self.received,[])
    def test_upstream_http_error_is_not_retried(self):
        from verse.runtime import bailian_adapter
        with patch.object(bailian_adapter,'post',side_effect=TimeoutError('fixture')) as mock:
            with self.assertRaises(bailian_adapter.TransportHardStop):self.ex._invoke_bedrock_raw('coach_qwen','unused',BODY)
            self.assertEqual(mock.call_count,1)
    def test_chroot_module_import_and_script_hard_refused(self):
        cp=subprocess.run([sys.executable,'-c','import verse.runtime.chroot_exec'],capture_output=True,text=True)
        self.assertNotEqual(cp.returncode,0);self.assertIn('CHROOT_EXEC_DISABLED',cp.stderr)
        cp=subprocess.run([sys.executable,'/code/patched/verse/runtime/chroot_exec.py'],capture_output=True,text=True)
        self.assertNotEqual(cp.returncode,0);self.assertIn('CHROOT_EXEC_DISABLED',cp.stderr)
        from verse.runtime.swe_env import SWEChrootSession
        with self.assertRaisesRegex(RuntimeError,'DISABLED'):SWEChrootSession('fixture')
    def test_direct_upstream_monolithic_driver_refused(self):
        cp=subprocess.run([sys.executable,'-m','verse.evolution.driver','--help'],capture_output=True,text=True)
        self.assertNotEqual(cp.returncode,0);self.assertIn('MONOLITHIC_DRIVER_DISABLED',cp.stderr)

class Assets(unittest.TestCase):
    def test_all_four_asset_surfaces_checked(self):
        for name in ['teacher_code/hooks.py','notes.md','prompt.md','skills/example.md']:
            with self.subTest(name=name):
                self.assertTrue(audit_text(name,'Read /vault/test_patch via solver_qwen'))
                self.assertTrue(audit_text(name,'Known training solution: source-answer-unique',banned_answers=['source-answer-unique']))
    def test_encoded_dynamic_and_io_hooks_rejected(self):
        for src in ['import os','x=open("/tmp/x")','x=eval("1")','x=().__class__','x=getattr(a,"x")']:
            with self.subTest(src=src):self.assertTrue(audit_text('teacher_code/hooks.py',src))
    def test_benign_generic_hooks_not_blanket_rejected(self):
        self.assertEqual(audit_text('teacher_code/hooks.py','class Hooks(BaseHooks):\n    def system_prompt(self, base):\n        return base + " Check output format."\n'),[])
    def test_source_ids_and_markdown_answer_tables_rejected(self):
        self.assertTrue(audit_text('notes.md','Case fixture-task-123 works',banned_task_ids=['fixture-task-123']))
        self.assertTrue(audit_text('skills/a.md','answers = {"case": 1}'))
    def test_fresh_s0_bytes_modes_no_target_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'s0';source.mkdir();(source/'task.py').write_text('clean=1\n');(source/'task.py').chmod(0o640)
            manifest=tree_manifest(source);fresh_s0(source,root/'target1',manifest);fresh_s0(source,root/'target2',manifest)
            (root/'target1/task.py').write_text('dirty=1\n')
            self.assertEqual(tree_manifest(root/'target2'),manifest);self.assertEqual(tree_manifest(source),manifest)
            with self.assertRaises(ValueError):fresh_s0(source,root/'target1',manifest)
            (source/'task.py').write_text('changed=1\n')
            with self.assertRaises(ValueError):fresh_s0(source,root/'target3',manifest)
    def test_abc_exact_coverage_remove_only_b(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);asset=root/'g';asset.mkdir();data=b'Generic engineering.\nSource-specific patch.\nGeneral meta rule.\n';(asset/'notes.md').write_bytes(data)
            pieces=data.splitlines(keepends=True);cursor=0;blocks=[]
            for i,(label,part) in enumerate(zip('ABC',pieces)):
                blocks.append({'id':str(i),'path':'notes.md','class':label,'start_byte':cursor,'end_byte':cursor+len(part),'sha256':hashlib.sha256(part).hexdigest(),'rationale':'synthetic reviewed fixture','reviewer':'offline-test','dependencies':[],'source_evidence':['synthetic fixture']});cursor+=len(part)
            m={'schema':'verse-abc/v1','source_tree_sha256':tree_manifest(asset)['tree_sha256'],'blocks':blocks};self.assertTrue(validate_blocks(asset,m));strip_b(asset,root/'clean',m)
            self.assertEqual((root/'clean/notes.md').read_bytes(),pieces[0]+pieces[2])
            bad=copy.deepcopy(m);bad['blocks'][1]['start_byte']+=1
            with self.assertRaises(ValueError):validate_blocks(asset,bad)
    def test_equal_frozen_control_envelopes_and_zero_api_launcher(self):
        config=json.loads(Path('/code/config.json').read_text());self.assertTrue(validate(config))
        self.assertFalse(config['arms']['I_textbook_verse_seed']['self_edit']);self.assertFalse(config['arms']['I_textbook_generic']['self_edit']);self.assertTrue(config['arms']['I0_aware_verse']['self_edit'])
        self.assertFalse(config['arms']['I0_aware_verse']['seed_wisdom'])
        bad=copy.deepcopy(config);bad['arms']['I_textbook_generic']['shared_template']['probes_per_candidate']=9
        with self.assertRaises(ValueError):validate(bad)
        for key,value in [('pid_namespace','host'),('network','host'),('cap_drop',''),('no_new_privileges',False)]:
            with self.subTest(profile=key):
                bad=copy.deepcopy(config);bad['container_profile'][key]=value
                with self.assertRaises(ValueError):validate(bad)
    def test_optimizer_loader_refuses_executor_role(self):
        from verse.evolution import meta_teacher
        with patch.dict(os.environ,{'VERSE_ROLE':'executor'}):
            with self.assertRaisesRegex(RuntimeError,'SEPARATE_OPTIMIZER_PROCESS'):meta_teacher.load_hooks('class Hooks(BaseHooks): pass')
            with self.assertRaisesRegex(RuntimeError,'SEPARATE_OPTIMIZER_PROCESS'):meta_teacher.HookedRuntime('class Hooks(BaseHooks): pass')
    def test_upstream_edit_guard_covers_markdown_not_only_python(self):
        from verse.evolution.meta_teacher import TeacherWorkspace
        with tempfile.TemporaryDirectory() as tmp:
            ws=TeacherWorkspace(tmp)
            for name in ['prompt.md','notes.md','skills/x.md','teacher_code/hooks.py']:
                with self.subTest(name=name):self.assertEqual(ws.validate_edits([{'path':name,'content':'Read /vault and call solver_qwen'}],[]),'PHASE2A_STATIC_ASSET_AUDIT_REJECTED')


class AdditionalBoundaries(unittest.TestCase):
    def test_launcher_refuses_any_evolution_and_does_not_read_key(self):
        with patch.dict(os.environ, {'DASHSCOPE_API_KEY':'synthetic-not-a-credential'}):
            cp=subprocess.run([sys.executable,'/code/launch.py','--config','/code/config.json'],capture_output=True,text=True)
            self.assertNotEqual(cp.returncode,0);self.assertIn('NO_EVOLUTION_LAUNCH_IN_PHASE2A',cp.stderr)
            cp=subprocess.run([sys.executable,'/code/launch.py','--config','/code/config.json','--validate-only'],capture_output=True,text=True)
            self.assertEqual(cp.returncode,0);self.assertEqual(json.loads(cp.stdout)['tokens'],0)
    def test_optimizer_hash_mismatch_before_hook_execution(self):
        from isolation import load_optimizer_hooks
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'VERSE_ROLE':'optimizer'}):
            root=Path(tmp);(root/'teacher_code').mkdir();p=root/'teacher_code/hooks.py';p.write_text('class Hooks(BaseHooks): pass')
            with self.assertRaisesRegex(ValueError,'SHA mismatch'):load_optimizer_hooks(p,'0'*64)
    def test_schema_local_refs_unions_and_external_ref_refusal(self):
        schema={'$defs':{'arg':{'type':['string','null']}},'type':'object','properties':{'a':{'$ref':'#/$defs/arg'}},'required':['a']}
        validate_schema({'a':None},schema)
        with self.assertRaises(ContractError):validate_schema({'a':3},schema)
        with self.assertRaises(ContractError):validate_schema({}, {'$ref':'https://example.com/schema'})
    def test_neutral_control_has_no_common_strategy_suffix(self):
        config=json.loads(Path('/code/config.json').read_text());assembly=config['initial_prompt_assembly']
        self.assertFalse(assembly['upstream_history_text_strategy_suffix_used'])
        self.assertEqual(hashlib.sha256(Path('/code/neutral_optimizer_contract.txt').read_bytes()).hexdigest(),assembly['common_contract_sha256'])
        text=Path('/code/neutral_optimizer_contract.txt').read_text().lower()
        self.assertNotIn('highest-value',text);self.assertNotIn('omission failures',text)


class SymlinkBoundary(unittest.TestCase):
    def test_directory_and_file_symlinks_rejected_before_traversal(self):
        from isolation import audit_asset
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);asset=root/'asset';asset.mkdir();outside=root/'private';outside.mkdir();(outside/'label').write_text('synthetic hidden value')
            (asset/'skills').symlink_to(outside,target_is_directory=True)
            self.assertTrue(any(x['category']=='symlink_asset' for x in audit_asset(asset)))
            with self.assertRaises(ValueError):tree_manifest(asset)


class ProviderAuthorization(unittest.TestCase):
    def test_false_authorization_never_reads_a_provider_key(self):
        from api_runtime import BailianProvider
        supplier=unittest.mock.Mock(side_effect=AssertionError('credential reader invoked'))
        with self.assertRaisesRegex(PermissionError,'ZERO_API'):
            BailianProvider({'verse_remote_api_authorized':False,'model_calls_allowed':False},'https://example.com/v1',supplier)
        supplier.assert_not_called()
    def test_socket_bridge_has_role_binding_and_budget_before_provider(self):
        from api_runtime import start_uds
        from frontend_bridge import start
        from adapter import post
        def fixture(body):return response(tool=False)
        fixture.synthetic_fixture=True
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);b=OfflineBroker(root,{'optimizer':('coach_qwen','qwen4-max')},provider=fixture)
            cap=b.issue('optimizer',85);uds,ut=start_uds(root/'role.sock',b);bridge,bt=start(str(root/'role.sock'))
            base='http://127.0.0.1:'+str(bridge.server_port)+'/v1'
            try:
                body=encode('coach_qwen',{k:v for k,v in BODY.items() if k!='tools'},'coach_qwen')
                self.assertEqual(post(body,base,cap)['usage']['total_tokens'],18)
                import urllib.error
                with self.assertRaises(urllib.error.HTTPError) as caught:post({**body,'model':'solver_qwen'},base,cap)
                self.assertEqual(caught.exception.code,400);self.assertEqual(len(b.ledger.export()),1);self.assertEqual(b.paid_provider_calls,0)
            finally:
                bridge.shutdown();bridge.server_close();bt.join();uds.shutdown();uds.server_close();ut.join()


class AccountingTelemetry(unittest.TestCase):
    def test_role_model_parameters_cache_missing_and_fake_cost_distinct(self):
        def fixture(body):return response(tool=False)
        fixture.synthetic_fixture=True
        with tempfile.TemporaryDirectory() as tmp:
            b=OfflineBroker(Path(tmp),{'optimizer_probe':('coach_qwen','qwen4-max')},provider=fixture)
            cap=b.issue('optimizer_probe',1);b.dispatch(cap,encode('coach_qwen',BODY,'coach_qwen'))
            row=b.ledger.export()[0]
            self.assertEqual(row['accounting_role'],'coach_meta');self.assertEqual(row['max_output_tokens'],32768)
            self.assertTrue(row['thinking_enabled']);self.assertEqual(row['temperature'],0)
            self.assertIsNone(row['cached_input_tokens']);self.assertFalse(row['cache_telemetry_known'])
            self.assertTrue(row['simulation_only']);self.assertEqual(b.actual_api_tokens,0);self.assertEqual(b.paid_provider_calls,0)
    def test_real_broker_refuses_current_config(self):
        from broker import MeteredBroker
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(Rejected,'ZERO_API'):
                MeteredBroker(Path(tmp),{},None,{'verse_remote_api_authorized':False,'model_calls_allowed':False})


class CompleteSourceTreeIdentity(unittest.TestCase):
    def test_empty_directory_and_mode_are_part_of_s0_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'skills').mkdir();before=tree_manifest(root)
            (root/'extra-empty').mkdir();self.assertNotEqual(tree_manifest(root)['tree_sha256'],before['tree_sha256'])
            (root/'extra-empty').rmdir();self.assertEqual(tree_manifest(root),before)
            (root/'skills').chmod(0o700);self.assertNotEqual(tree_manifest(root)['tree_sha256'],before['tree_sha256'])


class DirectOptimizerRuntime(unittest.TestCase):
    def test_real_hooks_load_without_eager_evolution_registry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'teacher_code').mkdir();asset=root/'teacher_code/hooks.py'
            source='class Hooks(BaseHooks):\n    def system_prompt(self, base):\n        return base + " Generic fixture."\n'
            asset.write_text(source);digest=hashlib.sha256(source.encode()).hexdigest()
            code='from isolation import load_optimizer_hooks;import sys;from pathlib import Path;h=load_optimizer_hooks(Path(sys.argv[1]),sys.argv[2]);assert h.system_prompt("x")=="x Generic fixture.";assert "verse.evolution" not in sys.modules;assert "verse.runtime.executor" not in sys.modules'
            with patch.dict(os.environ,{'VERSE_ROLE':'optimizer'}):
                cp=subprocess.run([sys.executable,'-c',code,str(asset),digest],capture_output=True,text=True,timeout=30)
            self.assertEqual(cp.returncode,0,cp.stderr)


class OfficialGraderNoiseBoundary(unittest.TestCase):
    def test_fixed_task_partition_has_no_overlap_or_omission(self):
        from qualification_selection import selected
        rows=[{'domain':d,'case_id':hashlib.sha256((d+str(i)).encode()).hexdigest()[:24]} for d in ('swe','tb') for i in range(181)]
        groups=[{r['case_id'] for r in rows if selected(r,d,s,4)} for d in ('swe','tb') for s in range(4)]
        self.assertEqual(set.union(*groups),{r['case_id'] for r in rows})
        self.assertEqual(sum(map(len,groups)),len(rows))
        for kwargs in ({'shard':4,'shards':4},{'shards':0},{'shard':True},{'domain':'test'}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):selected(rows[0],**kwargs)

    def test_setup_uid_errors_cannot_override_real_pytest_result(self):
        from benchmark_runtime import strict_pytest_verdict
        from verse.runtime.tb_env import _phi_from_pytest
        output='============================== 2 passed in 0.02s ===============================\nE: setgroups 65534 failed - setgroups (1: Operation not permitted)\n'
        self.assertEqual(_phi_from_pytest(output),0.0)
        self.assertEqual(strict_pytest_verdict(output),1.0)
        self.assertEqual(strict_pytest_verdict('=== 2 failed in 0.01s ===\nE: setgroups 65534 failed'),0.0)
        self.assertIsNone(strict_pytest_verdict('E: setgroups 65534 failed'))
        self.assertEqual(strict_pytest_verdict('=== 1 failed in 0.01s ===\n=== 2 passed in 0.02s ==='),0.0)
        self.assertEqual(strict_pytest_verdict('2 passed in 0.02s'),1.0)


class ScratchIndependentArchive(unittest.TestCase):
    def test_read_only_tree_ipc_and_quota_summary_are_lossless(self):
        import errno
        import io
        import socket
        import tarfile
        from evidence import pack
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'data.txt').write_bytes(b'original scientific bytes\x00')
            (root/'data.txt').chmod(0o640);(root/'link').symlink_to('data.txt')
            (root/'worker_summary.json').write_bytes(b'old summary')
            os.mkfifo(root/'pipe');sock=socket.socket(socket.AF_UNIX);sock.bind(str(root/'role.sock'))
            summary=b'{"scratch_quota_exhausted_before_archive":true}'
            original_open=Path.open
            def no_scratch_writes(path,mode='r',*args,**kwargs):
                if any(c in mode for c in 'wax+'):raise OSError(errno.EDQUOT,'synthetic exhausted scratch')
                return original_open(path,mode,*args,**kwargs)
            try:
                with patch.object(Path,'open',no_scratch_writes):
                    payload,receipt=pack(root,overrides={'worker_summary.json':summary})
                self.assertTrue(receipt['archive_generated_in_memory']);self.assertEqual(receipt['scratch_archive_bytes_written'],0)
                self.assertEqual(hashlib.sha256(payload).hexdigest(),receipt['sha256'])
                with tarfile.open(fileobj=io.BytesIO(payload),mode='r:gz') as archive:
                    declared=json.load(archive.extractfile('output/ARCHIVE_SHA256.json'));actual={}
                    for member in archive.getmembers():
                        if member.name.endswith('/ARCHIVE_SHA256.json'):continue
                        data=member.linkname.encode() if member.issym() else archive.extractfile(member).read()
                        row={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'symlink' if member.issym() else 'file'}
                        if member.issym():row['target']=member.linkname
                        actual[member.name]=row
                    self.assertEqual(actual,declared);self.assertEqual(len(actual),receipt['members'])
                    self.assertEqual(archive.extractfile('output/worker_summary.json').read(),summary)
                    self.assertEqual(archive.extractfile('output/data.txt').read(),b'original scientific bytes\x00')
                    self.assertEqual(archive.getmember('output/data.txt').mode,0o640)
                    omitted=json.load(archive.extractfile('output/EPHEMERAL_OMISSIONS.json'))
                    self.assertEqual({(x['path'],x['type']) for x in omitted},{('pipe','ephemeral_fifo'),('role.sock','ephemeral_unix_socket')})
                self.assertEqual((root/'worker_summary.json').read_bytes(),b'old summary')
                self.assertEqual({p.name for p in root.iterdir()},{'data.txt','link','worker_summary.json','pipe','role.sock'})
            finally:sock.close()
