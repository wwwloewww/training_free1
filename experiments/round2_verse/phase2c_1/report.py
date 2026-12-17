"""Render only independently verified public data after cleanup."""
from datetime import datetime
from zoneinfo import ZoneInfo
from .delivery import *


def render():
    scope()
    def get(name):
        return read(PUBLIC/(name+'.json'))
    verify(get('authorization'))
    d=get('delivery_archive')
    s=get('final_process_shutdown')
    assert get('local_storage_cleanup')['verified_delivery_sha256']==d['sha256']
    assert not any(WORK.iterdir())
    assert all(s[k]==0 for k in ('active_nebula_jobs','remaining_active_instances','remaining_encrypted_objects',
                                  'remaining_work_files','remaining_keychain_items'))
    assert s['authorizations']==CLOSED and all(s[k]==v for k,v in ZERO.items())
    t=get('unit_evidence')
    h=get('host_checks')
    tests='/'.join(str(t[tag]['tests']+extra) for tag,extra in
                   [('offline',h['tests']),('bundled',0),('postrun',h['postrun_tests'])])
    a=get('source32_rock_audit')
    b=get('rock_concurrency_ramp')
    p=get('source32_replacement_proposal')
    l=get('phase2c_1b_launch_readiness')
    assert l==estimate() and not p['applied']
    r=get('historical_integrity')
    j=s['platform']
    old=get('credential_timeout')
    interruption=get('ramp_interruption')['platform']
    cap=b['recommended_rock_capacity']
    passed=sum(x['passed'] for x in a['groups'].values())
    n=len(p['draft'])
    brief=f"源域 {passed}/32 通过，{n} 个替换草案待审。ROCK 目标并发 {cap}，按实际可用数执行。"
    lines=['# Phase 2C-1A 零 Token 预检','',brief+'冻结切分未改，1B 未获授权。','',
            f"离线、打包、归档前复验分别通过 {tests} 项。离线与复验各含 6 项控制端测试。中断前版本另有离线及打包各 18 项通过。模型密钥读取 false，调用 0，Token 0。",
            f"基线 `{BASELINE}`。前后核验 {r['git_files']} 个 Git 文件、{r['oss_objects']} 个历史 OSS 对象清单项、{len(r['deliveries'])} 份封存交付及五个冻结文件。六轮模拟逐轮回读 18 个对象，异目录恢复重算 0 次。",
            '',f"星云 CPU 作业 `{old['task_id']}` FAILED，{old['duration_seconds']} 秒，等待凭据超时，未启动 ROCK。第二次延长交接等待，作业 `{interruption['task_id']}` FAILED，{interruption['duration_seconds']} 秒。128 档检查点全部保存后，回收查询失败。控制端重新核验全部 175 个实验为零残留后，才从 64 档续接。续接作业 `{j['task_id']}` {j['status']}，{j['duration_seconds']} 秒，12 CPU、0 GPU。仅交接 ROCK 凭据。",
            '','## A · 源域镜像','','固定 Digest，6 并发，提交间隔 8 秒。隔离仅覆盖被测进程。','',
            '| 分组 | 数量 | HEAD 一致 | 隔离 | 读写 | 全通过 |','|---|---:|---:|---:|---:|---:|']
    for k,x in a['groups'].items():
        lines.append(f"| {k} | {x['total']} | {x['head_equal']} | {x['isolated']} | {x['rw']} | {x['passed']} |")
    lines+=['',f"proCAT-503 在 final_validation 第 12 位。v6 仅为门控临时替换。此次另有 {len(a['additional_exceptions'])} 个异常。拟从 73 train、37 val 合格池按冻结排序替换，与原池选中题和其他替换项均零重叠。候选须先审阅并实测。",'']
    for v in p['draft']:
        row=next(x for x in a['rows'] if x['case']==v['original'])
        prior='，曾用于微探针，另列未探测备选' if v['prior_micro_validation'] else ''
        group=v['role']+(f" Seed {v['seed']}" if v['seed'] is not None else '')
        lines.append(f"- {group} 第 {v['slot']+1} 位，`{v['original']}`，{v['reason']}，额外提交 {row['upstream_commits'] if row['upstream_commits'] is not None else '未知'}。拟用 `{v['replacement']}`{prior}。")
    lines+=['','## B · 并发实测','','my_project / vpc-sg-a，单实例 2 CPU、4g 内存、20g 磁盘、4200 秒自动回收。每 0.8 秒提交一例，300 秒启动截止。首包和就绪列为中位数 / P95 秒。原压测以同时通过至少 95%、限流占比低于 10%、回收残留 0 判断档位。作业提交后按用户新指示，实验目标固定为 128，能用多少用多少，112 仅为当次观测值。每个实例仍须通过隔离、HEAD 与读写检查，未启动任务保留在队列，不缩减计分分母。','',
            '| 请求 | 提交 | 就绪 | 同时通过 | 超时 | 首包 | 就绪 | 限流/拉取限流 | 错误 | 残留 | 原门槛 |',
            '|---:|---:|---:|---:|---:|---|---|---|---|---:|---|']
    for x in b['waves']:
        def pair(k):
            return str(x[k]['median'])+' / '+str(x[k]['p95'])
        errors=', '.join(f"{k} × {v}" for k,v in x['errors'].items()) or '无'
        lines.append(f"| {x['requested']} | {x['submitted']} | {x['ready']} | {x['verified_live']} | {x['pending_timeout']} ({x['pending_timeout_rate']:.2%}) | {pair('first_reply_seconds')} | {pair('ready_seconds')} | {x['rate_limited']}/{x['pull_rate_limited']} | {errors} | {x['remaining_active_instances']} | {x['passed']} |")
    if cap:
        lines+=['',f"原诊断首个达标档为 {b['original_threshold_capacity'] or '无'}。未测档位为 "+('、'.join(map(str,LEVELS[len(b['waves']):])) or '无')+'。']
    lines+=['','## 1B 条件估算','',
            f"按 5+5、10 次基线、6 轮每轮 18 次执行估算，不含最终验证。按每轮 26 次敏感性估算另留 25%，建议每种子硬上限 {l['proposed_hard_limit_per_seed']:,} Token，三种子合计 {l['proposed_hard_limit_three_seeds']:,}。尚未批准。"]
    if cap:
        lines+=['','按 128 档观测估算。历史单题耗时另加每题两次启动、节流与启动损失。受 5+5 数据规模与轮次依赖限制，三种子同批最多 15 道独立题，不额外复制实验填满 128。下列区间分别采用启动中位数及 P95，不代表训练时长的置信区间。未计入排队、模型限流及异常停顿。','']
        for label,k in [('Seed 42','seed42'),('Seed 42/43/44 合计','three_seeds')]:
            x=l[k]
            lines.append(f"- {label}约 {x['hours']}–{l[k+'_p95_startup_scenario']['hours']} 小时。同时运行 {x['parallel_seeds']} 个种子，每种子同批可用 {x['useful_width_per_seed']} 路，单种子间隔 {x['per_seed_min_start_interval']:.1f} 秒，全局间隔 {x['global_min_start_interval']} 秒。")
    else:
        lines+=['','未找到达标档位，无法给出基于安全并发的墙钟时间。']
    lines+=['','## v14 两题失败复核','',
        '只读核对历史补丁、官方源域测试与判分日志。stellarmesh-51 的补丁增加 SurfaceMesh.from_surfaces，未给 Geometry 构造器增加 surfaces 参数，官方测试两次在构造时触发 TypeError。pymovements-1408 原补丁改了事件筛选与异常文本，未改图例。官方断言要求 saccade，旧图例为 saccades，第 222 行失败。两题都存在具体的补丁兼容性缺口，题面未明确列出这些细节。未发现这两次判分有回传或解析误差。未重跑，未更改历史结论。',
        '','## 交付与停机','',f"独立回读 {s['independent_checkpoints_verified']} 个检查点，复核 {s['rock_experiments']} 个实验，创建 {s['created']} 个实例。关闭异常记录 {s['stop_errors']} 条。活动星云作业、活动 ROCK 实例、加密信封、本轮工作文件、钥匙串新增项均为 0。四项授权均为 false。等待人工审阅。",
        '',f"- `oss://{BUCKET}/{DELIVERY}`",f"- SHA-256 `{d['sha256']}`",
        f"- CLI 全量回读并核验外层 {d['members']} 项，嵌套工作包分别 {d['workers'][0]['members']}、{d['workers'][1]['members']} 和 {d['workers'][2]['members']} 项。"]
    REPORT.write_text('\n'.join(lines)+'\n')
    for path in PUBLIC.iterdir():
        public_check(path)
    log=ROOT/'LOG.md'
    if str(REPORT.relative_to(ROOT)) not in log.read_text():
        with log.open('a') as out:
            date=datetime.now(ZoneInfo('Asia/Shanghai')).date()
            out.write(f"- {date} Phase 2C-1A，{brief}离线、打包、复验 {tests} 项全部通过。模型调用 0，Token 0。首次交接超时，第二次回收查询中断，第三次降档续接成功。五项清零，四项授权关闭。交付 `{d['sha256']}`。见 [预检报告]({REPORT.relative_to(ROOT)})。\n")
    scope()


if __name__=='__main__':
    render()
