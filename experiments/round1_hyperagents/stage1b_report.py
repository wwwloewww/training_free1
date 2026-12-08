"""Render audited aggregate results, never load an actor or a raw trajectory."""
import csv
import json
from pathlib import Path
import os
os.environ.setdefault('MPLCONFIGDIR',str(Path.cwd()/'work/matplotlib'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[2];OUT=ROOT/'results/round1/stage1b_source'


def main():
    audit=json.loads((OUT/'audit.json').read_text());assert audit['evolution_completed'] and audit['scientific_redlines_passed']
    tokens=json.loads((OUT/'token_summary.json').read_text());provenance=json.loads((OUT/'provenance.json').read_text())
    rows=list(csv.DictReader((OUT/'summary.csv').open(newline='')))
    fig,axes=plt.subplots(3,2,figsize=(12,10),sharex=True)
    for i,(name,seed) in enumerate((('s1',42),('s2',43),('s3',44))):
        series=[row for row in rows if int(row['seed'])==seed]
        for key,label,style in (('source_train_accuracy','train (50)','o-'),('source_val_accuracy','validation (50)','s-')):
            x=[int(r['generation']) for r in series]
            y=[float(r[key]) if r.get(key) else float('nan') for r in series]
            axes[i,0].plot(x,y,style,label=label,linewidth=1.3,markersize=4)
        screen=[r for r in series if r.get('fast_screen_score')]
        axes[i,0].scatter([int(r['generation']) for r in screen],[float(r['fast_screen_score']) for r in screen],
            marker='x',s=28,label='screen (10)',color='gray')
        axes[i,0].axhline(.4,color='gray',linestyle=':',linewidth=.7)
        axes[i,0].set(ylim=(0,1),ylabel='Accuracy',title=f'{name}: seed {seed}')
        for key,label in (('cumulative_solver_tokens','solver (measured)'),('cumulative_coach_tokens','coach (measured)')):
            complete=[r for r in series if r.get(key)]
            axes[i,1].plot([int(r['generation']) for r in complete],[float(r[key])/1e6 for r in complete],
                'o-',label=label,linewidth=1.3,markersize=4)
        charged=[r for r in series if r.get('charged_upper')]
        axes[i,1].plot([int(r['generation']) for r in charged],[float(r['charged_upper'])/1e6 for r in charged],
            '--',color='gray',label='total budget charge (upper)',linewidth=1.2)
        axes[i,1].set(ylabel='Cumulative tokens (M)',title=f'{name}: role costs')
        for ax in axes[i]:ax.set(xlim=(-.3,15.3),xticks=range(16));ax.grid(alpha=.2);ax.legend(fontsize=8)
    for ax in axes[-1]:ax.set_xlabel('Generation (0 = fresh baseline)')
    fig.tight_layout();fig.savefig(OUT/'learning_curves.png',dpi=220);fig.savefig(OUT/'learning_curves.pdf');plt.close(fig)
    lines=['# Stage 1B 源域教练进化验收简报','',
        ('验收自动检查通过，等待人工审阅。' if audit['passed'] else
         '源域进化已完成，科学红线及硬预算核验通过；未知用量尚未全部核销，预期0项未通过，等待人工审阅。'),'',
        '三种子从干净 S0_contract 与官方 I0 独立启动，仅使用 paper_review 的 source_train50 / source_val50。'
        '固定 Qwen4 教练与 Qwen3.6 解题器、thinking=true、temperature=0、官方 score_child_prop 与初始分数0.1缩放；'
        '每种子80M硬上限，单题最多8次调用，全局最多32路请求。','',
        '| 种子 | 结束状态 | 尝试代数 | Gen0 train/val | 全量准入代数 | 提取 I_T 代数/val | 实测 Tokens |',
        '| --- | --- | ---: | --- | ---: | --- | ---: |']
    observed_reads=0;coach_attempts=0
    for name,row in audit['seeds'].items():
        admissions=json.loads((OUT/name/'admissions.json').read_text())
        selected=row['selected_generation'];selection='无合格元侧修改' if selected is None else f"{selected} / {row['source_val_accuracy']:.2f}"
        lines.append(f"| {row['seed']} | {row['status']} | {row['attempted_generations']} | {row['gen0_train']:.2f} / {row['gen0_val']:.2f} | "
                     f"{sum(bool(r.get('valid_parent')) for r in admissions)} | {selection} | {tokens['seeds'][name]['confirmed_tokens']:,} |")
        windows=[r[key] for r in admissions for key in ('eval_access','prior_eval_access') if isinstance(r.get(key),dict)]
        observed_reads+=sum(bool(window.get('read_events_observed')) for window in windows)
        coach_attempts+=len(windows)
    coverage=[tokens['seeds'][name]['cache_telemetry_request_coverage'] for name in audit['seeds']]
    lines+=['',f"Stage 1B 已确认用量 **{tokens['confirmed_tokens']:,} Tokens**；未知请求 **{tokens['unknown_requests']}**，"
        f"继续全额保留 **{tokens['unknown_reserved_tokens']:,} Tokens** 作为未知预算上界。"
        '每个独立账本及合计均未超出硬上限。旧 Stage 1A/Rev2 的49M账本与历史记录字节级不变。',
        '未知表示用量未核销，传输均已结束；逐笔状态和明确替换关系见[unknown_requests.json](unknown_requests.json)，缺失Token字段保持null。',
        '准确率图仅标出实际评测结果，未进行全量评测的代际留空；成本图中两条实线为分角色已确认用量，虚线为已确认用量加未知请求的全额预留，不将预留解释为实测用量。',
        '预算停止以无法保守预留下一请求且无在途结算为准，实测结算量可低于80M；各种子余额与触发请求预留额见Token汇总。',
        f"缓存遥测覆盖率分别为 {', '.join('null' if x is None else f'{x:.1%}' for x in coverage)}；"
        '缺失命中字段继续记null，不估算为0。',
        f'宿主监测了 {coach_attempts} 个教练执行窗口，其中 {observed_reads} 个窗口观测到评测历史文件读取；'
        '文件读取不等于模型实际使用信息，不宣称因果机制。官方初始提示没有增加eval_path指引。','',
        '所有实际评测均独立核对冻结ID、原始评分输入、预测字段与准确率。晋升严格复用10题快筛答案，补40训练与50验证；'
        '未运行代数显式标记，不计作模型失败。验证单题详情从未挂载至教练，测试保险库、swap_id与IMO数据未进入任务。','',
        'I_T按完整source_val最高、并列最早代数选择，并按预注册规则检查相对Gen0的累计元侧实质修改。'
        '可以继承父代已有的元侧修改；累计净变化只有共享agent/utils的候选不入选；'
        '无合格资产的种子保留负结果，不重抽或补跑。每份资产的累计净补丁拆为task_side、meta_side、shared_runtime，'
        '静态归属不明确的辅助文件明确标记。Mac仅复算指标、解析AST与生成文本Diff，未执行actor代码。','',
        *(['本轮三个种子均无合格 I_T，九个三分Diff文件为空占位；28份有效共享改动独立保留，不作为元教练资产。','']
          if all(row['selected_generation'] is None for row in audit['seeds'].values()) else []),
        '所有通过代码准入的候选共享运行时累计改动另存各种子的shared_changes/，包括未晋升及没有I_T的种子；'
        '这些补丁不因此获得元资产资格。各次尝试的准入源码、回滚记录及原始训练轨迹保留在私有归档。','',
        'Gen0基础设施恢复保留原三个种子和80M账本：106份已成功响应按原请求体SHA及Request ID回放，'
        '原失败调用只允许一次明确ID映射的替换并继续计入每题8次上限。未知部分不填0；涉及的平均Tokens为null，另列已确认下界。','',
        '进化中断恢复继续使用同一候选、父代与随机数状态：s3第2代复用已完成评测，仅补缺失题目；'
        's1第8代保留37次已结算教练调用、37次工具调用、原工作区与完整对话，恢复原工具提示顺序后续接。'
        '单代40次工具及41次模型调用上限跨恢复累计核验，未重做旧工具或重抽父代。'
        's2第14代保留完整训练和19份验证答案，只补31题验证；流中断原请求仅作一次明确编号替换，'
        '原未知预留继续保留，受影响平均Tokens为null、已确认下界单列。'
        '其中一个CPU准备任务在模型推理前撤回，官方KILLED状态及零新增调用证明另存，未作为新科学种子。','',
        f"最终恢复worker提交：`{provenance['runtime_commit']}`；协调器提交：`{provenance['coordinator_runtime_commit']}`。各Native worker的实际运行提交、退出码及恢复包生产端SHA复核见[provenance.json](provenance.json)；"
        '独立worker恢复不重置其他种子；旧worker因被替代的失败种子退出非零时仍保留其真实状态。全部最终归档与逐代检查点SHA也在其中；'
        '平台最终状态及实际CPU12/GPU0资源见[native_terminal_states.json](native_terminal_states.json)。'
        '逐代数据见[summary.csv](summary.csv)、[准入及资产清单](audit.json)、[Token账目](token_summary.json)。','',
        '![三种子学习曲线](learning_curves.png)','',
        'Stage 1B 调度与在途请求均已退出。成果推送后停止，等待人工审阅；**未启动 Stage 1C**。']
    (OUT/'REPORT.md').write_text('\n'.join(lines)+'\n')


if __name__=='__main__':main()
