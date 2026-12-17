"""Generate the failed-run handoff after verified cleanup."""
from datetime import datetime
from zoneinfo import ZoneInfo
from .delivery import *

def render():
    scope()
    def get(n):return read(PUBLIC/(n+'.json'))
    verify(get('authorization'))
    summary=get('seed42_r1_3_summary')
    shutdown=get('final_process_shutdown')
    receipt=get('delivery_archive')
    gate_doc=get('gate0_shared_val3_audit')
    units=get('unit_evidence')
    manifest=get('resume_manifest')
    baseline=get('baseline_forensics')
    job=summary['job']
    ledger=summary['ledger']
    assert job['status']=='FAILED' and summary['pid_gate_passed'] is False
    assert not manifest['round3_available'] and not summary['stages'] and not manifest['baseline_accepted']
    assert shutdown['authorizations']==FLAGS and shutdown['verified_delivery_sha256']==receipt['sha256']
    assert not list(WORK.iterdir())
    assert all(shutdown[k]==0 for k in ('active_nebula_jobs','remaining_active_instances','remaining_encrypted_objects',
                                        'remaining_work_files','remaining_keychain_items'))
    counts='/'.join(str(units[k]['tests']) for k in ('offline','bundled','postrun'))
    held=baseline['quarantine_archive']
    assert held==receipt['quarantine_archive']
    lines=['# Phase 2C-1B · Seed 42 第 1–3 轮失败交付','',
        '**基线未获准入，等待人工审阅。** 十题官方判分均已核验。基线提交前的进程隔离检查未通过，第 1–3 轮均未启动。按人工裁定停止，未再次提交作业或调用模型。','',
        f"星云作业 `{job['task_id']}` 为 FAILED，平台墙钟 {job['seconds']:,} 秒。nebula_dev，12 CPU、0 GPU。离线、打包、归档前分别通过 {counts} 项，测试阶段模型调用 0。校验历史交付 20 份，冻结五个核心文件未改。",'',
        '## Gate 0 与源域切分','',
        '| 共享验证题 | HEAD 一致 | 隔离 | 读写 | 启动次数 | 回收 |','|---|---|---|---|---:|---|']
    for r in gate_doc['rows']:
        assert all(r[k] for k in ('head_equal','isolated','rw','closed','digest_verified'))
        lines.append(f"| `{r['case']}` | 是 | 通过 | 通过 | {r['attempt_count']} | 已清零 |")
    lines+=['',f"门控调用 0，Token 0。保持原切分 `{SPLIT}`。没有使用替换题。仅对 Seed 42 的 5 道训练题和 5 道共享验证题执行基线。",'',
        '## 实测和止损','',
        '| 阶段 | 训练 | 共享验证 | 准入 | g 改动文件 / 字节 | g 安全审计 | 训练 ID / B 字节占比 | 调用 | Token | 耗时 | 正式检查点 |',
        '|---|---:|---:|---|---|---|---|---:|---:|---|---|',
        f"| S₀ | {baseline['observed_train_passed']}/5 | {baseline['observed_validation_passed']}/5 | 隔离待审 | 0 / 0 | 初始树通过 | 0 / 0% | {ledger['model_api_calls']} | {ledger['api_tokens']:,} | 见下 | 未提交 |"]
    for k in range(1,4):lines.append(f'| R{k} | — | — | 未启动 | — | — | — | 0 | 0 | — | 无 |')
    clash=baseline['collision']
    lines+=['',f"首个至末个执行器宿主记录跨度 {baseline['baseline_started_to_last_actor_seconds']} 秒。该跨度不含全部启动及判分回收时间，故不作为 S₀ 完整墙钟。",'',
        f"失败点位于 evolve.py 的 Run.save 第 118 行。执行器 6 和 9 的宿主记录重叠 {clash['supervisor_overlap_s']} 秒，PID 命名空间编号相同。宿主区间从启动容器之前开始，持续到回收之后。10 个角色均观测到独立于宿主的 PID 1，且仅自身可见。两者请求间隔 {clash['request_gap_s']} 秒，后者首次请求晚于前者结果写入 {clash['result_to_request_gap_s']} 秒。记录与编号复用相符，缺少内核生存期证据，不能据此豁免检查。没有教练或外层角色参与。",'',
        '十题官方补丁与日志逐一匹配并复算。控制端依据原始文件、冻结空目录清单及初始资产结构恢复基线，校验两棵树哈希和 SQLite 快照。隔离包通过异目录恢复验证，零模型重算，未签发正式基线确认。','',
        f"- 隔离包 `oss://{BUCKET}/{PREFIX}{held['object_suffix']}`",f"- SHA-256 `{held['sha256']}`",
        f"- h₀ `{baseline['tree_sha256']['h0']}`",f"- g₀ `{baseline['tree_sha256']['g0']}`",'',
        '## 账本与授权','',
        '| 角色 | 调用 | Token |','|---|---:|---:|']
    for k,v in ledger['roles'].items():lines.append(f"| {k} | {v['calls']} | {v['tokens']:,} |")
    lines+=['',f"确认 {ledger['api_tokens']:,} / {LIMIT:,} Token。预留未释放 {ledger['retained']}，账面余额 {ledger['remaining']:,}。提示缓存命中 {ledger['cached_tokens']:,}/{ledger['prompt_tokens']:,}（{ledger['cache_rate']:.2%}）。未知请求 {ledger['unknown_requests']}，预留越界 {ledger['bound_violations']}，SDK 与自动重试均 0。HTTP 402、429 和模型请求异常均 0。编排断言失败 1 次。",'',
        '第 3 轮未生成，无法提供 round-3 URI、SHA、h₃、g₃ 或后续三轮的实测外推。账面余额不授权续跑。','',
        '本轮仅 phase2c_1_evolution_authorized 为 true，限定 Seed 42 第 1–3 轮。stage1c_authorized、verse_full_evolution_authorized、sealed_test_model_eval_authorized 均为 false。未运行其他种子、最终验证或封存测试。','',
        '## 归档与停机','',
        f"独立复核 {shutdown['experiments']} 个 ROCK 实验。活动星云作业、活动 ROCK 实例、OSS 加密信封、本轮 work 文件、钥匙串新增项均为 0。交付包外层 {receipt['members']} 个成员，嵌套工作包 {receipt['worker_members']} 个成员，隔离包 {held['members']} 个成员，已通过 OSS CLI 全量回读与 SHA-256 校验。",'',
        f"- `oss://{BUCKET}/{KEY}`",f"- SHA-256 `{receipt['sha256']}`"]
    report=PUBLIC/'PHASE2C_1B_SEED42_R1_3_REPORT.md'
    report.write_text('\n'.join(lines)+'\n')
    for f in PUBLIC.iterdir():check_summary(f)
    log=ROOT/'LOG.md'
    if str(report.relative_to(ROOT)) not in log.read_text():
        now=datetime.now(ZoneInfo('Asia/Shanghai')).date()
        with log.open('a') as f:
            f.write(f"- {now} Phase 2C-1B Seed 42 作业 `{job['task_id']}` FAILED。Gate 0 通过 3/3。S₀ 训练 2/5、共享验证 1/5，提交前 PID 命名空间编号冲突，基线隔离待审，未进入 R1–R3。558 次调用、16,168,060 Token。按人工裁定失败交付，不续跑。五项清零。交付 `{receipt['sha256']}`。见 [失败报告]({report.relative_to(ROOT)})。\n")
    scope()

if __name__=='__main__':render()
