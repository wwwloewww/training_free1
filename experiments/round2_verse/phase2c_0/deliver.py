"""Verify Phase 2C-0 completion, archive evidence, and remove verified local copies."""
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import tarfile

from oss2 import MultipartUploadIterator

from infra.oss import PREFIX
from ..phase2b_rev8_relaunch.control import TERMINAL
from ..phase2b_rev8_relaunch.deliver import CREDENTIAL
from ..phase2b_rev8_resume import history_layered
from .aggregate import aggregate
from .common import BASELINE, G_DIFF_SHA, NAME, PUBLIC, SOURCE, SOURCE_RUN, WORK, ZERO, read, sha, write
from .cutoff import CUTOFF
from .history import verify
from .planning import cross_family, master_budget
from .prefetch import direct_store

SOURCES = ('rev12_g1_forensics.json', 'rev12_g1_clean_swap_check.json', 'swe_id110_compat.json',
           'phase2c_split_proposal.json', 'audit_decoupling_tests.json', 'cross_family_unlock_proposal.json',
           'phase2c_master_budget_plan.json', 'historical_integrity.json', 'rock_feasibility_preflight.json')
METADATA = ('archive_receipts.json', 'historical_git_sha256.json', 'oss_metadata_baseline.json',
            'rev12_micro_member_index.json', 'id110_assignments.private.json', 'id110_compatibility.private.json',
            'split.private.json', CUTOFF.name)
RUN_EVIDENCE = ('plan.json', 'task.json', 'latest-status.json', 'platform-check.json',
                'cli_verified_receipt.json', 'verified_archive_member_sha256.json', 'resource-query.private.json',
                'submit.intent.json', 'submission.log')
SUFFIX = f'round2_verse/{NAME}/delivery/evidence.tar.gz'


def local_image_workers():
    listing = subprocess.run(['ps','-ax','-o','pid=','-o','command='],
                             check=True,capture_output=True,text=True).stdout
    workers = []
    for line in listing.splitlines():
        fields = line.split(maxsplit=2)
        if len(fields) == 3 and re.search(r'(?:^|/)python(?:\d+(?:\.\d+)?)?$', fields[1], re.I):
            if re.search(r'(?:^|\s)-m\s+experiments\.round2_verse\.phase2c_0\.(?:advance|prefetch)(?:\s|$)', fields[2]):
                workers.append(int(fields[0]))
    return workers


def check_runs():
    assignment = read(WORK/'id110_assignments.private.json')
    available = set(read(CUTOFF)['available'])
    assigned = [case for group in assignment.values() for case in group]
    assert len(assigned) == len(available) and set(assigned) == available
    runs = [ZERO, SOURCE_RUN, *(WORK/name for name in assignment)]
    probes = sorted(WORK.glob('verse-phase2c0-oss-cli-probe-v*'))
    runs.extend(run for run in probes if (run/'task.json').is_file())
    assert {path.parent for path in WORK.glob('*/task.json')} == set(runs)
    assert {path.parent for path in WORK.glob('*/submit.intent.json')} == set(runs)
    tasks = []
    for run in runs:
        task, platform, state, receipt = [read(run/name) for name in (
            'task.json','platform-check.json','latest-status.json','cli_verified_receipt.json')]
        assert task['task_id'] == platform['task_id'] and platform['status'] in TERMINAL
        assert state['terminal']
        assert state['model_key_read'] is False and state['model_api_calls'] == state['api_tokens'] == 0
        if run not in probes:
            assert platform['status'] == 'SUCCESS' and state['status'] == 'completed' and state['exit_code'] == 0
        if run != SOURCE_RUN and run not in probes:
            assert state['engine_namespace_stopped']
        assert receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified']
        assert (receipt['sha256'], receipt['bytes'], receipt['members']) == tuple(
            state['artifact'][field] for field in ('sha256','bytes','members'))
        assert receipt['object_key'] == read(run/'plan.json')['results_key']
        tasks.append({'operation':state['operation'],'task_id':task['task_id'],'status':platform['status'],
                      'private_archive_sha256':receipt['sha256']})
    assert len({task['task_id'] for task in tasks}) == len(tasks)
    return runs, tasks


def render_report(compat, split):
    target = split['cell1_target']
    rock = read(PUBLIC/'rock_feasibility_preflight.json')
    objects = {}
    for path in (WORK/'id110-image-receipts').glob('*.json'):
        if '.attempt-' in path.name:
            continue
        receipt = read(path)
        if receipt['status'] in ('uploaded','verified'):
            objects[receipt['object_suffix']] = receipt
    total_bytes = sum(row['bytes'] for row in objects.values())
    reused_bytes = sum(row.get('reused_verified_blob_bytes',0) for row in objects.values())
    local_image_bytes = sum(row['local_image_bytes_saved'] for row in objects.values())
    content = f"""# Phase 2C-0 零 Token 验收

Phase 2B 基线 `{BASELINE}` 通过人工验收并永久只读封存。账本保留 2,512 条确认记录，确认 24,594,297 Token，加永久预留 300,000 Token，合计 24,894,297 / 50,000,000。

- 原始 `g₁` 七个文件命中两个训练任务标识，参考补丁命中为 0。净化移除 118 字节并通过强安全与字面审计。SWE、IMO 双域分别通过真实并发交换，四个角色具备独立 PID1 命名空间。
- SWE ID `test110` 共 110 道。补充裁定生效时到齐的 {compat['covered']} 道完成官方对照，{compat['qualified']} 道通过、{compat['excluded']} 道按对照规则排除。另有 {compat['source_transfer_excluded']} 道按 `source_transfer_excluded` 记账，未执行官方对照。源域训练与验证为 73/37，Cell 1 目标域切分草案为训练 {target['train']}、验证 {target['val']}、隔离评估 {target['eval']}，实例 ID 交集为 0。
- OSS 共保存 {len(objects)} 个完整 OCI 镜像归档（{total_bytes / 2**30:.2f} GiB），其中 {reused_bytes / 2**30:.2f} GiB 复用 Phase 2A 已验 SHA 的镜像层。Mac 流式中转的镜像落盘量为 {local_image_bytes:,} 字节。
- 双层审计通过原有 150 项和新增 12 项测试。硬审计拦截受保护内容，训练标识进入软污染遥测。
- 跨家族候选维持人工审批门控。全矩阵预算表以 Rev12 实测作为估算锚点。
- ROCK 独立预检完成，正式准入状态为 `{rock['admission_status']}`。公网隔离、镜像一致性、配额证据和停机结果见 `rock_feasibility_preflight.json`。
- 33 份历史归档全量 OSS CLI 回读完成，其中 30 份带逐成员校验清单，另 3 份固定样本完成整包 SHA 校验。历史 Git 文件及旧 OSS 元信息通过复核。
- 模型密钥读取、模型调用、计费 Token 均为 0。后续付费实验及教练探针待人工审阅。
"""
    (PUBLIC/'PHASE2C_0_REPORT.md').write_text(content)


def verify_stage_reports():
    archive_index = read(ZERO/'verified_archive_member_sha256.json')
    verified_names = ('rev12_g1_forensics.json','rev12_g1_clean_swap_check.json','audit_decoupling_tests.json')
    for name in verified_names:
        assert sha(PUBLIC/name) == archive_index['output/'+name]['sha256']
    forensic, swap, audit, unlock, budget = [read(PUBLIC/name) for name in (
        *verified_names,'cross_family_unlock_proposal.json','phase2c_master_budget_plan.json')]
    assert all(row['model_api_calls']==row['api_tokens']==0 for row in (forensic,swap,audit,unlock,budget))
    assert forensic['status']=='passed' and forensic['reference_patch_hits']==0
    assert forensic['source_diff_sha256'] == G_DIFF_SHA and len(forensic['asset_files']) == 7
    assert forensic['clean_training_ids'] == 0 and not forensic['clean_hard_audit_categories']
    assert forensic['all_retained_bytes_unchanged']
    assert forensic['clean_tree_sha256'] == swap['g1_clean_tree_sha256']
    assert swap['status']=='passed' and swap['private_pid1_roles']==4
    assert swap['executor_has_no_g_asset_mount']
    assert {row['domain'] for row in swap['swaps']} == {'swe','imo_grading'}
    assert all(row['same_fresh_s0_bytes_and_modes'] and row['both_roles_alive']
               and row['independent_pid_namespaces'] for row in swap['swaps'])
    assert {'output/unit_tests.json','output/unit_tests_2b.new.json'} <= archive_index.keys()
    assert (audit['legacy_tests'], audit['inherited_additional_tests']) == (51, 99)
    assert audit['passed'] and audit['tests_run']==12 and audit['total_tests']==162
    assert unlock['status']==budget['status']=='proposal_only'
    assert unlock['model_key_read'] is budget['model_key_read'] is False
    assert budget['phase2c_paid_execution_authorized'] is False
    assert unlock == cross_family() and budget == master_budget()


def evidence_entries(runs):
    paths = {f'light_results/{name}':PUBLIC/name for name in (
        *SOURCES,'PHASE2C_0_REPORT.md','final_process_shutdown.json')}
    paths.update({f'source/{path.name}':path for path in SOURCE.glob('*.py')})
    paths.update({f'metadata/{name}':WORK/name for name in METADATA})
    utility = WORK/'ossutil_linux_receipt.json'
    if utility.is_file():
        paths['metadata/'+utility.name] = utility
    for path in sorted((WORK/'id110-image-receipts').iterdir()):
        assert path.is_file() and path.suffix in ('.json', '.producer')
        paths[f'images/{path.name}'] = path
    for path in sorted((WORK/'rock_preflight').iterdir()):
        assert path.is_file() and path.suffix in ('.json','.txt','.py')
        paths[f'rock/{path.name}'] = path
    for run in runs:
        paths.update({f'runs/{run.name}/{name}':run/name for name in RUN_EVIDENCE})
        index = read(run/'verified_archive_member_sha256.json')
        for path in (run/'verified_metadata').iterdir():
            assert sha(path) == index['output/'+path.name]['sha256']
            paths[f'runs/{run.name}/verified_metadata/{path.name}'] = path
    return paths


def archive(paths):
    entries = {}
    for name, path in paths.items():
        data = path.read_bytes()
        if CREDENTIAL.search(data.replace(b'Signature=secret', b'[synthetic signature]')):
            raise ValueError(f'Credential pattern in {name}')
        entries[name] = data
    members = {name:{'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
               for name,data in entries.items()}
    entries['MEMBER_SHA256.json'] = json.dumps(members,sort_keys=True).encode()
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer,mode='w:') as tar:
        for name,data in sorted(entries.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info,io.BytesIO(data))
    payload = gzip.compress(buffer.getvalue(),mtime=0)
    row = {'key':PREFIX+SUFFIX,'layout':'delivery','kind':NAME,'sha256':hashlib.sha256(payload).hexdigest(),
           'bytes':len(payload),'members':len(members)}
    store = direct_store()
    if not store.object_exists(row['key']):
        store.put_object(row['key'],payload)
    digest, raw = history_layered.full_read(row,True)
    assert digest == row['sha256'] and raw == payload
    assert history_layered.members(raw,row) == len(members)
    write(PUBLIC/'delivery_archive.json',{
        'object_suffix':SUFFIX,'sha256':digest,'bytes':len(payload),'members':len(members),
        'oss_cli_full_readback_verified':True,'all_member_sha256_verified':True,'archive_bytes_kept_locally':0,
    })
    return members


def clean(paths, members, runs):
    candidates = [(name,path) for name,path in paths.items() if path.is_relative_to(WORK)]
    for name,path in candidates:
        if path.exists():
            assert sha(path) == members[name]['sha256']
    count = 0
    size = 0
    for name,path in candidates:
        if name.endswith(('/plan.json','/task.json','/platform-check.json','/cli_verified_receipt.json')):
            continue
        count += 1
        size += members[name]['bytes']
        path.unlink(missing_ok=True)
    # Staged inputs include short-lived signed capabilities. They already
    # exist in the scoped OSS bundle used by the now-terminal worker.
    for run in runs:
        staged = run/'bundle'
        if staged.exists():
            shutil.rmtree(staged)
    assert not list(WORK.rglob('*.oci.tar')) and not list(WORK.rglob('*.tar.gz'))
    write(PUBLIC/'local_storage_cleanup.json',{
        'status':'completed','verified_metadata_copies_removed':count,'verified_metadata_bytes_removed':size,
        'staged_worker_bundles_removed':len(runs),'local_image_or_archive_copies':0,
    })


def resume_cleanup():
    receipt = read(PUBLIC/'delivery_archive.json')
    assert receipt['object_suffix'] == SUFFIX
    row = {**receipt,'key':PREFIX+SUFFIX,'layout':'delivery','kind':NAME}
    digest,raw = history_layered.full_read(row,True)
    assert digest == receipt['sha256'] and history_layered.members(raw,row) == receipt['members']
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as evidence:
        members = json.load(evidence.extractfile('MEMBER_SHA256.json'))
    paths={}
    runs=set()
    for name in members:
        parts=name.split('/')
        assert all(part and part not in ('.','..') for part in parts)
        if parts[0]=='metadata':
            assert len(parts)==2
            paths[name]=WORK/parts[1]
        elif parts[0]=='images':
            assert len(parts)==2
            paths[name]=WORK/'id110-image-receipts'/parts[1]
        elif parts[0]=='rock':
            assert len(parts)==2
            paths[name]=WORK/'rock_preflight'/parts[1]
        elif parts[0]=='runs':
            assert parts[1].startswith('verse-phase2c0-')
            run=WORK/parts[1]
            runs.add(run)
            paths[name]=run.joinpath(*parts[2:])
    clean(paths,members,runs)


def main():
    workers = local_image_workers()
    if workers:
        raise RuntimeError(f'Phase 2C-0 image workers still running: {workers}')
    if (PUBLIC/'delivery_archive.json').is_file():
        resume_cleanup()
        return
    aggregate()
    compat = read(PUBLIC/'swe_id110_compat.json')
    split = read(PUBLIC/'phase2c_split_proposal.json')
    assert compat['status'] in ('complete','complete_with_transfer_exclusions')
    assert compat['excluded']+compat['qualified'] == compat['covered'] == compat['available_for_official_controls']
    assert compat['covered']+compat['source_transfer_excluded'] == 110
    assert compat['oss_cli_image_readbacks_verified'] == compat['covered']
    assert split['status'] in ('draft_complete','draft_complete_with_transfer_exclusions')
    rock = read(PUBLIC/'rock_feasibility_preflight.json')
    assert rock['model_api_calls'] == rock['api_tokens'] == rock['remaining_active_instances'] == 0
    verify_stage_reports()
    runs, tasks = check_runs()
    open_uploads = sum(1 for _ in MultipartUploadIterator(
        direct_store(),prefix=PREFIX+f'round2_verse/{NAME}/id110-images/'))
    verify(metadata_only=True)
    write(PUBLIC/'final_process_shutdown.json',{
        'status':'verified_terminal','nebula_tasks':tasks,'model_calls':0,'new_tokens':0,'model_key_read':False,
        'local_image_workers_running':len(workers), 'incomplete_oss_image_uploads':open_uploads,
    })
    render_report(compat,split)
    cases = read(SOURCE_RUN/'verified_metadata/id110_plan.private.json')
    for path in PUBLIC.iterdir():
        text = path.read_text()
        assert not CREDENTIAL.search(text.encode())
        assert not re.search(r'https?://|docker\.io/swerebench/',text)
        assert not any(row['instance_id'] in text or row['case_id'] in text for row in cases)
    paths = evidence_entries(runs)
    clean(paths,archive(paths),runs)


if __name__ == '__main__':
    main()
