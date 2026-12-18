"""Public measurements only. All nested archives have already been verified."""
from .delivery import *


def render():
    scope()
    for p in PUBLIC.glob('*.json'):
        check_summary(p)
    def doc(k):return read(PUBLIC/(k+'.json'))
    s=doc('seed42_r2_3_summary')
    m=doc('resume_manifest')
    j,u=s['job'],s['ledger']
    r1=read(PUBLIC.parent/V5/'seed42_r1_summary.json')
    first=dict(r1['stages'][0],local_loop_cap_slots=r1['local_loop_cap_slots'])
    rows=[first,*s['stages']]
    unit=doc('unit_evidence')
    d,z=doc('delivery_archive'),doc('final_process_shutdown')
    assert z['verified_delivery_sha256']==d['sha256'] and d['oss_cli_full_readback_verified']
    assert not any(z[k] for k in ('active_nebula_jobs','remaining_active_instances','remaining_encrypted_objects',
                                  'remaining_work_files','remaining_keychain_items'))
    assert not list(WORK.iterdir())
    title='Phase 2C-1B · Seed 42 · R2–R3 v2'
    result='R3 检查点已提交并验证恢复' if m['round3_available'] else '提前停止，未自动重跑'
    lines=['# '+title,'',f"**{result}。** 本次仅授权 R2、R3，未进入 R4、其他种子、最终验证或封存测试。",'',
        f"星云 `{j['task_id']}` · {j['status']} · {j['seconds']:,} 秒 · nebula_dev · 12 CPU / 0 GPU。",
        '离线、打包、归档前测试分别通过 '+' / '.join(str(unit[k]['tests']) for k in ('offline','bundled','postrun'))+' 项，测试模型调用 0。',
        f"基线提交 `{BASELINE}`，源清单 `{SOURCE}`，切分 `{SPLIT}`。五个冻结文件与历史封存链均已复核。"]
    micro=doc('thinking_budget_preflight')
    for r in micro['rows']:
        lines.append(f"Stage 0 · {r['model']} · HTTP {r.get('http')} · max_tokens 4096 · thinking_budget {THINK} · {micro['confirmed']:,} / {MICRO:,} Token，已计入新增用量。")
    if s['round1_restore']:
        lines+=['',f"从已核验的隔离基线和 R1 恢复两代历史及 3 份失败训练轨迹。S₀ 与 R1 重算调用均为 0，未重新上传 R1。保留验证分 0.2。",
                f"- h₁ = h₀ `{H0}`",f"- g₀ `{G0}`",f"- g₁ `{G1}`"]
    if j['status']!='SUCCESS':
        lines+=['',f"中止于 {s['partial_stage']}，错误类型 {s['error_type']}。下表中 R2 共享验证采用离线复核结果，未提交为轮次成绩。"]
    lines+=['','## 四阶段对照','',
        '| 阶段 | 训练 | 共享验证 | 保留验证分 | 准入 | 循环截停次数与槽位 | 调用 | Token | 秒 |',
        '|---|---:|---:|---:|---|---|---:|---:|---:|',
        f'| S₀ | 2/5 | 1/5 | 0.2 | 人工采纳 | 未启用 | 558 | {HISTORY_TOKENS:,} | 未独立计时 |']
    for r in rows:
        slots=r['local_loop_cap_slots']
        lines.append(f"| R{r['round']} | {r['train_passed']}/5 | {r['validation_passed']}/5 | {r['retained_validation_score']} | {'准入' if r['admitted'] else '回滚'} | {len(slots)} {' '.join(slots)} | {r['calls']} | {r['tokens']:,} | {r['seconds']} |")
    for i in range(len(rows)+1,4):
        label=f'round-{i}'
        graded=[q for q in doc('grade_receipts') if q['stage']==label]
        def score(purpose):
            items=[q for q in graded if q['purpose']==purpose and type(q['passed']) is bool]
            return f"{sum(q['passed'] for q in items)}/5" if len(items)==5 else f'已判 {len(items)}/5'
        cost=s['ledger_by_round'][i-2]
        slots=[q['slot'] for q in graded if q['loop_cap']]
        lines.append(f"| R{i} | {score('candidate_train')} | {score('candidate_validation')} | 沿用前轮 | 未提交 | {len(slots)} {' '.join(slots)} | {cost['calls']} | {cost['tokens']:,} | — |")
    if s.get('partial_round2'):
        times=s['partial_round2']['ack_delay_seconds']
        lines+=['','## R2 确认超时与离线复核','',
            'R2 训练 1/5，验证 1/5 为事后离线复核值，不能作为已完成的轮次。5 份验证中仅 s023 的回执在 worker 等待期间到达。原始判分日志已全部核验，无模型重算或 pytest 重跑。未作准入决策，仍保留 R1 验证分 0.2。R3 未启动。',
            '确认延迟为 '+ '、'.join(f'{k} {v} 秒' for k,v in times.items())+'，均超过 900 秒。四份新诊断的 complete 表示 ROCK 输出回读已完成。worker 最终栈停在 grade_ack。',
            '北京时间 18:22:36 至 19:19:36，Mac 电源记录显示进入睡眠后未正常唤醒。更早也多次短暂唤醒后进入睡眠。本机确认进程无法持续在线，19:19:55 至 19:19:57 的回执晚于 worker 结束时间 18:41:06。备用轮询也运行在同一台 Mac 上。后续应使用独立常在线的可信确认端，先做本机断开演练。',
            '未生成 g₂ 或 g₃，逐轮及累计差异、外层硬审计和软污染遥测均不适用。唯一可恢复检查点仍是 R1。']
    lines+=['','## 前序取证与本次工程修复','',
        '前序 s015 完成 6 次模型调用。前五轮 25 个操作均与沙箱匹配。第六轮 stdout 共 2,463 字节，SHA-256 相符。stderr 哈希请求在 ROCK 平台为 HTTP 200，在沙箱访问与命令记录中均未找到，未继续读取 stderr。将故障定位至该只读请求链路，平台内部错误码仍未知。取证及用户授权见 r2_s015_forensics.json 与 s015_rock_crosscheck.json。',
        'v2 只对幂等读取做至多三次短退避重试，拒绝重放模型或写操作。以 32 KiB 块回读 Base64，核验两路原始长度及 SHA-256，在解析前保存完整判分字节。宿主工具异常原子留证。',
        f"本轮 ROCK 日志读取重试 {sum(s['rock_read_retries'].values())} 次，工具异常记录 {len(s['tool_failures'])} 份。"]
    for item in s['tool_failures']:
        lines.append(f"- {item['slot']} · {item['tool_name']} · {item['step']} · {item['reason']}")
    for label,info in s['pid'].items():
        if info and 'conflicts' in info and label not in m['verified_labels']:
            lines.append(f"- {label} 未提交，实测角色 {info['role_count']}，重叠 {info['overlap_pairs']} 对，冲突 {info['conflicts']} 对。")
    if not m['round3_available']:
        lines.append('R3 未形成可恢复检查点，缺少外推后三轮成本所需的完整实测数据。')
    lines+=['','S₀ 原作业共 6,426 秒，执行器宿主记录跨度 5,032.573 秒。完整基线未单独计时。R1–R3 采用每轮独立计量，排除微核验和检查点传输。严格高于上一保留验证分才准入。','',
        '## 元教练变更、审计与恢复','',
        f"S₀ 初始树硬审计通过，改动 0 文件、0 字节，训练 ID 与命中文件均为 0，B 类占比 0%。隔离包 SHA-256 `{QUARANTINED_BASELINE_SHA256}`。"]
    for r in rows:
        c,p=r['contamination'],r['pid']
        lines+=['',f"### R{r['round']}",'',
            f"- 增量改动 {', '.join(r['changed_files']) or '无'}，{r['diff_bytes']:,} 字节，SHA-256 `{r['diff_sha256']}`。",
            f"- 硬安全审计通过。训练 ID {c['distinct_training_ids']} 个，共 {c['training_id_occurrences']} 次，涉及 {len(c['hit_files'])} 个文件。B 类字节 {c['matched_literal_bytes']}/{c['total_asset_bytes']}（{c['b_literal_byte_fraction']:.6%}）。",
            f"- PID 实测 {p['role_count']} 个角色，生存期回执完整，重叠 {p['overlap_pairs']} 对，冲突 {p['conflicts']} 对。",
            f"- optimizer {r['optimizer']['turns']} 轮，outer_meta {r['outer_meta']['turns']} 轮。探针 "+'、'.join(f"{k} {v}" for k,v in r['optimizer']['probe_counts'].items())+'。',
            f"- 保留 h `{r['h_sha256']}`，g `{r['g_sha256']}`。",
            f"- 检查点 SHA-256 `{r['checkpoint_sha256']}`。"]
    diff=s['cumulative_diff']
    if diff:
        lines+=['',f"g₀ → g₃ 净变更 {', '.join(diff['changed_files']) or '无'}，{diff['diff_bytes']:,} 字节，SHA-256 `{diff['diff_sha256']}`。原始差异仅保存在私有交付包中。"]
    if m['checkpoints']:
        lines+=['','## 异目录恢复验证','']
        for cp in m['checkpoints']:lines.append(f"- `{cp['uri']}` · `{cp['sha256']}`")
        lines.append(f"已恢复 {', '.join(m['verified_labels'])}，重算调用 {m['recomputed_calls']}。")
    if m['round3_available']:
        lines.append(f"按 R1–R3 实测均值乘 3，R4–R6 预计 {m['estimated_r4_r6_tokens']:,} Token、{m['estimated_r4_r6_seconds']:,} 秒。未包含排队、微核验及传输成本，未获续跑授权。")
    v=s['compression']
    lines+=['','## 训练轨迹与判分','',
        f"教练最大请求 {u['coach_max_bytes']:,} 字节，输入欠估 {u['input_under_estimates']} 笔。按展示次数统计，{v['views']} 份轨迹中压缩 {v['compacted']} 份，原始哈希匹配 {v['raw_hash_matches']} 份。",
        f"原始 {v['original_bytes']:,} 字节，展示 {v['view_bytes']:,} 字节，节省 {v['saved_bytes']:,} 字节，最大单份 {v['largest_view']:,} 字节。上限 48 KiB，原始轨迹仅存私有 OSS。",
        f"本轮本地断路器命中 {s['local_loop_cap_episodes']} 次。命中题的原补丁、独立 pytest 判分及 normal_completion=False 联合核验结果为 {s['local_loop_cap_grading_verified']}。",
        '', '| 轮次 | 槽位 | 用途 | 分区 | 任务摘要前 12 位 | 正常结束 | 循环截停 | 通过 | 确认方式 |','|---|---|---|---|---|---|---|---|---|']
    for row in doc('grade_receipts'):
        lines.append(f"| {row['stage']} | {row['slot']} | {row['purpose']} | {row['partition']} | {row['task_sha256'][:12]} | {row['normal_completion']} | {bool(row['loop_cap'])} | {row['passed']} | {'迟到，离线复核' if row['offline_recovered'] else '在线'} |")
    rate='无数据' if u['cache_rate'] is None else format(u['cache_rate'],'.3%')
    lines+=['','## 账本','', '| 角色 | 调用 | Token |','|---|---:|---:|']
    for role,v in u['roles'].items():lines.append(f"| {role} | {v['calls']} | {v['tokens']:,} |")
    lines+=['',f"R2–R3 进化确认 {u['evolution_confirmed']:,}，含微核验新增确认 {u['api_tokens']:,} / {LIMIT:,} Token，历史 {HISTORICAL_CONFIRMED:,}，累计 {s['cumulative_confirmed_tokens']:,}。提示缓存命中率 {rate}。",
        f"R3 启动安全预留为一个教练与五个执行器各一次最大请求上界，共 {R3_RESERVE:,} Token。实际支出按账本结算。",
        '，'.join(f"{k} {u[k]}" for k in ('retained','unknown_requests','bound_violations','http_429','http_402','sdk_retries','automatic_retries'))+'。',
        '', '## 归档与停机','',f"私有交付 `oss://{BUCKET}/{KEY}`，CLI 全量回读 SHA-256 `{d['sha256']}`。",
        f"星云活动作业 0，ROCK 活动实例 0（核对 {z['experiments']} 个实验），加密信封 0，本轮工作文件 0，新增钥匙串项 0。",
        *[f"- {k} = {str(v).lower()}" for k,v in FLAGS.items()]]
    path=PUBLIC/'PHASE2C_1B_SEED42_R2_3_V2_REPORT.md'
    path.write_text('\n'.join(lines)+'\n')
    public_check(path)
    log=ROOT/'LOG.md'
    old=subprocess.check_output(['git','show',BASELINE+':LOG.md'])
    entry=f"\n\n## {title} · {result}\n\n星云 `{j['task_id']}`，{j['status']}。新增 {u['api_tokens']:,} Token，本地循环截停 {s['local_loop_cap_episodes']} 题。五项清零，未进入 R4。[验收记录]({path.relative_to(ROOT)})\n"
    assert log.read_bytes() in (old,old+entry.encode())
    log.write_bytes(old+entry.encode())


if __name__=='__main__':render()
