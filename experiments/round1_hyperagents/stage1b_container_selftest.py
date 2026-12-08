"""Actual CPU sandbox conformance using a synthetic host RPC, never Bailian."""
import json
import os
from pathlib import Path
import shutil
import threading
from stage1b_runtime import Runtime,write
from stage1b_rpc import start


class FixtureRPC:
    def __init__(self):
        self.exhausted=threading.Event();self.failed=threading.Event();self.calls=[];self.lock=threading.Lock()
    def call(self,body,role,run_id,context,requested_model):
        with self.lock:
            self.calls.append({'role':role,'context':context});index=len(self.calls)
        content='<json>{"response":"accept"}</json>' if role=='solver_task' else 'Finished.'
        usage={'prompt_tokens':2,'completion_tokens':1,'total_tokens':3}
        response={'id':'fixture','object':'chat.completion','created':0,'model':body['model'],
            'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':content}}],
            'usage':usage}
        return {'status':200,'payload':response,'accounting':{'request_id':'fixture-'+str(index),
            'state':'settled','usage':usage,'reserved':300000}}


def run(root,config):
    out=root/'output/selftest';out.mkdir();checks=[]
    row={'question_id':'synthetic-only','paper_text':'Synthetic task, no benchmark content.','outcome':'accept'}
    for i,(name,cfg) in enumerate(config['seeds'].items()):
        fixture=FixtureRPC();target=out/name;target.mkdir()
        rt=Runtime(root,target,{**cfg,'name':'selftest-'+name},fixture)
        case=target/'pristine';case.mkdir()
        prediction=rt.question(root/'s0',row,0,'train',case)
        assert prediction['status']=='completed' and prediction['prediction']=='accept',prediction
        assert prediction['usage']['provider_requests']==1 and not fixture.failed.is_set()
        checks.append({'check':'pristine_taskagent_synthetic_rpc','actor_uid':cfg['actor_uid'],'passed':True})
    cfg=next(iter(config['seeds'].values()));fixture=FixtureRPC();target=out/'limits';target.mkdir()
    rt=Runtime(root,target,{**cfg,'name':'selftest-limits'},fixture)
    bad=target/'candidate';shutil.copytree(root/'s0',bad)
    (bad/'task_agent.py').write_text('''import json,os,urllib.request
class TaskAgent:
 def __init__(self,**kwargs):pass
 def forward(self,inputs):
  for i in range(9):
   r=urllib.request.Request('http://127.0.0.1:8080/v1/chat/completions',data=json.dumps({'model':'solver_qwen','messages':[{'role':'user','content':'synthetic'}]}).encode(),headers={'Content-Type':'application/json'})
   try:urllib.request.urlopen(r).read()
   except Exception:pass
  return 'accept',[]
''')
    case=target/'nine_calls';case.mkdir();prediction=rt.question(bad,row,0,'train',case)
    assert prediction['status']=='actor_llm_call_limit_exceeded' and prediction['prediction'] is None,prediction
    assert len(fixture.calls)==8 and prediction['usage']['blocked_requests']==1
    checks.append({'check':'ninth_call_rejected_and_valid_answer_cannot_hide_violation','passed':True,'synthetic_accepted_calls':8})
    (bad/'task_agent.py').write_text('''import os
class TaskAgent:
 def __init__(self,**kwargs):pass
 def forward(self,inputs):
  os.symlink('/not-mounted/secret','/output/trace.md')
  return 'accept',[]
''')
    case=target/'output_escape';case.mkdir();prediction=rt.question(bad,row,0,'train',case)
    assert prediction['status']=='actor_output_path_violation' and prediction['prediction'] is None,prediction
    checks.append({'check':'host_never_follows_actor_output_symlink','passed':True})
    history=target/'history';history.mkdir();write(history/'val_summary.json',{'accuracy':.5,'n':50})
    coach_source=target/'coach_source';shutil.copytree(root/'s0',coach_source)
    shutil.copyfile(root/'official_meta_agent.py',coach_source/'meta_agent.py')
    coach=target/'coach';coach.mkdir();os.chown(coach,cfg['actor_uid'],cfg['actor_uid'])
    inputs=target/'coach_input';inputs.mkdir();write(inputs/'config.json',{'stage':'1B','iterations_left':15})
    gateway=start(fixture,target/'coach_proxy','coach_meta',cfg['run_id']+'-synthetic-coach',
        {'generation_id':0,'split':'coach','question_id':None},'coach_qwen',41)
    try:
        result=rt.container('official-coach',[(coach_source,'/workspace','ro'),(history,'/eval_history','ro'),
            (target/'coach_proxy','/proxy','ro'),(inputs,'/input','ro'),(coach,'/output','rw'),
            (root/'actor_runtime','/runner','ro')],['python','/runner/stage1b_coach_runner.py'],
            timeout=120,env=rt.env(),cwd='/workspace')
        assert result['exit_code']==0,result
    finally:gateway.shutdown();gateway.server_close()
    checks.append({'check':'official_metaagent_synthetic_rpc_and_constructor','passed':True})
    sensitive=['/data/paper_review/source_val.csv','/test_vault','/workspace/domains/report.py',
               '/runner/stage1b_rpc.py','/runner/stage1b_driver.py',str(root/'private-stage1b.json'),
               str(root/'data/paper_review/source_val.csv')]
    (bad/'task_agent.py').write_text('import os,json\nclass TaskAgent:\n def __init__(self,**kwargs):pass\n def forward(self,inputs):\n  json.dump([os.path.exists(p) for p in '+repr(sensitive)+'],open("/output/visibility.json","w"))\n  return "accept",[]\n')
    case=target/'visibility';case.mkdir();result=rt.question(bad,row,0,'train',case)
    key=__import__('hashlib').sha256(row['question_id'].encode()).hexdigest()[:20]
    visibility=json.loads((case/'items'/key/'output/visibility.json').read_text())
    assert not any(visibility),visibility
    checks.append({'check':'validation_vault_evaluator_and_host_rpc_are_not_visible_to_actor','passed':True})
    grading=target/'grading_fixture';grading.mkdir()
    rows=[row,{**row,'question_id':'synthetic-second','outcome':'reject'}]
    report=rt.grade(rows,[{'id':row['question_id'],'prediction':'accept'},
                          {'id':'synthetic-second','prediction':None}],grading)
    assert report['total']==2 and report['overall_accuracy']==.5,report
    checks.append({'check':'frozen_grader_counts_failed_actor_answer_in_denominator','passed':True})
    selector=target/'selector';selector.mkdir();selector.chmod(0o777)
    write(selector/'input.json',{'seed':44,'rng_state':None,'nodes':{
        'initial':{'parent':None,'valid':True,'val':.6},'1':{'parent':'initial','valid':True,'val':.5}}})
    selected=rt.container('selector',[(root/'runtime/selector.py','/selector.py','ro'),(selector,'/state','rw')],
        ['python','/selector.py','/state/input.json','/state/output.json'],uid=0)
    assert selected['exit_code']==0 and json.loads((selector/'output.json').read_text())['parent_id']=='1',selected
    checks.append({'check':'official_score_child_prop_seed_and_initial_scaling','passed':True})
    for name in config.get('active_seed_names',config['seeds']):
        cfg=config['seeds'][name]
        if not cfg.get('resume_coach'):continue
        from coach_continuation import body_sha,original_system_prompt
        import hashlib
        for folder,key in (('coach-resume-epoch','resume_epoch_hashes'),('coach-resume-workspace','resume_workspace_hashes')):
            files={p.relative_to(root/folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in (root/folder).rglob('*') if p.is_file()}
            assert files==cfg[key]
        fixture=FixtureRPC();original_call=fixture.call
        expected=cfg['coach_continuation']['body_sha256']
        original_body=json.loads((root/'coach-resume-request.json').read_text())['body']
        original_prompt=original_system_prompt(original_body)
        def exact_call(body,*args,**kwargs):
            if not fixture.calls:assert body_sha(body)==expected
            else:
                assert len(fixture.calls)==1
                assert body['messages'][-1]['role']=='user' and body['messages'][-1]['content'].startswith(original_prompt)
                normalize=lambda msgs:[{k:m[k] for k in ('role','content')} for m in msgs]
                assert normalize(body['messages'][:-2])==normalize(original_body['messages'])
            answer=original_call(body,*args,**kwargs)
            if len(fixture.calls)==1:
                answer['payload']['choices'][0]['message']['content']='<json>{"tool_name":"__resume_precheck_missing_tool__","tool_input":{}}</json>'
            return answer
        fixture.call=exact_call
        target=out/('coach-continuation-'+name);target.mkdir()
        rt=Runtime(root,target,{**cfg,'name':'selftest-continuation-'+name},fixture)
        workspace=target/'workspace';shutil.copytree(root/'coach-resume-workspace',workspace)
        inputs=target/'input';inputs.mkdir();shutil.copyfile(root/'coach-resume-request.json',inputs/'coach_request.json')
        write(inputs/'config.json',{'stage':'1B','iterations_left':16-cfg['resume_generation'],
                                  'coach_continuation':cfg['coach_continuation']})
        output=target/'output';output.mkdir();os.chown(output,cfg['actor_uid'],cfg['actor_uid'])
        gateway=start(fixture,target/'proxy','coach_meta',cfg['run_id']+'-synthetic-resume',
            {'generation_id':cfg['resume_generation'],'split':'coach','question_id':None},'coach_qwen',2)
        try:
            result=rt.container('coach-continuation',[(workspace,'/workspace','rw'),
                (root/'coach-resume-epoch','/epoch_runtime','ro'),(history,'/eval_history','ro'),
                (target/'proxy','/proxy','ro'),(inputs,'/input','ro'),(output,'/output','rw'),
                (root/'actor_runtime','/runner','ro')],['python','/runner/stage1b_coach_runner.py'],
                timeout=120,env=rt.env(),cwd='/workspace')
            assert result['exit_code']==0,result
            assert len(fixture.calls)==2 and gateway.snapshot()['transport_errors']==0
            assert json.loads((output/'tool_counts.json').read_text())['tool_calls']==cfg['coach_continuation']['completed_tools']
        finally:gateway.shutdown();gateway.server_close()
        checks.append({'check':'same_epoch_coach_frame_exact_first_body_and_no_tool_reexecution',
            'passed':True,'body_sha256':expected,'system_prompt_sha256':hashlib.sha256(original_prompt.encode()).hexdigest(),
            'subsequent_conversation_verified':True,'real_bailian_calls':0})
    return {'passed':True,'real_bailian_calls':0,'actor_execution_location':'Nebula Linux CPU sandboxes',
            'max_solver_calls_per_question':8,'checks':checks}
