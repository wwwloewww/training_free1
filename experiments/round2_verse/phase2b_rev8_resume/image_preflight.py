"""Linux-only zero-model lifecycle in the exact TwoDomainBackend context."""
from pathlib import Path
import json
import logging
import os
import sys
import time
from .experiment_backend import TwoDomainBackend
from .lifecycle_health import assert_healthy, role_probe


def main():
    assert sys.platform=='linux' and os.geteuid()==0
    root=Path.cwd();out=root/'output';private=json.loads((root/'private-offline.json').read_text())
    assert private['model_calls_allowed'] is False and private['hard_token_budget']==0
    plan=json.loads((root/'swe_source_plan.json').read_text());case=json.loads((root/'swe_slice_plan.json').read_text())['validation10_case_ids'][0]
    assert set(private['image_get'])=={case}
    job=out/'image-preflight-job';job.mkdir();backend=None;session=None;began=time.time();container_commands=[]
    result={'status':'failed','case_id':case,'model_api_calls':0,'api_tokens':0,'model_key_read':False,'public_registry_access':False,
        'context':'TwoDomainBackend + runtime_environment, same as2B2','network_policy':'only exact signed OSS GET; every task container network=none/pull=never'}
    logging.basicConfig(filename=out/'task-image-preflight-container.log',level=logging.INFO)
    class NoModels:
        def export(self):return {'events':[]}
    try:
        backend=TwoDomainBackend(root,job,private,plan,NoModels())
        scratch=backend.swe.taskroot/'tmp';st=scratch.stat()
        assert st.st_uid==st.st_gid==20001 and st.st_mode&0o777==0o700
        assert os.environ['TMPDIR']==str(scratch)
        result['trusted_task_tmp']=backend.image._stat(scratch)
        image=backend.image.load(case)
        from verse.runtime.swe_env import SWEContainerSession
        class RecordedSession(SWEContainerSession):
            last_returncode=None
            def _run(self,args,timeout):
                try:
                    cp=super()._run(args,timeout);self.last_returncode=cp.returncode
                    container_commands.append({'operation':args.split()[0],'returncode':cp.returncode,
                        'network_none_requested':'--network none' in args if args.startswith('run ') else None,
                        'stdout_tail':backend.image._sanitize(cp.stdout),'stderr_tail':backend.image._sanitize(cp.stderr)})
                    return cp
                except BaseException as error:
                    container_commands.append({'operation':args.split()[0],'error_type':type(error).__name__});raise
        session=RecordedSession(image)
        if not session.start():raise RuntimeError('SWEContainerSession.start failed; see bounded offline container log')
        stress=[]
        for number in range(1,257):
            session.last_returncode=None
            answer=session.execute('true')
            if session.last_returncode!=0 or answer.startswith('ERROR:'):raise RuntimeError('Offline true command did not exit0')
            if number%32==0:
                health=assert_healthy(root);stress.append({'completed_execs':number,**health})
                (out/'engine_reaping_stress_progress.json').write_text(json.dumps(stress,indent=2)+'\n')
        post_role=role_probe(root)
        health=assert_healthy(root)
        result['engine_reaping_preflight']={'passed':True,'actual_synthetic_task_exec_commands':256,'zero_zombies_at_every_checkpoint':all(not r['zombies'] for r in stress),'post_stress_original256_role_probe':post_role,'final_health':health,'model_api_calls':0,'api_tokens':0}
        (out/'engine_reaping_preflight.json').write_text(json.dumps(result['engine_reaping_preflight'],indent=2)+'\n')
        session.close()
        if session.last_returncode!=0:raise RuntimeError("Offline task container close failed")
        session=None
        backend.image.release()
        assert backend.image.active is None and not list(backend.image.tar_root.glob('*.tar'))
        operations=[(r['operation'],r['subcommand']) for r in backend.image.command_records]
        assert operations==[('load',None),('image','inspect'),('rmi',None),('image','prune')]
        result.update(status='passed',actual_lifecycle_operations=operations,image_id=image,source_receipt=backend.image.receipts[0],
            session_start_execute_true_close=True,temporary_tar_deleted=True,image_removed_and_pruned=True,
            rootless_verified=backend.image.engine['rootless_verified'],untrusted_role_UID_permissions_and_mounts_unchanged=True)
    except BaseException as error:
        result.update(error_type=type(error).__name__,error_message=str(error)[:300],stop_loss=True,no_automatic_rerun=True)
        raise
    finally:
        try:
            if session is not None:session.close()
            if backend is not None:backend.close()
        finally:
            result['wall_seconds']=time.time()-began
            (out/'task_image_preflight_container_commands.json').write_text(json.dumps(container_commands,indent=2)+'\n')
            (out/'task_image_preflight.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'zero_token_image_preflight':result['status'],'model_calls':0,'temporary_tar_deleted':True}),flush=True)


if __name__=='__main__':main()
