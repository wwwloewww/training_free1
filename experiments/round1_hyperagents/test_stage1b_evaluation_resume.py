"""A synthetic driver recovery cannot rerun a coach or redraw its parent."""
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from experiments.round1_hyperagents.firewall import snapshot,hashes


class EvaluationResumeTests(unittest.TestCase):
    def test_post_coach_recovery_keeps_parent_rng_candidate_and_original_interruption(self):
        self.run_resume_case()

    def test_interrupted_coach_continues_once_with_same_parent_rng_and_prior_workspace(self):
        self.run_resume_case(coach=True)

    def test_post_coach_unknown_usage_propagates_null_but_preserves_known_lower_bound(self):
        self.run_resume_case(unknown=True)

    def run_resume_case(self,coach=False,unknown=False):
        modules={name:importlib.import_module('experiments.round1_hyperagents.'+name) for name in
                 ('firewall','edit_policy','eval_access_watch','stage1b_assets','stage1b_rules','stage1b_rpc','stage1b_runtime')}
        spec=importlib.util.spec_from_file_location('synthetic_resume_driver',Path(__file__).with_name('stage1b_driver.py'))
        driver=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,modules):spec.loader.exec_module(driver)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);out=root/'output/s3';stage=out/'generations/2';stage.mkdir(parents=True)
            def write(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value))
            for source in (root/'s0',out/'initial_code',out/'generations/1/admitted_source',stage/'admitted_source'):
                source.mkdir(parents=True,exist_ok=True);(source/'task_agent.py').write_text('x=1\n')
                if source!=root/'s0':(source/'meta_agent.py').write_text('x=2\n')
            (root/'official_meta_agent.py').write_text('x=2\n')
            if coach:
                (stage/'admitted_source/task_agent.py').write_text('x=3\n')
                import shutil
                shutil.copytree(stage/'admitted_source',stage/'workspace')
                (stage/'coach_output').mkdir();(stage/'coach_output/meta.md').write_text('original log\n')
                (root/'coach-resume-request.json').write_text('{"body":{}}')
            candidate_hashes=hashes(snapshot(stage/'admitted_source'))
            (out/'eval_history/initial').mkdir(parents=True);(out/'trusted_rpc_calls.jsonl').write_text('')
            g0={'source_train':{'accuracy':.5},'source_val':{'accuracy':.5}}
            complete={'generation_id':1,'parent_id':'initial','valid_parent':True,'source_val_accuracy':.6,
                      'eligible_explicit_meta_change':False}
            interrupted={'generation_id':2,'parent_id':'1','status':'interrupted_infrastructure_failed','valid_diff':True,
                'valid_parent':False,'syntax_and_import_smoke_passed':True,'firewall':{'accepted':True},
                'wall_seconds':7.5,'source_train_accuracy':None,'source_val_accuracy':None}
            if coach:interrupted['valid_diff']=False
            write(out/'seed_state.json',{'status':'infrastructure_failed','seed':44,'current_generation':2,
                'gen0':g0,'admissions':[complete,interrupted],'elapsed_seconds':12.34})
            original_manifest='\n'.join(map(json.dumps,[complete,interrupted]))+'\n'
            (out/'admission_manifest.jsonl').write_text(original_manifest)
            write(out/'nodes.json',{'initial':{'path':'stale','parent':None,'valid':True,'train':.5,'val':.5},
                '1':{'path':'stale','parent':'initial','valid':True,'train':.6,'val':.6}})
            write(out/'selector_rng_state.json',['previous-draw'])
            write(stage/'selector_output.json',{'parent_id':'1','rng_state':['original-second-draw']})
            write(out/'checkpoint_ack.json',{'generation':2})
            cfg={'seed':44,'resume_evolution':True,'resume_generation':2,'replay_generation':2,'start_slot':300,
                 'resume_admitted_source_hashes':candidate_hashes,'resume_provenance':{'synthetic':True},'reconciliation_events':[]}
            if coach:cfg.update(resume_coach=True,actor_uid=os.getuid(),run_id='synthetic',
                resume_workspace_hashes=candidate_hashes,resume_epoch_hashes=hashes(snapshot(out/'generations/1/admitted_source')),
                prior_coach_accounting=[{'request_id':'old-call','state':'settled','usage':{'total_tokens':3},'reserved':300000}],
                coach_continuation={'completed_tools':37,'body_sha256':'fixture'})
            write(root/'private-stage1b.json',{'seeds':{'s3':cfg}})
            rpc=SimpleNamespace(exhausted=threading.Event(),failed=threading.Event())
            coach_runs=[]
            class Runtime:
                def __init__(self,*args):
                    self.rows={s:[{'question_id':s+str(i),'outcome':'accept' if i<25 else 'reject'} for i in range(50)] for s in ('train','val')}
                def env(self):return {}
                def container(self,name,*args,**kwargs):
                    if coach and name=='coach-resume-2':coach_runs.append(name);return {'exit_code':0}
                    if coach and name=='validate-2':return {'exit_code':0}
                    raise AssertionError('A resumed candidate must not reselect or rerun its coach')
                def reuse_completed_case(self,*args):return None
                def evaluate(self,source,rows,generation,split,tag,previous=None):
                    assert generation==2
                    (out/'evaluations'/tag).mkdir(parents=True,exist_ok=True)
                    if split=='val':rpc.exhausted.set()
                    return ({'n':len(rows),'accuracy':.5,'correct':len(rows)//2,'valid_label_rate':1,
                        'mean_solver_calls_per_task':1,'mean_solver_tokens_per_task':None if unknown and split=='val' else 1,
                        'mean_solver_known_tokens_per_task':1,'unknown_solver_requests':1 if unknown and split=='val' else 0,'solver_calls':len(rows),
                        'solver_tokens':len(rows),'case':'evaluations/'+tag},
                        [{'id':r['question_id'],'prediction':'accept','valid_label':True} for r in rows])
                def grade(self,*args):return {'overall_accuracy':.5,'total_correct':25}
                def publish_history(self,*args):pass
            def commit(source):(source/'.git').mkdir(exist_ok=True)
            gateway=SimpleNamespace(shutdown=lambda:None,wait_idle=lambda n:True,server_close=lambda:None,
                snapshot=lambda:{'blocked_requests':0,'policy_rejections':0})
            watch=SimpleNamespace(start=lambda:None,stop=lambda:{'synthetic':True})
            with (patch.object(driver.os,'chown',return_value=None),patch.object(driver,'start',return_value=gateway),patch.object(driver,'Watch',return_value=watch),
                  patch.object(driver,'patch',return_value='fixture'),patch.object(driver,'git',return_value=SimpleNamespace(returncode=0)),
                  patch.object(sys,'argv',['driver','--root',str(root),'--name','s3']),patch.object(driver,'Runtime',Runtime),
                  patch.object(driver,'RPC',return_value=rpc),patch.object(driver,'commit',side_effect=commit)):
                status=driver.main()
                self.assertEqual(status,0,json.loads((out/'seed_state.json').read_text()).get('error_message'))
            result=json.loads((out/'seed_state.json').read_text())
            self.assertEqual(len(result['admissions']),2)
            if unknown:
                self.assertIsNone(result['admissions'][-1]['mean_solver_tokens_per_task'])
                self.assertEqual(result['admissions'][-1]['mean_solver_known_tokens_per_task'],1)
            self.assertEqual(result['admissions'][-1]['parent_id'],'1')
            if coach:
                self.assertEqual(coach_runs,['coach-resume-2'])
                self.assertEqual((stage/'coach_output/meta.md').read_text(),'original log\n')
                self.assertEqual(result['admissions'][-1]['coach_continuation']['old_tools_reexecuted'],0)
                self.assertFalse(result['admissions'][-1]['coach_continuation']['parent_reselected'])
            else:
                self.assertFalse(result['admissions'][-1]['evaluation_recovery']['coach_reexecuted'])
                self.assertFalse(result['admissions'][-1]['evaluation_recovery']['parent_reselected'])
            self.assertGreaterEqual(result['admissions'][-1]['wall_seconds'],7.5)
            self.assertEqual(json.loads((out/'selector_rng_state.json').read_text()),['original-second-draw'])
            self.assertEqual(hashes(snapshot(stage/'admitted_source')),candidate_hashes)
            self.assertEqual((out/'pre_resume/admission_manifest.jsonl').read_text(),original_manifest)


if __name__=='__main__':unittest.main()
