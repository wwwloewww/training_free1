"""Fail-closed real Podman/crun gate. A failed check never launches formal seeds."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from stage1bv2_rpc import RPC,start
from stage1b_runtime import Runtime


def run(root,config,host):
    assert sys.platform=='linux'
    began=time.monotonic();gate=root/'output/gate';gate.mkdir();record={'passed':False,'checks':{},'stage1c_started':False,'formal_seed_processes_started':0}
    try:
        # Pure local fixtures on Nebula only; never call a provider in these units.
        with (gate/'unit_tests.log').open('w') as f:
            p=subprocess.run([sys.executable,'-m','unittest','experiments.round1_hyperagents.test_step2a',
                'experiments.round1_hyperagents.test_stage1bv2_contract','-v'],cwd=root,stdout=f,stderr=f,timeout=45)
        assert p.returncode==0,'Offline contract unit tests failed'
        record['checks']['offline_contract_tests']=20
        from stage1bv2_profile import install
        install()  # install the exact same profile used by all formal driver processes
        cfg=next(iter(config['seeds'].values()));runtime=Runtime(root,gate,{**cfg,'name':'gate','actor_uid':10004},None)
        (gate/'history').mkdir();(gate/'input').mkdir();(gate/'input/config.json').write_text('{"stage":"1B","iterations_left":15}')
        workspace=gate/'workspace';shutil.copytree(root/'s0',workspace)
        (workspace/'meta_agent.py').write_bytes((root/'official_meta_agent.py').read_bytes())
        for p in [workspace]+list(workspace.rglob('*')):os.chown(p,10004,10004)
        coach=gate/'coach';coach.mkdir();os.chown(coach,10004,10004)
        smoke={'name':'smoke','seed':0,'coordinator_url':host.url,'coordinator_capability':host.capability}
        rpc=RPC(smoke,gate/'smoke_rpc_calls.jsonl');runtime.rpc=rpc
        server=start(rpc,gate/'proxy','coach_meta',config['run_id']+'-smoke-coach',
            {'generation_id':0,'split':'coach','question_id':None},'coach_qwen',85)
        try:
            execution=runtime.container('coach-gate',[(workspace,'/workspace','rw'),(gate/'history','/eval_history','ro'),
                (gate/'input','/input','ro'),(coach,'/output','rw'),(gate/'proxy','/proxy','ro'),(root/'actor_runtime','/runner','ro')],
                ['python','/runner/stage1bv2_gate_actor.py','coach'],timeout=max(1,300-(time.monotonic()-began)),env=runtime.env(),cwd='/workspace')
            record['coach_execution']=execution;assert execution['exit_code']==0 and not execution.get('error'),'Real coach container gate failed'
            stats=server.snapshot();record['gateway']=stats
            assert stats['http_requests']==3 and stats['policy_rejections']==2 and stats['provider_requests']==1 and not stats['unknown_usage_requests']
        finally:server.shutdown();server.wait_idle(4800);server.server_close()
        audit=[json.loads(x) for x in (gate/'policy_rejections.jsonl').read_text().splitlines()]
        assert len(audit)==2 and all(set(x)=={'category','requested_model','request_sha256'} for x in audit)
        assert [r['category'] for r in audit]==['cross_role_alias','existing_legacy_openai_prefix']
        actor=json.loads((coach/'gate-coach.json').read_text())
        assert [r['wire_sha256'] for r in actor['gateway_results'][:2]]==[r['request_sha256'] for r in audit]
        record['checks'].update(coach_default_80=True,self_test_dirs_writable_and_executable=True,
            protected_surfaces_invisible_or_read_only=True,exact_six_project_mounts=True,network_none=True,
            same_role_prefix_success=True,cross_role_and_legacy_prefix_400_and_redacted_audit=True)
        solver=gate/'solver';solver.mkdir();os.chown(solver,10004,10004)
        # Same isolated image and untouched controller; no coach wrapper is installed.
        execution=runtime.container('solver-default',[(workspace,'/initial','ro'),(solver,'/output','rw'),
            (root/'actor_runtime','/runner','ro')],['python','/runner/stage1bv2_gate_actor.py','solver'],
            timeout=max(1,300-(time.monotonic()-began)),env=runtime.env(),cwd='/initial')
        assert execution['exit_code']==0 and not execution.get('error'),'Real solver default gate failed'
        assert json.loads((solver/'gate-solver.json').read_text())['tool_calls']==40
        record['solver_execution']=execution;record['checks']['solver_default_40']=True
        record['elapsed_seconds']=time.monotonic()-began;assert record['elapsed_seconds']<=300
        record['passed']=True
    except Exception as error:
        record.update(error_type=type(error).__name__,error_message=str(error)[:300],elapsed_seconds=time.monotonic()-began)
    finally:
        record['smoke_accounting']=host.summary()['seeds']['smoke']
        (gate/'gate_report.json').write_text(json.dumps(record,indent=2))
    return record
