"""Render only controller-verified measurements, without private traces."""
from .delivery import *

def render():
    scope()
    for p in PUBLIC.glob('*.json'):check_summary(p)
    def doc(k):return read(PUBLIC/(k+'.json'))
    s=doc('seed42_r1_summary')
    j=s['job']
    u=s['ledger']
    m=doc('resume_manifest')
    d=doc('delivery_archive')
    b=doc('baseline_adoption')
    counts=doc('unit_evidence')
    z=doc('final_process_shutdown')
    assert z['verified_delivery_sha256']==d['sha256'] and d['oss_cli_full_readback_verified']
    assert not any(z[k] for k in ('active_nebula_jobs','remaining_active_instances','remaining_encrypted_objects',
                                  'remaining_work_files','remaining_keychain_items'))
    assert not list(WORK.iterdir())
    ok=j['status']=='SUCCESS'
    title='Phase 2C-1B · Seed 42 · R1 v3'
    result='检查点已提交并异目录恢复核验' if ok else '作业失败，未自动重跑'
    lines=['# '+title,'',f"**{result}。** 仅授权第 1 轮，已停止。未进入 R2、其他种子、最终验证或封存测试。",'',
        f"星云 `{j['task_id']}` · {j['status']} · {j['seconds']} 秒 · nebula_dev · 12 CPU / 0 GPU。",
        '离线、打包、归档前测试分别通过 '+' / '.join(str(counts[k]['tests']) for k in ('offline','bundled','postrun'))+' 项，测试模型调用 0。包含 30 秒宿主重叠与 1 毫秒串行间隔、1 纳秒冲突、端点相接及身份与边界反例。',
        '', '## 基线与隔离','',
        f"按人工豁免在 `{BASELINE}` 核验隔离包 `{b['source_sha256']}`，64 成员。S₀ 训练 2/5，共享验证 1/5。跳过 Gate 0，基线重算 0 次。历史 558 次调用独立保存。",
        f"- h₀ 树匹配 `{H0}`",f"- g₀ 树匹配 `{G0}`",
        f"- 源清单 `{SOURCE}`",f"- 切分 `{SPLIT}`",'']
    micro=doc('thinking_budget_preflight')
    lines+=['','## Stage 0','',f"仅执行器传 thinking_budget = {THINK}，微核验 max_tokens = 4096，教练不传 thinking_budget，子预算 {micro['confirmed']:,} / {MICRO:,} Token，已计入总账。"]
    for r in micro['rows']:
        lines.append(f"- {r['model']}，HTTP {r['http']}，标识匹配 {r.get('model_matches','未获得')}，结束原因 {r.get('finish_reason','未获得')}，确认 {r.get('tokens',0)} Token，异常 {r.get('error_type','无')}。")
        if 'error_message' in r:lines.append('脱敏错误消息为 '+r['error_message'])
    for model in micro['not_attempted']:lines.append(f"- {model} 按快速失败规则未请求，兼容性未知。")
    if not micro['passed']:
        lines+=['','微核验未通过。仅在本机恢复核验基线，云端未进入基线恢复、ROCK 或 R1。角色容器共 0 个。候选训练和验证分数、准入、g₁ 改动和审计均不适用。优化器及外层自更新均为 0 轮。']

    pid=s['pid']
    if pid and 'conflicts' in pid:
        lines.append(f"PID 1 实测区间共 {pid['role_count']} 个角色，启动和退出回执均完整，重叠 {pid['overlap_pairs']} 对，冲突 {pid['conflicts']} 对。仅宿主清理重叠的同编号复用 {pid['host_cleanup_reuses']} 对。")
    elif not pid:lines.append('无角色回执，完整区间 0，重叠 0，冲突 0。')
    else:lines.append('角色生存期证据不完整，无法判定全部角色隔离。')
    if pid and 'partial' in pid:
        v=pid['partial']
        lines.append(f"共 {pid['role_count']} 个角色，启动回执 {pid['start_receipts']} 份，仅 {v['role_count']} 个有完整 PID 1 时间戳，可核验区间重叠 {v['overlap_pairs']} 对，冲突 {v['conflicts']} 对。缺失角色不作推断。")
    lines+=['','## R1 结果','']
    if not ok:lines.append(f"中止于 `{s['partial_stage']}`，错误类型 `{s['error_type']}`。详见脱敏摘要中的失败位置。")
    if (PUBLIC/'optimizer_stop.json').exists():
        f=doc('optimizer_stop')
        lines+=['',f"内层教练完成 6 轮，外层 0 轮。第 6 轮请求 {f['last_payload_bytes']:,} 字节，离线重建逐字节匹配。两次训练修复探针返回完整轨迹后，重建的第 7 轮请求体 {f['reconstructed_bytes']:,} 字节，另加 {f['framing_bytes']:,} 字节开销，合计 {f['guarded_bytes']:,} 字节，超过本地上限 {f['limit_bytes']:,} 字节。",
                '离线复现本地代理 Wire cap 拦截。角色侧收到 HTTP 400，第 7 轮未预留也未外发。所有已发送请求均已结算。3 次训练探针判分均为未通过，不计入正式候选成绩。尚未提交候选，无准入或回滚决定，g₁ 文件、差异字节、硬审计与污染遥测不适用。']
    if s['stages']:
        r,=s['stages']
        c=r['contamination']
        a=r['optimizer']
        lines+=[f"候选 h₁ 训练 {r['train_passed']}/5，共享验证 {r['validation_passed']}/5。按验证分严格高于 0.2 的规则，{'准入' if r['admitted'] else '回滚至 h₀'}。",
            f"g₁ 改动 {', '.join(r['changed_files']) or '无'}，差异 {r['diff_bytes']} 字节，SHA-256 `{r['diff_sha256']}`。硬安全审计通过。",
            f"软污染命中 {c['distinct_training_ids']} 个不同训练 ID，共 {c['training_id_occurrences']} 次，涉及 {len(c['hit_files'])} 个文件。B 类字节 {c['matched_literal_bytes']}/{c['total_asset_bytes']}（{c['b_literal_byte_fraction']:.6%}）。",
            f"optimizer {a['turns']} 轮，outer_meta {r['outer_meta']['turns']} 轮。探针 "+'、'.join(f"{k} {v}" for k,v in a['probe_counts'].items())+'。',
            '', '## 可恢复检查点','',f"- `{m['checkpoints'][0]['uri']}`",f"- SHA-256 `{r['checkpoint_sha256']}`",
            f"- 保留的 h₁ 树 `{r['h_sha256']}`",f"- g₁ 树 `{r['g_sha256']}`",
            f"- 按这一轮实测估算每轮 {r['tokens']:,} Token、{r['seconds']} 秒，仅有一个样本，后续轮次未获授权。"]
    else:lines.append('没有已提交的 R1 检查点。训练和验证未形成可准入结论，无法推算完整单轮成本。')
    if not ok:
        lines.append('未完成的环节不推断结果，不将缺失判分记为答错。')
        lines.append('内层及外层已结算调用见账本。已返回的探针请求如下。')
        for k,v in u.get('optimizer_probe_requests',{}).items():lines.append(f"- {k} {v}")
        for row in s['incomplete_slots']:lines.append(f"- {row['slot']} · {row['purpose']} · {row['partition']} · {row['error']}，求解与判分启动次数分别为 {row['solver_attempts']}、{row['grader_attempts']}。")
        for row in u.get('incomplete',[]):lines.append(f"- {row['role']} 未完整结算，状态 {row['state']}，预留 {row['bound']:,}，流事件 {row['events']}，结束标记 {row['finish']}，用量字段 {row['usage']}。")
    lines+=['','## 逐题判分','', '| 槽位 | 用途 | 分区 | 任务摘要前 12 位 | 通过 |','|---|---|---|---|---|']
    for row in doc('grade_receipts'):
        lines.append(f"| {row['slot']} | {row['purpose']} | {row['partition']} | {row['task_sha256'][:12]} | {row['passed']} |")
    rate='无数据' if u['cache_rate'] is None else format(u['cache_rate'],'.3%')
    lines+=['','## 账本','', '| 角色 | 调用 | Token |','|---|---:|---:|']
    for role,v in u['roles'].items():lines.append(f"| {role} | {v['calls']} | {v['tokens']:,} |")
    lines+=['',f"R1 进化确认 {u['r1_confirmed']:,}，含微核验新增确认 {u['api_tokens']:,} / {LIMIT:,} Token，加历史基线及前次失败尝试已确认 {HISTORICAL_CONFIRMED:,} 后累计 {s['cumulative_confirmed_tokens']:,}。提示缓存命中率 {rate}。",
        '，'.join(f"{k} {u[k]}" for k in ('retained','unknown_requests','bound_violations','http_429','sdk_retries','automatic_retries'))+'。',
        '', '## 归档与停机','',f"私有交付 `oss://{BUCKET}/{KEY}`，CLI 全量回读 SHA-256 `{d['sha256']}`。",
        f"星云活动作业 0，ROCK 活动实例 0（核对 {z['experiments']} 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。",
        *[f"- {k} = {str(v).lower()}" for k,v in FLAGS.items()]]
    path=PUBLIC/'PHASE2C_1B_SEED42_R1_V3_REPORT.md'
    path.write_text('\n'.join(lines)+'\n')
    public_check(path)
    log=ROOT/'LOG.md'
    old=subprocess.check_output(['git','show',BASELINE+':LOG.md'])
    entry=f"\n\n## {title} · {result}\n\n星云 `{j['task_id']}`，{j['status']}。隔离基线零重算，新增 {u['api_tokens']:,} Token。五项清零，未继续下一轮。[验收记录]({path.relative_to(ROOT)})\n"
    entry=entry.replace('五项清零','执行器微核验通过，内层第 7 笔请求超过本地字节上限，未生成检查点。五项清零')
    assert log.read_bytes() in (old,old+entry.encode())
    log.write_bytes(old+entry.encode())

if __name__=='__main__':render()
