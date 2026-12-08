"""Independent extraction must obey the explicit meta-only eligibility rule."""
import unittest
import tempfile
from pathlib import Path
import csv,json
from experiments.round1_hyperagents.stage1b_audit import explicit_meta_attribution,audit_case,audit_coach


class ExtractionTests(unittest.TestCase):
    def test_shared_directory_helper_does_not_qualify_without_meta_side_change(self):
        def code(value):return (value.encode(),0o644)
        base={'task_agent.py':code('x=1\n'),'meta_agent.py':code('import utils.helper\n'),
              'utils/helper.py':code('x=1\n')}
        candidate={**base,'utils/helper.py':code('x=2\n')}
        result=explicit_meta_attribution(base,candidate)
        self.assertEqual(result['groups']['shared_runtime'],['utils/helper.py'])
        self.assertFalse(result['eligible_explicit_meta_change'])
        self.assertTrue(explicit_meta_attribution(base,{**candidate,'meta_agent.py':code('import utils.helper\nx=2\n')})['eligible_explicit_meta_change'])

    def test_coach_continuation_cannot_reset_model_or_tool_caps(self):
        import hashlib
        body={'model':'coach_qwen','messages':[{'role':'user','content':'tools\n\nModify any part of the codebase at `/workspace`.'}]}
        digest=hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            stage=Path(directory);(stage/'coach_output').mkdir();(stage/'input').mkdir()
            def write(path,value):(stage/path).write_text(json.dumps(value))
            write('coach_output/tool_counts.json',{'tool_calls':40,'max_tool_calls':40,'blocked_tool_calls':0})
            write('input/coach_request.json',{'body':body})
            write('coach_output/continuation.json',{'first_body_sha256':digest,'restored_tool_calls':37,
                                                   'old_tools_reexecuted':0,'epoch_runtime':True,'system_prompt_sha256':hashlib.sha256(b'tools\n\n').hexdigest()})
            record={'generation_id':8,'valid_diff':True,'coach_gateway':{'provider_requests':41,'blocked_requests':0,'policy_rejections':0},
                'coach_continuation':{'old_tools_reexecuted':0,'parent_reselected':False,'original_provider_dispatch':False,
                    'prior_model_calls':37,'body_sha256':digest,'failed_original_slot':732,'completed_tools':37}}
            calls=[{'generation_id':8,'role':'coach_meta','state':'settled','rpc_slot':'s1:'+str(i).zfill(5),
                    'request_sha256':digest} for i in range(41)]
            self.assertEqual(audit_coach(stage,record,calls)['provider_calls'],41)
            with self.assertRaises(AssertionError):audit_coach(stage,record,calls+[calls[-1]])
            record.update(valid_diff=False,status='candidate_rejected',container_coach_exit_code=1)
            record['coach_gateway']['blocked_requests']=1
            (stage/'coach_output/continuation.json').unlink()
            self.assertTrue(audit_coach(stage,record,calls)['host_call_cap_correctly_rejected_candidate'])
            record['coach_gateway']['blocked_requests']=0
            with self.assertRaises(AssertionError):audit_coach(stage,record,calls)
            calls[37]['request_sha256']='changed'
            with self.assertRaises(AssertionError):audit_coach(stage,record,calls)

    def test_unknown_gen0_usage_stays_null_and_exact_late_audit_can_resolve_it(self):
        source={ident:{'question_id':ident,'paper_text':'Synthetic only','outcome':label}
                for ident,label in (('q1','accept'),('q2','reject'))}
        predictions=[{'id':ident,'prediction':row['outcome'],'valid_label':True,
            'usage':{'provider_requests':2 if ident=='q1' else 1,'confirmed_tokens':3 if ident=='q1' else 4,
                     'prior_unknown_usage_requests':1 if ident=='q1' else 0}} for ident,row in source.items()]
        records=[{'request_id':'old','question_id':'q1','generation_id':0,'split':'train','state':'pending',
                  'reserved':300000,'used':None,'role':'solver_task'},
                 *[{'request_id':ident,'question_id':ident,'generation_id':0,'split':'train','state':'settled',
                    'reserved':300000,'used':value,'role':'solver_task',
                    'usage':{'prompt_tokens':value-1,'completion_tokens':1,'total_tokens':value}}
                    for ident,value in (('q1',3),('q2',4))]]
        with tempfile.TemporaryDirectory() as directory:
            case=Path(directory);(case/'grading').mkdir()
            def write(name,value):(case/name).write_text(json.dumps(value))
            write('context.json',{'generation_id':0,'split':'train','question_ids':['q1','q2']})
            write('predictions.json',predictions)
            write('summary.json',{'n':2,'correct':2,'accuracy':1.,'valid_label_rate':1.,
                'mean_solver_calls_per_task':1.5,'mean_solver_tokens_per_task':None})
            write('grading/report.json',{'total':2,'total_correct':2,'overall_accuracy':1.})
            with (case/'grading/predictions.csv').open('w',newline='') as file:
                writer=csv.DictWriter(file,fieldnames=['question_id','paper_text','outcome','prediction']);writer.writeheader()
                writer.writerows({**row,'prediction':row['outcome']} for row in source.values())
            result=audit_case(case,source,source,records,{'old'})
            self.assertIsNone(result['mean_solver_tokens_per_task']);self.assertEqual(result['mean_solver_known_tokens_per_task'],3.5)
            self.assertEqual(result['unknown_solver_requests'],1)
            records[0].update(state='settled',used=0,usage={'prompt_tokens':0,'completion_tokens':0,'total_tokens':0},
                              settlement_source='provider_audit_verified')
            resolved=audit_case(case,source,source,records,{'old'})
            self.assertEqual(resolved['mean_solver_tokens_per_task'],3.5);self.assertEqual(resolved['unknown_solver_requests'],0)


if __name__=='__main__':unittest.main()
