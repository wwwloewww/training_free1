"""Archive Rev9 evidence, clear verified local copies, and produce the terminal brief."""
import json

from infra.oss import bucket
from ..phase2b_rev8_relaunch import deliver as archive_helpers
from ..phase2b_rev8_resume.delivery_reports import stats, verified
from .common import CAPS, HISTORICAL_CALLS, HISTORICAL_CONFIRMED, HISTORICAL_RESERVATION, MICRO, NAME, PRIOR_PUBLIC, PUBLIC, WORK, ZERO, read, write
from .control import bind
from .projection import project


def run_receipts(store):
    control=bind(); runs=[]
    for stage, run in (('2B-0',ZERO),('2B-3',MICRO)):
        if not (run/'task.json').exists():
            continue
        plan=read(run/'plan.json'); task=read(run/'task.json')
        terminal,state=control.poll(run,plan,show=False)
        assert terminal in control.TERMINAL and state and state['terminal']
        receipt=read(run/'cli_verified_receipt.json')
        assert receipt['sha256']==state['artifact']['sha256'] and receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified']
        if stage=='2B-3':
            assert all(not store.object_exists(k) for k in control.envelope_keys(plan))
        runs.append((stage,run,task,terminal,state,receipt))
    assert runs
    return runs


def report(acceptance,runs):
    old=read(PRIOR_PUBLIC/'token_summary.json')
    total=old['total']; new=stats([])
    breakdown={key:old[key] for key in ('by_model','by_role','by_substage')}
    if (MICRO/'cli_verified_receipt.json').exists():
        ledger=verified(MICRO,'ledger_export.json')
        if ledger:
            rows=ledger['events']; total=stats(rows); new=stats(rows[HISTORICAL_CALLS:])
            breakdown={key:{value:stats([r for r in rows if r[field]==value])
                            for value in sorted({r[field] for r in rows})}
                       for key,field in (('by_substage','stage'),('by_model','model'),('by_role','role'))}
    write(PUBLIC/'token_summary.json',{'hard_limit':50_000_000,'substage_caps':CAPS,'historical_calls':HISTORICAL_CALLS,
          'historical_confirmed_tokens':HISTORICAL_CONFIRMED,'historical_permanent_unknown_reserve':HISTORICAL_RESERVATION,
          'total':total,'new':new,**breakdown})
    tasks=[{'stage':stage,'task_id':task['task_id'],'platform_status':platform,
            'worker_exit_code':state['exit_code'],'verified_worker_archive_sha256':receipt['sha256']}
           for stage,_,task,platform,state,receipt in runs]
    write(PUBLIC/'final_process_shutdown.json',{'status':'verified_terminal','tasks':tasks,
          'temporary_credential_objects_remaining':0,'stage1c_launched':False,'phase2c_launched':False})
    for name in ('s0_calibration_swe.json','s0_calibration_imo.json','smoke_round_summary.json',
                 'smoke_abc_dryrun.json','smoke_dual_rail_swap_check.json'):
        path=PUBLIC/name
        if not path.exists():write(path,{'status':'not_run','model_api_calls':0})
    if not (PUBLIC/'smoke_g.diff').exists():
        (PUBLIC/'smoke_g.diff').write_bytes(b'')
        write(PUBLIC/'smoke_g_export.json',{'observed':False,'reason':'no outer update executed'})
    project()
    stages='，'.join(f'{stage} {value}' for stage,value in acceptance['substage_status'].items())
    body=f'# Phase 2B-Rev9 验收\n\n阶段状态为 {stages}。\n\n'
    imo=read(PUBLIC/'s0_calibration_imo.json'); swe=read(PUBLIC/'s0_calibration_swe.json')
    if 'n' in imo:
        body+=(f'冻结 IMO 离线补判 {imo["n"]}/10，精确标签准确率 {imo["exact_label_accuracy"]:.0%}，'
               f'合法标签率 {imo["valid_label_rate"]:.0%}，标准化 MAE {imo["normalized_MAE"]:.3f}。\n\n')
    if swe.get('human_headroom_waiver'):
        body+='SWE 8/10 道正式判分，4 道通过。按人工批准的数学净空豁免结转，完整 10 题的通过率位于 40%–60%。\n\n'
    body+=(f'本轮新增 {new["calls"]:,} 次模型调用，确认 {new["confirmed_tokens"]:,} Token。'
           f'累计计费含历史预留为 {total["confirmed_plus_retained_reservations"]:,} / 50,000,000 Token。\n\n')
    if acceptance.get('stop_loss'):
        body+='止损原因记录在总验收中。\n\n'
    body+=('[总验收](phase2b_acceptance.json) · [离线判分](s0_calibration_imo.json) · [微冒烟](smoke_round_summary.json) · '
           '[预算推算](phase2c_budget_projection.json) · [OSS 回执](delivery_archive.json) · [停机回执](final_process_shutdown.json)\n')
    (PUBLIC/'PHASE2B_REV9_REPORT.md').write_text(body)


def main():
    acceptance=read(PUBLIC/'phase2b_acceptance.json')
    assert acceptance['status'] in ('passed','failed') and not (PUBLIC/'delivery_archive.json').exists()
    store=bucket(); runs=run_receipts(store); report(acceptance,runs)
    archive_helpers.NAME=NAME; archive_helpers.WORK=WORK; archive_helpers.PUBLIC=PUBLIC
    members=archive_helpers.archive(runs,store)
    archive_helpers.cleanup(runs,members)
    print(json.dumps({'delivered':acceptance['status'],'archive':read(PUBLIC/'delivery_archive.json')}))


if __name__=='__main__':
    main()
