"""One trusted official benchmark grader control, exclusively on Nebula.

No optimizer, model, evolution or actor API client is started. Positive controls
are the dataset's original reference solutions; baseline and two reference runs
use fresh containers. Missing artifacts/infra failures never become score zero.
"""
from pathlib import Path
import argparse
import hashlib
import json
import math
import os
import shlex
import sys
import time


def main():
    assert sys.platform=='linux'
    ap=argparse.ArgumentParser();ap.add_argument('--case',type=Path,required=True);a=ap.parse_args();case=json.loads(a.case.read_text())
    root=Path(case['staging']).resolve();root.mkdir(parents=True,exist_ok=True)
    sys.path[:0]=[str(Path(__file__).parent),str(Path(__file__).parent/'patched')]
    if sys.version_info<(3,11):
        import tomli
        sys.modules['tomllib']=tomli
    from benchmark_runtime import runtime_environment,make_tb_session,full_task_manifest
    runtime_environment(root,case['engine_config'],case.get('tb_roots',{}))
    started=time.monotonic();result={'case_id':case['case_id'],'domain':case['domain'],'role':case['role'],'instance_id':case['instance_id'],'image_id':case['image_id'],'model_api_calls':0,'api_tokens':0,'source_sha256':case['source_sha256'],'controls':[],'passed':False}
    def save(name,text):
        (root/name).write_text(text);return hashlib.sha256(text.encode()).hexdigest()
    try:
        if case['domain']=='swe':
            from verse.runtime import swe_judge as judge
            source=json.loads(Path(case['record_file']).read_text());inst=judge._as_instance(source)
            if inst is None:raise ValueError('missing_official_swe_fields')
            inst['docker_image']=case['image_id']
            nodes=list(inst['FAIL_TO_PASS'])+list(inst['PASS_TO_PASS'])
            if not nodes:raise ValueError('missing_official_test_nodes')
            reference=source.get('gold_patch') or source.get('patch')
            if not isinstance(reference,str) or not reference.strip():raise ValueError('missing_official_reference_patch')
            # Exercise the actual pinned interactive SWE environment as well as
            # its separate official judge. No LLM or optimizer episode is started.
            from verse.runtime.swe_env import SWEContainerSession
            actor=SWEContainerSession(case['image_id'])
            try:
                if not actor.start():raise RuntimeError('official_swe_actor_environment_start_failed')
                observation=actor.execute('printf PHASE2A_OFFLINE_ACTOR_READY')
                if 'PHASE2A_OFFLINE_ACTOR_READY' not in observation:raise RuntimeError('official_swe_actor_execute_failed')
                clean_git=actor.execute('test "$(git rev-list --all --count)" = 1 && test -z "$(git remote)" && printf PHASE2A_SCRUB_OK')
                if 'PHASE2A_SCRUB_OK' not in clean_git:raise RuntimeError('swe_actor_git_history_or_remote_not_scrubbed')
                patch=actor.get_patch()
                if patch.strip():raise RuntimeError('swe_blank_actor_patch_not_empty')
                result['native_interactive_environment_probe']={'start':True,'execute':True,'blank_patch_sha256':hashlib.sha256(patch.encode()).hexdigest(),'git_commit_count_one_and_no_remotes':True,'closed_before_official_grader':True,'model_api_calls':0}
            finally:actor.close()
            script=judge._build_eval_script(inst,nodes)
            for label,patch in [('baseline',''),('reference1',reference),('reference2',reference)]:
                log=judge._run_in_docker(case['image_id'],script,patch,inst['test_patch'],timeout=1800)
                if log is None:raise RuntimeError('official_grader_infrastructure_failure')
                digest=save(label+'.log',log)
                if 'T2E_TEST_PATCH_FAILED' in log:raise RuntimeError('official_test_patch_failed')
                statuses=judge._parse_pytest_log(inst,log)
                counts=judge._summary_counts(judge._between_sentinels(log))
                if not statuses and not counts:raise RuntimeError('no_parsed_official_tests_or_required_parser_missing')
                verdict=bool(judge._resolved_from_log(inst,log))
                result['controls'].append({'name':label,'verdict':int(verdict),'parsed_test_status_count':len(statuses),'summary_counts':counts,'log_sha256':digest})
            verdicts=[x['verdict'] for x in result['controls']]
            result['passed']=verdicts==[0,1,1]
            result['determinate_official_grader_observed']=True
            result['original_grader_source_sha256']=hashlib.sha256(Path(judge.__file__).read_bytes()).hexdigest()
        elif case['domain']=='tb':
            task=Path(case['task_directory']);identity=full_task_manifest(task)
            if identity['sha256']!=case['source_sha256']:raise ValueError('task_source_tree_changed')
            runner=next((p for p in [task/'solution.sh',task/'solution/solve.sh'] if p.exists()),None)
            if runner is None:raise RuntimeError('official_reference_driver_not_supported_without_surgery')
            for label,use_reference in [('baseline',False),('reference1',True),('reference2',True)]:
                session=make_tb_session(case['instance_id'],case['source'],case['blueprint'],case['image_id'])
                try:
                    if not session.start():raise RuntimeError('single_container_start_failed')
                    observation=session.execute('printf PHASE2A_OFFLINE_ACTOR_READY')
                    if 'PHASE2A_OFFLINE_ACTOR_READY' not in observation:raise RuntimeError('official_tb_actor_execute_failed')
                    if use_reference:
                        cp=session._run('cp '+shlex.quote(str(runner))+' '+shlex.quote(session.exec_target)+':/tmp/official_reference.sh',timeout=60)
                        if cp.returncode:raise RuntimeError('reference_copy_failed')
                        cp=session._run('exec '+shlex.quote(session.exec_target)+' bash -lc '+shlex.quote('cd '+shlex.quote(session.workdir)+' && bash /tmp/official_reference.sh'),timeout=1800)
                        save(label+'-reference.log',(cp.stdout or '')+'\n'+(cp.stderr or ''))
                        if cp.returncode:raise RuntimeError('official_reference_solution_failed_offline')
                    verdict=session.score();log=session.last_test_output
                    if verdict is None or not log.strip():raise RuntimeError('official_grader_infrastructure_failure')
                    result['controls'].append({'name':label,'verdict':verdict,'log_sha256':save(label+'.log',log),'grader_adapter_evidence':session.phase2a_grade_evidence})
                finally:session.close()
            result['passed']=[x['verdict'] for x in result['controls']]==[0.0,1.0,1.0]
            result['determinate_official_grader_observed']=True
            result['source_tree_unchanged']=full_task_manifest(task)==identity
            assert result['source_tree_unchanged']
        else:raise ValueError('unknown_domain')
        if not result['passed']:result['exclusion_reason']='official_reference_or_baseline_controls_not_discriminative'
    except Exception as error:
        result.update(passed=False,exclusion_reason=str(error)[:200],error_type=type(error).__name__)
    finally:
        result['wall_seconds']=time.monotonic()-started
        (root/'case_result.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({k:result[k] for k in ['case_id','domain','passed','model_api_calls','api_tokens','wall_seconds']}))
    return 0

if __name__=='__main__':raise SystemExit(main())
