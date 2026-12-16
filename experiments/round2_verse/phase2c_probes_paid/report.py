"""Generate only aggregate metrics, admission advice and a receipt-linked log entry."""
from datetime import datetime
from zoneinfo import ZoneInfo
from .collect import REPORTS
from .deliver import public_check, REPORT
from .history import PUBLIC, ROOT, read


def fmt(value):
    return '未取得' if value is None else f'{value:.3f}'.rstrip('0').rstrip('.')


def main():
    coaches, imo, swe = [read(PUBLIC/n) for n in REPORTS]
    tokens, review, shutdown, receipt, cleaned = [read(PUBLIC/(n+'.json')) for n in (
        'token_summary','cross_family_admission_recommendations','final_process_shutdown',
        'delivery_archive','local_storage_cleanup')]
    assert receipt['sha256']==cleaned['verified_delivery_sha256'] and cleaned['remaining_files']==0
    today=datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
    def metric(row):
        return f"{row['calls']} | {row['confirmed_tokens']:,} | {fmt(row['input_cache_hit_rate'])} | {row['unknown_requests']}"
    def label(row):
        return row.get('error_type') or '无'
    a='、'.join(f"{r['model']} ({r['domain']})" for r in review['cell_3a']) or '无'
    b='、'.join(review['cell_3b']) or '无'
    text=[
        '# Phase 2C-Probes Paid 跨家族探针',
        '',
        f"{today} 在星云 nebula_dev 执行单次串行 CPU 作业，平台终态为 {shutdown['nebula_status']}。"
        f"打包后 {receipt['offline_tests_passed']} 项离线测试全部通过。P0 基线为 `a569d1f`，SWE 单后端为 ROCK `my_project`。",
        '',
        f"独立账本共 {tokens['calls']} 次请求，确认 {tokens['confirmed_tokens']:,} Token，"
        f"保留 {tokens['retained_reservations']:,}，合计 {tokens['confirmed_plus_retained_reservations']:,} / 6,000,000。"
        f"未知 {tokens['unknown_requests']} 次，越界 {tokens['bound_violations']} 次，自动重试和回退均为 0。",
        '',
        '## P1 教练工具闭环',
        '',
        '| 模型 | 单步解码 / 8 | 闭环 / 2 | 两次写入均保真 | 调用 | 确认 Token | 缓存命中率 | 未知 | 异常 |',
        '|---|---:|---:|---|---:|---:|---:|---:|---|']
    for r in coaches:
        text.append(f"| {r['model']} | {sum(d['decoded_steps'] for d in r['dialogs'])}/8 | "
                    f"{sum(d['closed'] for d in r['dialogs'])}/2 | {'是' if r['file_fidelity'] else '否'} | {metric(r)} | {label(r)} |")
    text+=['','MiniMax 的 optimizer 将多调用包拆成了四个单动作，未在四包内提交。'
           '本地代理拒绝继续调用，记录 HTTP 400。GLM-5 与 DeepSeek 的两组工具配对均成功，'
           '但原始写入参数均缺少最后一个 LF，四次文件比对均未通过。','','## P2 冻结 IMO 验证集','',
           '| 模型 | 返回答案 | 合法率 | 精确准确率 | 归一化 MAE | 均秒 | 调用 | 确认 Token | 缓存命中率 | 未知 | 异常 |',
           '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|']
    for r in imo:
        text.append(f"| {r['model']} | {r['answered']}/10 | {fmt(r['valid_label_rate'])} | "
                    f"{fmt(r['exact_label_accuracy'])} | {fmt(r['normalized_MAE'])} | {fmt(r['mean_case_seconds'])} | "
                    f"{metric(r)} | {label(r)} |")
    dialogs=swe.get('synthetic_dialogs',[])
    cases=swe.get('source_cases',[])
    closed=sum(d['closed'] for d in dialogs)
    scored=sum(c['scored'] for c in cases)
    text+=['','两者都答对 7 题。DeepSeek 的归一化 MAE 较低，GLM-5 的平均耗时较短且消耗更少。'
           '仅凭十题无法判定哪一个模型总体更好。','','## P3 MiniMax-M2.5 SWE 执行器','',
           f"ROCK 零 Token 预检为 {swe.get('preflight',{}).get('status','未启动')}。"
           f"合成工具对话执行 {len(dialogs)}/10 局，闭环 {closed}/10，源域官方判分 {scored}/3 题。"
           f"Pass@1 为 {fmt(swe.get('pass_at_1'))}，正常完成率为 {fmt(swe.get('normal_completion_rate'))}。"
           f"每题平均 {fmt(swe.get('mean_case_tokens'))} Token，平均耗时 {fmt(swe.get('mean_case_seconds'))} 秒。",
           '', '第 3、4 局的最后启动记录均为 pending，未就绪且没有模型调用。两台实例均已删除，'
           '终态未提供阶段明细，未见限流信号。两局计入端到端闭环分母，未归为模型失败。'
           '其余 8 局均成功。未达到门槛，三题均未执行，无官方判分日志。', '', '必须完成 10 局且至少 9 局闭环、无未知请求，方可启动源域验证。判分不完整时不填补零分。缓存字段缺失时保留空值。',
           '', '## 候选与封存','',
           f'- Cell 3b 教练候选为 {b}。要求双闭环、全部原生步骤和 Unicode 与末尾换行字节保真。',
           f'- Cell 3a 执行器候选为 {a}。IMO 要求十题完整且标签全部合法，SWE 要求合成门控通过并取得三题官方判分。候选均要求无未知请求。',
           '- 样本仅支持接口和小规模表现审阅。正式进化与封存测试仍未授权。',
           f"- 星云作业 `{shutdown['task_id']}` 已终止。复查 {shutdown['rock_experiments']} 个 ROCK 实验，活动实例与临时加密对象均为 0。",
           f"- 交付包 SHA-256 为 `{receipt['sha256']}`。OSS CLI 已核验 {receipt['members']} 个外层成员与 {receipt['worker_members']} 个工作包成员。本轮本机工作目录已清空。"]
    REPORT.write_text('\n'.join(text)+'\n')
    for path in PUBLIC.iterdir():
        public_check(path)
    log=ROOT/'LOG.md'
    line=(f"- {today} Phase 2C-Probes Paid 单作业 {shutdown['nebula_status']}，P1 教练候选为 {b}，"
          f"P2/P3 执行器候选为 {a}。SWE 合成闭环 {closed}/10，源验证判分 {scored}/3。"
          f"独立账本 {tokens['calls']} 次调用，确认 {tokens['confirmed_tokens']:,} Token，"
          f"含预留 {tokens['confirmed_plus_retained_reservations']:,}/6,000,000，未知 {tokens['unknown_requests']}。"
          f"星云终态、ROCK 与密文清零、历史冻结、OSS 回读及本机清理均已核验。交付 SHA `{receipt['sha256']}`。"
          "Phase 2C-1 未启动，等待人工审阅。\n")
    if receipt['sha256'] not in log.read_text():
        with log.open('a') as f:
            f.write(line)


if __name__=='__main__':
    main()
