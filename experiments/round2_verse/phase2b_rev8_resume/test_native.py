"""Rev5 native-only zero-token contracts; executed on Nebula Linux."""
import copy
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from .codec_core import ContractError,decode,encode,native_choice,validate_wire
from .native_streaming import collect_sse,IncompleteStream
from .budget import Phase2BBudget,BudgetStop,OptionalModelStop,migrate_rev4_copy

TOOLS=[{'name':'echo','description':'Exact value','input_schema':{'type':'object','properties':{'value':{}},'required':['value'],'additionalProperties':False}}]
VALUE={'diff':'--- a/example.py\n+++ b/example.py\n@@ -1 +1 @@\n-VALUE = "before\\path"\n+VALUE = "after\\path"\n','nested':{'a':[{'note':'quote " and slash \\ and newline\n第二行'}]}}
REASON='完整\n"\\ reasoning \t'
def call(value=VALUE,identity='a',name='echo'):
    return {'id':identity,'type':'function','function':{'name':name,'arguments':json.dumps({'value':value},ensure_ascii=False)}}
def response(calls=None,text=None,finish=None):
    calls=[call()] if calls is None else calls
    return {'choices':[{'finish_reason':finish or ('tool_calls' if calls else 'stop'),'message':{'role':'assistant','content':text,'tool_calls':calls,'reasoning_content':REASON}}],'usage':{'prompt_tokens':2,'completion_tokens':3,'total_tokens':5}}
def wire(messages,**extra):return encode('solver_qwen',{'messages':messages,'tools':TOOLS,**extra},'solver_qwen',message_limit=220)
def frames(rows):return [b'data: '+json.dumps(r,ensure_ascii=False).encode()+b'\n' for r in rows]+[b'data: [DONE]\n']

class NativeContracts(unittest.TestCase):
    def test_native_01_exact_definition_no_text_envelope(self):
        v=wire([{'role':'user','content':'x'}]);self.assertEqual(v['tools'][0],{'type':'function','function':{'name':'echo','description':'Exact value','parameters':TOOLS[0]['input_schema']}});self.assertEqual(v['messages'][0]['content'],'');self.assertEqual(v['tool_choice'],'auto')
    def test_native_02_multiline_nested_exact_decode(self):
        d=decode(response(),TOOLS);self.assertEqual(d['content'][0]['input'],{'value':VALUE});self.assertEqual(d['reasoning_content'],REASON)
    def test_native_03_parallel_pairing_history_reasoning(self):
        d=decode(response([call(identity='a'),call('第二行',identity='b')]),TOOLS)
        v=wire([{'role':'user','content':'x'},{'role':'assistant','content':d['content'],'reasoning_content':d['reasoning_content']},{'role':'user','content':[{'type':'tool_result','tool_use_id':i,'content':'untouched','is_error':i=='a'} for i in ('a','b')]+[{'type':'text','text':'下一步'}]}])
        self.assertEqual([m['role'] for m in v['messages']],['system','user','assistant','tool','tool','user']);self.assertEqual(v['messages'][2]['reasoning_content'],REASON);self.assertEqual(json.loads(v['messages'][2]['tool_calls'][0]['function']['arguments']),{'value':VALUE});self.assertEqual(json.loads(v['messages'][3]['content']),{'is_error':True,'content':'untouched'});self.assertEqual(v['messages'][4]['content'],'untouched')
    def test_native_04_absent_reasoning_not_fabricated(self):
        r=response();del r['choices'][0]['message']['reasoning_content'];self.assertNotIn('reasoning_content',decode(r,TOOLS));v=wire([{'role':'user','content':'x'},{'role':'assistant','content':'done'}]);self.assertNotIn('reasoning_content',v['messages'][-1])
    def test_native_05_out_of_order_fragment_stream(self):
        a=call(identity='call-a');b=call('中文',identity='call-b');rows=[]
        for i,c in ((1,b),(0,a)):
            rows.append({'choices':[{'index':0,'delta':{'tool_calls':[{'index':i,'id':c['id'][:4],'type':'function','function':{'name':'ec','arguments':c['function']['arguments'][:4]}}],'reasoning_content':'思' if i else '考','content':'a'}}]})
        for i,c in ((0,a),(1,b)):
            rows.append({'choices':[{'delta':{'tool_calls':[{'index':i,'id':c['id'][4:],'function':{'name':'ho','arguments':c['function']['arguments'][4:]}}]}}]})
        rows+=[{'choices':[{'delta':{},'finish_reason':'tool_calls'}]},{'choices':[],'usage':{'prompt_tokens':2,'completion_tokens':3,'total_tokens':5}}]
        r=collect_sse(frames(rows));self.assertEqual(r['choices'][0]['message']['tool_calls'],[a,b]);self.assertEqual(r['choices'][0]['message']['reasoning_content'],'思考');self.assertEqual(r['choices'][0]['message']['content'],'aa');self.assertEqual(len(decode(r,TOOLS)['content']),3)
    def test_native_06_required_and_function_forced_rejected(self):
        for choice in ('required',{'type':'any'},{'type':'tool','name':'echo'},{'type':'function','function':{'name':'echo'}},'echo'):
            with self.subTest(choice=choice),self.assertRaises(ContractError):wire([{'role':'user','content':'x'}],tool_choice=choice)
        self.assertEqual(native_choice({'type':'none'}),'none')
    def test_native_07_content_never_parsed_as_calls(self):
        for text in ('```json\n{}\n```',json.dumps({'text':'','tool_calls':[call()]})):
            d=decode(response([],text),TOOLS);self.assertEqual(d['content'],[{'type':'text','text':text}])
    def test_native_08_no_second_unescape(self):
        value='literal \\n \\u4e2d \\\\ "';d=decode(response([call(value)]),TOOLS);self.assertEqual(d['content'][0]['input']['value'],value)
    def test_native_09_invalid_arguments_json(self):
        for raw in ('{"value":','{"value":1,"value":2}','{"value":NaN}'):
            c=call();c['function']['arguments']=raw
            with self.assertRaises(ContractError):decode(response([c]),TOOLS)
    def test_native_10_schema_unknown_missing_duplicate_ids(self):
        bads=[[call(name='unknown')],[call(identity='')],[call(),call()]];c=call();c['function']['arguments']='{"extra":1}';bads.append([c])
        for calls in bads:
            with self.assertRaises(ContractError):decode(response(calls),TOOLS)
    def test_native_11_missing_usage_and_length_rejected(self):
        for r in (response(finish='length'),response()):
            if r['choices'][0]['finish_reason']!='length':del r['usage']
            with self.assertRaises(ContractError):decode(r,TOOLS)
    def test_native_12_none_rejects_tools_and_finish_mismatch(self):
        with self.assertRaises(ContractError):decode(response(),TOOLS,{'type':'none'})
        with self.assertRaises(ContractError):decode(response(finish='stop'),TOOLS)
    def test_native_13_order_and_missing_pair_refused(self):
        d=decode(response([call(identity='a'),call(identity='b')]),TOOLS)
        for ids in ([],['b','a'],['a','a']):
            messages=[{'role':'user','content':'x'},{'role':'assistant','content':d['content']},{'role':'user','content':[{'type':'tool_result','tool_use_id':i,'content':''} for i in ids]}]
            with self.assertRaises(ContractError):wire(messages)
    def test_native_14_native_66_rounds_lossless(self):
        messages=[{'role':'user','content':'x'}]
        for i in range(66):
            d=decode(response([call(identity=str(i))]),TOOLS);messages.extend([{'role':'assistant','content':d['content'],'reasoning_content':REASON},{'role':'user','content':[{'type':'tool_result','tool_use_id':str(i),'content':'原始'}]}])
        v=wire(messages);self.assertEqual(len(v['messages']),134);self.assertEqual(v['messages'][-2]['reasoning_content'],REASON);self.assertEqual(v['messages'][-1]['content'],'原始')
    def test_native_15_pinned_active_paths_no_forced_choice(self):
        root=Path('/code');audit=json.loads((root/'phase2b_rev8_resume/upstream_tool_choice_audit.json').read_text());self.assertEqual(audit['upstream_commit'],'d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9');self.assertTrue(audit['active_SWE_IMO_paths_do_not_depend_on_forced_choice'])
        for name in ('actor.py','native_executor.py'):
            text=(root/'phase2b_rev8_resume'/name).read_text();self.assertNotIn("['tool_choice']",text);self.assertIn('reasoning_content',text)
        for row in audit['pinned_source_files']:self.assertEqual(hashlib.sha256((root/'upstream-choice-audit'/row['path']).read_bytes()).hexdigest(),row['sha256'])
    def test_native_16_stream_absent_reasoning_no_fake_empty(self):
        r=collect_sse(frames([{'choices':[{'delta':{'content':'ok'},'finish_reason':'stop'}],'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}}]));self.assertNotIn('reasoning_content',r['choices'][0]['message'])
    def test_native_17_stream_missing_finish_or_usage_rejected(self):
        for r in ({'choices':[{'delta':{'content':'x'},'finish_reason':'stop'}]},{'choices':[],'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}}):
            with self.assertRaises(IncompleteStream):collect_sse(frames([r]))
    def test_native_18_model_platform_policy_is_explicit(self):
        root=Path('/code/phase2b_rev8_resume');d=json.loads((root/'official_probe_limits.json').read_text());self.assertEqual(d['platform_parameters']['glm-5']['extra_body'],{'tool_stream':True});self.assertEqual(d['platform_parameters']['default']['tool_stream'],'omitted');self.assertEqual(d['optional_model_cap'],600000)
    def test_native_19_authorized_ledger_migration_rows_unchanged(self):
        with tempfile.TemporaryDirectory(prefix='phase2b_rev6-') as t:
            p=Path(t)/'ledger.db';db=sqlite3.connect(p);db.execute('CREATE TABLE settings(id INTEGER PRIMARY KEY,policy TEXT,stopped INTEGER)');db.execute('CREATE TABLE events(id TEXT PRIMARY KEY,stage TEXT,role TEXT,model TEXT,bound INTEGER,used INTEGER,state TEXT,metadata TEXT)');prior={'limit':20000000,'subcaps':{'2B-0':0,'2B-1':2500000,'2B-2':5500000,'2B-3':12000000},'simulation_only':False};db.execute('INSERT INTO settings VALUES(1,?,0)',(json.dumps(prior),))
            for i in range(284):db.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?)',(str(i),'2B-1','executor','qwen3.6-plus-2026-04-02',300000,671444 if i==0 else 1,'settled','{}'))
            db.commit();before=db.execute('SELECT * FROM events').fetchall();db.close()
            with self.assertRaises(PermissionError):migrate_rev4_copy(p,'unapproved')
            proof=migrate_rev4_copy(p,'1e3a4c72ae1777cc173b2d62d4a3221a9aecff991fdb2589a3632e0e9bffbac8');self.assertTrue(proof['historical_rows_byte_values_unchanged']);budget=Phase2BBudget(p);self.assertEqual(budget.db.execute('SELECT * FROM events').fetchall(),before);self.assertEqual(budget.export()['confirmed_tokens'],671727);budget.db.close()
    def test_native_20_optional_fuse_does_not_stop_primary(self):
        with tempfile.TemporaryDirectory() as t:
            b=Phase2BBudget(Path(t)/'b.db');rid=b.reserve('2B-1','executor','glm-5',500000,{});b.settle(rid,{'prompt_tokens':499999,'completion_tokens':1,'total_tokens':500000})
            with self.assertRaises(OptionalModelStop):b.reserve('2B-1','executor','glm-5',100001,{})
            rid=b.reserve('2B-1','optimizer','qwen4-max',300000,{});self.assertIsInstance(rid,str);self.assertFalse(b.export()['stopped']);b.db.close()
