"""Storage/metadata-only report, independent archive verification and exact cleanup."""
from pathlib import Path
from collections import Counter
import argparse
import ast
import difflib
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import time
from infra.oss import BUCKET,PREFIX,bucket

ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).parent
PUBLIC=ROOT/'results/round2_verse/clone_diagnostic'

def sha(raw):return hashlib.sha256(raw).hexdigest()
def read(path):return json.loads(path.read_text())
def write(path,value):path.write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);a=ap.parse_args();r=a.run_dir;meta=r/'verified_metadata';plan=read(r/'plan.json')
    assert plan['prefix'].startswith(PREFIX+'round2_verse/clone_diagnostic/') and plan['model_calls_authorized'] is False
    state=read(r/'latest-status.json');assert state['terminal'] and state['model_api_calls']==state['api_tokens']==0
    proof=read(r/'cli_verified_receipt.json');assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    result=read(meta/'diagnostic_result.json');assert result['status']=='root_cause_reproduced_and_intervention_verified'
    assert result['counterfactual_512_before_reaping']['returncode']==result['same_256_after_reaping']['returncode']==0
    assert result['counterfactual_512_before_reaping']['identity']['nproc']==[512,512]
    assert result['same_256_after_reaping']['identity']['nproc']==[256,256]
    before=read(meta/'snapshots/baseline-before.json');at=read(meta/'snapshots/original-at-failure.json');after=read(meta/'snapshots/after-live-reaping-enabled.json');final=read(meta/'snapshots/fixed-final.json')
    zombies=[v for v in at['engine_namespace_processes'] if v['uid']==20001 and v['state']=='Z']
    assert len(zombies)==int(at['uid_zombies']['20001']) and all(v['ppid']==at['engine_init_pid'] for v in zombies)
    pairs=[read(f) for f in sorted(meta.glob('*concurrent-pair*.json'))];assert all(v['passed'] for v in pairs)
    assert len(pairs)>=3 and result['fixed_synthetic_exec_commands']>=320
    assert read(r/'platform-check.json')['status'] in ('SUCCESS','FAILED','KILLED','STOPPED','CANCELED','CANCELLED')
    assert not (PUBLIC/'delivery_archive.json').exists();PUBLIC.mkdir(parents=True,exist_ok=True)
    counts=lambda v:{'engine_UID_tasks':int(v['uid_tasks'].get('20001',0)),'engine_UID_zombies':int(v['uid_zombies'].get('20001',0)),'visible_total_threads':v['visible_total_threads'],'cgroup':v['cgroup']}
    summary={'status':'root_cause_reproduced_and_intervention_verified','task_id':read(r/'task.json')['task_id'],
      'baseline_commit':plan['baseline_commit'],'model_calls':0,'api_tokens':0,'model_credentials_read':False,
      'primary_implementation_defect':'Private engine namespace PID1 used signal.pause without waitpid or SIGCHLD reaping; orphan conmon processes accumulated as zombies.',
      'demonstrated_failure_mechanism':'Accumulated engine UID20001 tasks hit the effective process-count boundary during crun clone with original nproc=256; changing only diagnostic nproc to512 succeeds before reaping, and original256 succeeds after reaping in the same namespace.',
      'original_Rev8_forensic_limit':'No fault-instant process/cgroup snapshot was retained by Rev8. This is a same-source/configuration synthetic causal reproduction, not recovered telemetry from the old task.',
      'exact_reproduced_stderr':result['original_failure']['stderr_tail'],'original_probe_returncode':result['original_failure']['returncode'],
      'original_synthetic_exec_commands':result['original_synthetic_exec_commands'],'fixed_synthetic_exec_commands':result['fixed_synthetic_exec_commands'],
      'snapshot_count_interpretation':'Snapshots are taken between probes, including one after the failed probe exits. They exclude transient Podman/crun threads during launch; the snapshot task count is not itself the256 hard boundary. The limit attribution uses the512 counterfactual and same256 recovery.',
      'baseline':counts(before),'at_failure':counts(at),'after_live_reaping':counts(after),'fixed_final':counts(final),
      'at_failure_zombies_by_name':dict(Counter(v['name'] for v in zombies)),'all_engine_zombies_parent_is_namespace_init':True,
      'counterfactual_512_before_reaping':result['counterfactual_512_before_reaping'],'original_256_after_reaping':result['same_256_after_reaping'],
      'same_engine_namespace_without_restart':True,'unchanged_production_256_limit_after_reaping':True,
      'verified_actual_concurrent_role_pairs':len(pairs),'role_PID1_UID10001_disjoint_namespaces_and_overlap_verified':True,
      'reaper_count':result['reaper_count'],'old_scientific_results_or_ledgers_modified':False,'calibration_restarted':False,'Stage3_started':False,
      'worker_archive':proof,'references':{'fork':'https://man7.org/linux/man-pages/man2/fork.2.html','wait':'https://man7.org/linux/man-pages/man2/wait.2.html'}}
    write(PUBLIC/'diagnosis.json',summary);write(PUBLIC/'diagnostic_result.json',result)
    write(PUBLIC/'source_review.json',read(r/'static_scope_review.json'))
    write(PUBLIC/'role_probes.json',read(meta/'role_probes.json'))
    write(PUBLIC/'worker_archive.json',proof);write(PUBLIC/'task_status.json',read(r/'platform-check.json'))
    original=(r/'bundle/engine_ns.original.txt').read_text();controlled=(r/'bundle/engine_ns.py').read_text()
    (PUBLIC/'tested_reaping_intervention.patch').write_text(''.join(difflib.unified_diff(original.splitlines(True),controlled.splitlines(True),fromfile='original/engine_ns.py',tofile='diagnostic/engine_ns.py')))
    old=read(r/'historical_git_sha256.json')
    for name,digest in old.items():assert sha((ROOT/name).read_bytes())==digest,name
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cp=subprocess.run(['/usr/local/bin/ossutil','ls','oss://'+BUCKET+'/'+PREFIX],env=env,capture_output=True,text=True,timeout=180);assert cp.returncode==0
    rows={}
    for line in cp.stdout.splitlines():
        parts=line.split()
        if len(parts)==8 and parts[-1].startswith('oss://'):rows[parts[-1]]=parts[:-1]
    historical=read(r/'historical_oss_metadata_before.json')['rows'];assert all(rows.get(k)==v for k,v in historical.items())
    assert all(k.startswith('oss://'+BUCKET+'/'+PREFIX+'round2_verse/clone_diagnostic/') for k in set(rows)-set(historical))
    integrity={'status':'passed','historical_Git_files_byte_exact':len(old),'root_LOG_unchanged':True,'historical_OSS_metadata_rows_unchanged':len(historical),'new_objects_only_in_diagnostic_prefix':True,'Rev8_and_all_prior_scientific_files_and_ledgers_unchanged':True,'checked_unix':time.time()};write(PUBLIC/'historical_integrity.json',integrity)
    text=f'''# 容器 clone 故障诊断

结论：**已复现并用单变量干预验证**。问题是私有引擎 PID 命名空间的 PID1 不回收退出子进程，导致引擎用户 UID20001 下的僵尸 `conmon` 持续积累；原角色 `nproc=256` 启动边界随后触发 `crun clone` 的 EAGAIN。可并发启动容器，问题出在持续运行时的进程回收。

任务 `{summary['task_id']}` 使用与 Rev8 相同的 CPU12 / 24GiB / GPU0、pytorch260 和 rootless Podman/crun。原 Rev8 RoleRuntime 文件逐字复用；角色入口仅替换为无模型的合成程序，容器仍为 PID1 / UID10001、独立 PID namespace、network=none、pull=never。私有 init 仅加入初始不生效的可信 SIGUSR1 回收开关，基线保持原始 SIGCHLD 行为。

| 对照 | 引擎 UID20001 任务数 | 其中僵尸数 | 原 nproc=256 启动 |
|---|---:|---:|---|
| 初始 | {summary['baseline']['engine_UID_tasks']} | {summary['baseline']['engine_UID_zombies']} | 双角色并发通过 |
| 原实现重复执行后 | {summary['at_failure']['engine_UID_tasks']} | {summary['at_failure']['engine_UID_zombies']} | 失败，退出码 {summary['original_probe_returncode']} |
| 同一运行环境启用回收后 | {summary['after_live_reaping']['engine_UID_tasks']} | {summary['after_live_reaping']['engine_UID_zombies']} | 立即恢复 |
| 继续重复执行后 | {summary['fixed_final']['engine_UID_tasks']} | {summary['fixed_final']['engine_UID_zombies']} | 继续通过 |

原实现执行 {result['original_synthetic_exec_commands']} 次合成任务 exec 后复现原错误。故障时全部 {len(zombies)} 个引擎僵尸的父进程均为私有 namespace init，进程名分布为 `{summary['at_failure_zombies_by_name']}`。同一积累状态下，仅将一次合成探针的 nproc 改为512即可启动；随后保持原256，通过 SIGUSR1 在原 init 内启用 waitpid 回收，不重启任务、不改变 UID/挂载/网络，即恢复启动。回收后又执行 {result['fixed_synthetic_exec_commands']} 次合成 exec，最终引擎僵尸仍为0；共 {len(pairs)} 对真实重叠角色启动通过。表中计数取自探针间隙/失败退出后的快照，不含启动瞬间 Podman/crun 的全部临时线程，因此不能把静态任务数当作硬上限值；限制归因来自512反事实及原256恢复的对照。

修复方向：让可信 namespace PID1 持续回收已退出的孤儿子进程，保留原来的角色隔离和256限制；单纯放大限制只会延后积累问题。同时应在调度器读取 actor_result.json 前记录容器退出码与有界 stderr，避免底层错误被 FileNotFoundError 遮蔽。本轮只在独立诊断中验证回收机制，没有修改或恢复 Rev8 标定。

证据边界：Rev8 没有保留故障瞬间的进程/配额快照，不能事后补出该瞬间的精确计数。本轮提供相同源码和关键配置下的同错误复现、进程父子关系及同一命名空间内的单变量解除故障证据。原 Rev8 的科学结果、未知预留与账本保持原样。

模型调用、模型 Token、模型密钥读取均为0；未读取题目/答案，未恢复标定或启动后续阶段。原始快照和日志保留在 OSS，经 CLI 整包与逐成员 SHA 核验后删除本地中间副本。详见 [机器可读诊断](diagnosis.json)、[历史完整性](historical_integrity.json)、[工作归档](worker_archive.json)、[交付归档](delivery_archive.json)、[清理回执](local_cleanup.json)。

Linux 行为依据：[fork 的 EAGAIN 与 RLIMIT_NPROC](https://man7.org/linux/man-pages/man2/fork.2.html)、[wait 对退出子进程的回收](https://man7.org/linux/man-pages/man2/wait.2.html)。
'''
    (PUBLIC/'REPORT.md').write_text(text)
    entries={}
    for root,prefix in ((HERE,'source'),(PUBLIC,'light_results'),(r/'bundle','executed_source')):
        for f in sorted(root.rglob('*')):
            if not f.is_file() or '__pycache__' in f.parts or f.name.startswith('private-'):continue
            assert not f.is_symlink();raw=f.read_bytes()
            if f.suffix=='.py':ast.parse(raw)
            assert not re.search(rb'(?:OSSAccessKeyId|SecurityToken|Signature)=[A-Za-z0-9%+/]|LTAI[A-Za-z0-9]{16,}|(?<![A-Za-z0-9_])sk-[A-Za-z0-9_-]{16,}',raw)
            entries[prefix+'/'+str(f.relative_to(root))]=raw
    for name in ('plan.json','static_scope_review.json','historical_git_sha256.json','historical_oss_metadata_before.json','verified_members.json','cli_verified_receipt.json','task.json','platform-check.json'):
        entries['metadata/'+name]=(r/name).read_bytes()
    index={name:{'sha256':sha(raw),'bytes':len(raw)} for name,raw in entries.items()}
    buffer=io.BytesIO()
    with tarfile.open(fileobj=buffer,mode='w:gz') as archive:
        for name,raw in sorted(entries.items()):
            info=tarfile.TarInfo(name);info.size=len(raw);archive.addfile(info,io.BytesIO(raw))
        raw=json.dumps(index,sort_keys=True).encode();info=tarfile.TarInfo('MEMBER_SHA256.json');info.size=len(raw);archive.addfile(info,io.BytesIO(raw))
    payload=buffer.getvalue();key=plan['prefix']+'delivery.tar.gz';store=bucket();assert not store.object_exists(key)
    write(r/'delivery-upload-intent.json',{'sha256':sha(payload),'bytes':len(payload),'members':len(index),'object_key':key})
    store.put_object(key,payload)
    cp=subprocess.run(['/usr/local/bin/ossutil','cat','oss://'+BUCKET+'/'+key,'--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=240);assert cp.returncode==0
    footer=cp.stdout[len(payload):]
    assert cp.stdout[:len(payload)]==payload and (not footer or re.fullmatch(rb'\s*[0-9.]+\(s\) elapsed\s*',footer) is not None)
    observed={};declared=None
    with tarfile.open(fileobj=io.BytesIO(cp.stdout[:len(payload)]),mode='r|gz') as archive:
        for m in archive:
            raw=archive.extractfile(m).read()
            if m.name=='MEMBER_SHA256.json':declared=json.loads(raw)
            else:observed[m.name]={'sha256':sha(raw),'bytes':len(raw)}
    assert observed==declared==index
    archive_proof={'object_suffix':key.removeprefix(PREFIX),'sha256':sha(payload),'bytes':len(payload),'members':len(index),'full_OSS_CLI_readback_verified':True,'all_member_SHA_verified':True,'archive_created_and_verified_in_memory':True,'local_archive_bytes_retained':0,'post_archive_receipts_published_separately':True}
    write(PUBLIC/'delivery_archive.json',archive_proof)
    # Every copied raw diagnostic JSON must match the verified worker member.
    worker_index=read(r/'verified_members.json');removed=[]
    for f in sorted(meta.rglob('*')):
        if not f.is_file():continue
        member='output/'+str(f.relative_to(meta));raw=f.read_bytes();assert worker_index[member]=={'sha256':sha(raw),'bytes':len(raw),'type':'file'}
        removed.append({'path':str(f.relative_to(r)),'bytes':len(raw),'sha256':sha(raw),'verified_worker_member':member});f.unlink()
    private_removed=[]
    for f in sorted((r/'bundle').glob('private-*.json')):
        raw=f.read_bytes();private_removed.append({'path':str(f.relative_to(r)),'bytes':len(raw),'sha256':sha(raw)});f.unlink()
    q=r/'resource-queries.private.json'
    if q.exists():private_removed.append({'path':q.name,'kind':'transient live resource query, scientific payload absent'});q.unlink()
    cleanup={'status':'completed','verified_raw_diagnostic_files_removed':len(removed),'verified_raw_bytes_removed':sum(x['bytes'] for x in removed),'files':removed,'expired_capability_files_removed':private_removed,'historical_files_or_objects_deleted':False,'model_weights_downloaded':False,'model_or_benchmark_data_downloaded':False,'new_local_tar_or_raw_diagnostic_copies_remaining':0,'source_and_light_receipts_retained':True,'worker_archive_sha256':proof['sha256'],'delivery_archive_sha256':archive_proof['sha256']}
    write(PUBLIC/'local_cleanup.json',cleanup)
    print(json.dumps({'status':summary['status'],'original_execs':result['original_synthetic_exec_commands'],'fixed_execs':result['fixed_synthetic_exec_commands'],'zombies_at_failure':len(zombies),'delivery':archive_proof,'cleanup_files':len(removed)},ensure_ascii=False))

if __name__=='__main__':main()
