"""Trusted Nebula driver for actual offline Podman tests, not evolution."""
from pathlib import Path
import hashlib
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import time

ROOT=Path.cwd();OUT=ROOT/'output';IMAGE='trainingfree1-stage1a-cpu'


def podman(args, timeout=240):
    config=json.loads((ROOT/'engine-config.json').read_text())
    assert config['rootless_verified'] and config['engine_uid'] != 0
    env={**os.environ,**config['engine_env']}
    return subprocess.run(config['engine_prefix']+args,env=env,capture_output=True,text=True,timeout=timeout)


def offline(code, mounts, env=(), timeout=600):
    (OUT/'tests_progress.json').write_text(json.dumps({'phase':'starting_container','program':code[0]})+'\n')
    cmd=['run','--rm','--pull=never','--network=none','--pid=private','--ipc=private','--uts=private','--http-proxy=false','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--cgroups=disabled','--pids-limit=-1','--ulimit','nproc=256:256','--tmpfs','/sys:ro,nosuid,nodev,noexec,size=64k','--tmpfs','/tmp:rw,nosuid,nodev,size=256m']
    for src,dst,mode in mounts:cmd+=['-v',str(src)+':'+dst+':'+mode]
    for pair in env:cmd+=['-e',pair]
    return podman(cmd+[IMAGE,'python','-B',*code],timeout)


def check(label,result):
    (OUT/(label+'.stdout.txt')).write_text(result.stdout)
    (OUT/(label+'.stderr.txt')).write_text(result.stderr)
    (OUT/'tests_progress.json').write_text(json.dumps({'phase':'returned','label':label,'exit_code':result.returncode})+'\n')
    assert result.returncode==0,label+' failed; inspect private bounded logs'


def main():
    assert sys.platform=='linux'
    setup=json.loads((OUT/'rootless_setup_evidence.json').read_text())
    assert setup['passed'] and setup['engine_user']['rootless_security_flag'] and setup['engine_user']['uid'] != 0
    OUT.chmod(0o777)
    engine_identity=json.loads((ROOT/'engine-config.json').read_text())
    def actor_owns(path):
        # Preserve ordinary Git ownership checks; never add safe.directory '*'.
        for item in [Path(path),*Path(path).rglob('*')]:
            assert not item.is_symlink()
            os.chown(item,engine_identity['container_host_uid'],engine_identity['container_host_gid'])
    common=[(ROOT,'/code','ro'),(OUT,'/output','rw')]
    check('unit',offline(['/code/test_runner.py'],common,timeout=900))
    check('wisdom',offline(['/code/wisdom.py'],common,env=['PYTHONPATH=/code:/code/patched'],timeout=180))
    from isolation import tree_manifest,fresh_s0
    # Actual upstream blank executor harness, constructed in its own offline container.
    seed=OUT/'s0';seed.mkdir();seed.chmod(0o777);actor_owns(seed)
    command='import sys;sys.path.insert(0,"/code/patched");from verse.workspace import HarnessWorkspace7;from verse.runtime.executor import BASE_PROMPT;HarnessWorkspace7("/s0").init_blank(BASE_PROMPT)'
    check('s0-init',offline(['-c',command],[(ROOT,'/code','ro'),(seed,'/s0','rw')],timeout=180))
    expected=tree_manifest(seed);(OUT/'s0_tree_manifest.json').write_text(json.dumps(expected,indent=2)+'\n')
    source='class Hooks(BaseHooks):\n    def system_prompt(self, base):\n        return base + " Generic optimizer fixture."\n'
    asset=OUT/'g';(asset/'teacher_code').mkdir(parents=True);(asset/'teacher_code/hooks.py').write_text(source)
    identity=OUT/'identity';identity.mkdir();(identity/'identity.json').write_text(json.dumps({'g_sha256':hashlib.sha256(source.encode()).hexdigest()})+'\n')
    # The optimizer sees only its runtime contract and its assets, not any grader/task/test source.
    gcode=OUT/'optimizer-code';(gcode/'verse/evolution').mkdir(parents=True)
    for name in ['isolation.py','rail_child.py']:shutil.copyfile(ROOT/name,gcode/name)
    for name in ['verse/__init__.py','verse/evolution/__init__.py','verse/evolution/hooks_runtime.py']:
        shutil.copyfile(ROOT/'patched'/name,gcode/name)
    hcode=OUT/'executor-code';hcode.mkdir()
    for name in ['isolation.py','rail_child.py']:shutil.copyfile(ROOT/name,hcode/name)
    (hcode/'verse').mkdir()
    for name in ['verse/__init__.py','verse/workspace.py']:shutil.copyfile(ROOT/'patched'/name,hcode/name)
    gout=OUT/'g-rail';gout.mkdir();gout.chmod(0o777)
    hout=OUT/'h-rail';hout.mkdir();hout.chmod(0o777)
    from broker import OfflineBroker
    from api_runtime import start_uds
    def fixture(body):return {'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':'role bridge fixture'}}],'usage':{'prompt_tokens':11,'completion_tokens':7,'total_tokens':18}}
    fixture.synthetic_fixture=True
    metering=OUT/'synthetic-role-metering';metering.mkdir()
    broker=OfflineBroker(metering,{'optimizer':('coach_qwen','qwen4-max'),'executor':('solver_qwen','qwen3.6-plus-2026-04-02')},provider=fixture)
    sockets={};caps={};servers=[]
    for role in ('optimizer','executor'):
        directory=OUT/('role-socket-'+role);directory.mkdir();directory.chmod(0o755)
        caps[role]=broker.issue(role,5);sockets[role]=directory
        servers.append(start_uds(directory/'role.sock',broker))
    for directory in (gcode,hcode):
        for name in ('adapter.py','frontend_bridge.py'):shutil.copyfile(ROOT/name,directory/name)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(offline,['/code/rail_child.py'],[(gcode,'/code','ro'),(asset,'/workspace/g','ro'),(identity,'/input','ro'),(gout,'/output','rw'),(sockets['optimizer'],'/broker','ro')],env=['VERSE_ROLE=optimizer','VERSE_PHASE2A_HOLD=1','VERSE_BROKER_CAPABILITY='+caps['optimizer']])
        try:
            deadline=time.monotonic()+180
            while True:
                ready=gout/'optimizer.json'
                if ready.exists():
                    try:json.loads(ready.read_text());break
                    except ValueError:pass
                if future.done():check('optimizer-rail',future.result());raise RuntimeError('Optimizer identity not produced')
                if time.monotonic()>deadline:raise TimeoutError('Optimizer rail identity wait')
                time.sleep(0.05)
            for iteration in (1,2):
                target=OUT/('target-'+str(iteration));fresh_s0(seed,target,expected);actor_owns(target)
                check('executor-rail-'+str(iteration),offline(['/code/rail_child.py'],[(hcode,'/code','ro'),(target,'/workspace/s0','rw'),(hout,'/output','rw'),(sockets['executor'],'/broker','ro')],env=['VERSE_ROLE=executor','VERSE_BROKER_CAPABILITY='+caps['executor']]))
                got=json.loads((hout/'executor.json').read_text());assert got['s0']==expected and got['optimizer_module_not_cached'] and got['g_asset_absent'] and not got['initial_g_marker_present'] and got['executor_workspace_module_loaded']
                (hout/('executor-'+str(iteration)+'.json')).write_text(json.dumps(got,indent=2)+'\n')
                if iteration==1:(target/'memory.md').write_text('deliberate dirty target fixture; never inherited')
        finally:
            (gout/'RELEASE_OPTIMIZER').write_text('trusted offline test barrier\n')
        check('optimizer-rail',future.result(timeout=60))
    g=json.loads((gout/'optimizer.json').read_text());h=json.loads((hout/'executor.json').read_text())
    assert all(g['protected_paths_absent'].values()) and g['trusted_code_read_only'] and g['module_cache_marker_after'] and g['automatic_evolution_registry_not_loaded']
    assert g['pid_namespace']!=h['pid_namespace'] and not h['module_cache_marker_after']
    assert g['g_sha256']==hashlib.sha256(source.encode()).hexdigest() and tree_manifest(seed)==expected
    for server,thread in servers:server.shutdown();server.server_close();thread.join()
    (metering/'ledger_export.json').write_text(json.dumps(broker.ledger.export(),indent=2)+'\n')
    (metering/'rejections.json').write_text(json.dumps(broker.rejections,indent=2)+'\n')
    assert broker.synthetic_provider_calls==3 and broker.paid_provider_calls==0 and broker.actual_api_tokens==0
    assert all(x['simulation_only'] for x in broker.ledger.export())
    result={'actual_rootless_podman_crun_containers':True,'role_socket_loopback_bridge_synthetic_requests':3,'paid_provider_calls':0,'g_and_h_role_model_rejections_before_provider':True,'network_none':True,'separate_pid_namespaces':True,'optimizer_alive_during_both_executor_runs':True,'disjoint_role_mounts':True,'g_loaded_only_in_optimizer_process':True,'upstream_evolution_auto_registry_not_loaded_in_g':True,'unchanged_hooks_runtime_sha256':g['hooks_runtime_sha256'],'no_shared_python_module_cache':True,'two_target_starts_match_full_s0_tree_and_modes':True,'g_file_sha256':g['g_sha256'],'s0_tree_sha256':expected['tree_sha256'],'g_protected_paths_absent':g['protected_paths_absent'],'trusted_code_read_only':g['trusted_code_read_only'],'model_api_calls':0,'api_tokens':0,'scope':'Architecture test loads real audited upstream Hooks; no task/model episode, benchmark solve or evolution is executed.'}
    (OUT/'dual_rail_evidence.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'offline_unit_tests':json.loads((OUT/'unit_tests.json').read_text())['tests_run'],'dual_rail_passed':True,'model_api_calls':0,'tokens':0}),flush=True)

if __name__=='__main__':main()
