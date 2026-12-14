"""Verified repair evidence and exact local cleanup; no experiment execution."""
from pathlib import Path
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import time
from infra.oss import BUCKET,PREFIX,bucket

ROOT=Path(__file__).resolve().parents[3];PUBLIC=ROOT/'results/round2_verse/socket_fix_validation'
def read(p):return json.loads(p.read_text())
def sha(raw):return hashlib.sha256(raw).hexdigest()
def write(p,v):p.write_text(json.dumps(v,indent=2)+'\n')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);a=ap.parse_args();run=a.run_dir;plan=read(run/'plan.json');state=read(run/'latest-status.json');proof=read(run/'cli_verified_receipt.json');idx=read(run/'verified_archive_member_sha256.json')
    assert state['terminal'] and state['exit_code']==0 and state['model_api_calls']==state['api_tokens']==0
    assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    assert plan['prefix'].startswith(PREFIX+'round2_verse/socket_fix_validation/')
    def verified(name):
        raw=(run/'verified_metadata'/name).read_bytes();assert idx['output/'+name]=={'sha256':sha(raw),'bytes':len(raw),'type':'file'}
        return json.loads(raw)
    old=verified('unit_tests.json');new=verified('unit_tests_2b.new.json');fixture=verified('phase2b_rev8_resume_dual_rail_fixture.json');pid=verified('PID_isolation.json');uid=verified('UID_negative_isolation.json');image=verified('task_image_preflight.json');reaping=verified('engine_reaping_preflight.json')
    assert old['passed'] and old['tests_run']==51 and new['passed'] and new['tests_run']==99 and not new['failures'] and not new['errors']
    assert fixture['passed'] and fixture['fixture_provider_calls']==17 and fixture['model_api_calls']==fixture['api_tokens']==0
    assert len(fixture['dry_swaps'])==2 and all(v['concurrent_alive_proof']['both_roles_alive'] and v['concurrent_alive_proof']['different_namespaces'] and v['additional_model_calls']==0 and v['same_fresh_s0_bytes_and_modes'] for v in fixture['dry_swaps'])
    assert pid['passed'] and len(pid['roles'])==17 and len(pid['overlapping_g_h_pairs'])>=7
    assert uid['passed'] and uid['real_role_containers_checked']==17
    assert image['status']=='passed' and image['temporary_tar_deleted'] and image['image_removed_and_pruned']
    assert reaping['passed'] and reaping['actual_synthetic_task_exec_commands']==256 and reaping['zero_zombies_at_every_checkpoint']
    assert reaping['post_stress_original256_role_probe']['passed'] and reaping['post_stress_original256_role_probe']['identity']['nproc']==[256,256]
    assert reaping['final_health']['zombies']==[]
    platform=read(run/'platform-check.json');assert platform.get('platform_status',platform.get('status'))=='SUCCESS'
    manifest=plan['source_manifest']['files']
    for name,digest in manifest.items():
        raw=(run/'bundle'/name).read_bytes();assert sha(raw)==digest
        assert idx['output/reviewed-source-snapshot/'+name]=={'type':'file','sha256':digest,'bytes':len(raw)}
    historical=read(run/'historical_files_before.json')
    assert all(sha((ROOT/name).read_bytes())==digest for name,digest in historical.items())
    PUBLIC.mkdir(parents=True,exist_ok=True);assert not (PUBLIC/'delivery_archive.json').exists()
    summary={'status':'repair_verified_passed','task_id':read(run/'task.json')['task_id'],'code_baseline_commit':plan['source_manifest']['baseline_commit'],
       'socket_directory':'output/g0','static_max_socket_path_bytes':read(run/'static-preflight.json')['AF_UNIX_max_checked_path_bytes'],
       'legacy_tests_passed':51,'additional_tests_passed':99,'total_unit_tests_passed':150,
       'full_synthetic_inner_outer_fixture_passed':True,'fixture_provider_calls':17,'model_api_calls':0,'api_tokens':0,
       'real_isolated_role_containers_checked':17,'actual_overlapping_role_pairs':len(pid['overlapping_g_h_pairs']),
       'dual_domain_concurrent_initialization_swaps':len(fixture['dry_swaps']),
       'real_cached_SWE_image_lifecycle_passed':True,'actual_true_exec_commands':256,'zero_engine_zombies_at_all_checkpoints':True,
       'post_stress_PID1_UID10001_nproc256_role_start_passed':True,'reaper_final_health':reaping['final_health'],
       'temporary_image_tar_removed':True,'image_removed_and_pruned':True,
       'historical_failed_gate_and_reports_not_rewritten':True,'Phase2B_model_execution_resumed':False,'Stage2_or_Stage3_started':False,
       'historical_tracked_files_byte_exact':len(historical),
       'worker_archive':proof,'checked_unix':time.time()}
    write(PUBLIC/'repair_verification.json',summary);write(PUBLIC/'worker_archive.json',proof)
    text=f'''# Socket 短路径与子进程回收修复验证

结果：**实际验证通过**。任务 `{summary['task_id']}` 已 SUCCESS，实验模型调用和Token均为0。

此前失败的合成工作目录已缩短为 `output/g0`，增加提交前Unix socket字节长度检查，最长受检路径为 **{summary['static_max_socket_path_bytes']}字节**。本次使用修正后的同一份运行时源码，完成原先被路径错误阻断的完整集成流程。

| 验证 | 实测结果 |
|---|---|
| 原51项 + 新99项单测 | 150/150通过 |
| 合成内外层完整循环 | 通过；17次合成provider调用，真实模型0 |
| 真实角色容器隔离 | 17个；{summary['actual_overlapping_role_pairs']}对实际重叠启动通过 |
| 双域并发初始化 | {summary['dual_domain_concurrent_initialization_swaps']}次通过 |
| 真实SWE缓存镜像生命周期 | 下载/SHA/load/inspect/start/exec/close/rmi/prune通过 |
| 连续执行与PID1回收 | 256次true执行，每个检查点僵尸进程为0 |
| 连续执行后的原256限制角色启动 | PID1、UID10001、nproc256通过 |

可信私有namespace PID1的持续子进程回收和短路径修正在本次完整检查中共同通过；没有增加角色进程限制，也没有放宽隔离、挂载或网络配置。

本次是用户要求修复后的独立零Token工程验证。此前失败任务、失败验收和撤回记录原样保留；没有重写为通过，没有启动2B-2/2B-3，也没有新增付费模型请求。此前13M子预算批准保持原记录，本次不激活模型预算。

原始日志、源码快照、原始输入只留项目私有OSS；工作归档已全量OSS CLI读回并逐成员SHA核验，本地提取的中间副本在完成交付归档核验后清理。见 [验证明细](repair_verification.json)、[工作归档](worker_archive.json)、[交付归档](delivery_archive.json)、[清理](local_cleanup.json)。
'''
    (PUBLIC/'REPORT.md').write_text(text)
    entries={}
    for f in PUBLIC.iterdir():
        if f.is_file():entries['light_results/'+f.name]=f.read_bytes()
    for name in ('plan.json','scope.json','static-preflight.json','platform-check.json','verified_archive_member_sha256.json','cli_verified_receipt.json','historical_files_before.json'):
        entries['metadata/'+name]=(run/name).read_bytes()
    entries['source/finalize.py']=Path(__file__).read_bytes()
    members={k:{'sha256':sha(v),'bytes':len(v)} for k,v in entries.items()};buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w:gz') as archive:
        for name,data in entries.items():
            info=tarfile.TarInfo(name);info.size=len(data);archive.addfile(info,io.BytesIO(data))
        data=json.dumps(members,sort_keys=True).encode();info=tarfile.TarInfo('MEMBER_SHA256.json');info.size=len(data);archive.addfile(info,io.BytesIO(data))
    raw=buf.getvalue();key=plan['prefix']+'delivery.tar.gz';store=bucket();assert not store.object_exists(key);store.put_object(key,raw)
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cp=subprocess.run(['/usr/local/bin/ossutil','cat','oss://'+BUCKET+'/'+key,'--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=180);assert cp.returncode==0 and cp.stdout[:len(raw)]==raw
    footer=cp.stdout[len(raw):];assert not footer or re.fullmatch(rb'\s*[0-9.]+\(s\) elapsed\s*',footer)
    actual={};declared=None
    with tarfile.open(fileobj=io.BytesIO(cp.stdout[:len(raw)]),mode='r|gz') as archive:
        for m in archive:
            data=archive.extractfile(m).read()
            if m.name=='MEMBER_SHA256.json':declared=json.loads(data)
            else:actual[m.name]={'sha256':sha(data),'bytes':len(data)}
    assert actual==declared==members
    delivery={'object_suffix':key.removeprefix(PREFIX),'sha256':sha(raw),'bytes':len(raw),'members':len(members),'full_OSS_CLI_readback_verified':True,'all_member_SHA_verified':True,'local_archive_bytes_retained':0};write(PUBLIC/'delivery_archive.json',delivery)
    removed=[]
    for f in sorted((run/'verified_metadata').rglob('*')):
        if not f.is_file():continue
        data=f.read_bytes();member='output/'+str(f.relative_to(run/'verified_metadata'));assert idx[member]=={'sha256':sha(data),'bytes':len(data),'type':'file'}
        removed.append({'path':str(f.relative_to(run)),'sha256':sha(data),'bytes':len(data)});f.unlink()
    private=[]
    for f in (run/'bundle').glob('private-*.json'):private.append(f.name);f.unlink()
    q=run/'resource-queries.private.json'
    if q.exists():q.unlink()
    write(PUBLIC/'local_cleanup.json',{'status':'completed','verified_raw_files_removed':len(removed),'verified_raw_bytes_removed':sum(x['bytes'] for x in removed),'files':removed,'temporary_capability_files_removed':private,'historical_files_deleted':False,'model_weights_downloaded':False,'raw_archive_copies_remaining':0})
    print(json.dumps({'repair_verification':'passed','unit_tests':150,'real_execs':256,'model_calls':0,'delivery_sha256':delivery['sha256'],'local_raw_files_removed':len(removed)}))

if __name__=='__main__':main()
