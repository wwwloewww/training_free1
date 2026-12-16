"""Verify the single terminal job, reconcile every paid event and recheck sandbox cleanup."""
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import tarfile
import time
from collections import Counter

from ..phase2b_rev8_relaunch import control
from ..phase2b_rev8_resume.history_layered import full_read, members
from ..phase2c_0.prefetch import direct_store
from .history import RUN, PUBLIC, read, write, sha, NAME
from .paid_control import gate, PREFIX_RUN
from .policy import AUTH, CLOSED, STAGE_LIMITS, MODEL_LIMITS, OUTPUT

REPORTS = ('cell3b_coach_probes.json', 'cell3a_imo_executor_probes.json', 'cell3a_swe_minimax_probe.json')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def worker():
    platform = read(RUN/'platform-check.json')
    state = read(RUN/'latest-status.json')
    assert platform['status'] in control.TERMINAL and state['terminal']
    proof = {**state['artifact'], 'kind':NAME, 'layout':'output','key':PREFIX_RUN+'results.tar.gz'}
    _, raw = full_read(proof, True)
    assert members(raw,proof)==proof['members']
    write(RUN/'cli_verified_receipt.json',dict(**proof,full_cli_readback=True,all_member_sha256_verified=True))
    return raw


def rock_zero(created):
    if not created:
        return []
    key = subprocess.check_output(['/usr/bin/security','find-generic-password','-s','rock-my_project',
                                   '-a',os.environ['USER'],'-w'], text=True, timeout=20).strip()
    env = {**os.environ, 'NO_PROXY':'.alibaba-inc.com','no_proxy':'.alibaba-inc.com','ROCK_API_KEY':key}
    counts = []
    for experiment in created:
        assert re.fullmatch('phase2c-paid-[0-9a-f]{32}',experiment)
        result = subprocess.run(['rockcli','experiment',experiment,'sandboxes','--status','RUNNING,PENDING',
                                 '-o','json'], env=env, capture_output=True, timeout=60)
        assert result.returncode==0
        doc = json.loads(result.stdout)
        assert doc['namespace']=='my_project' and doc['experimentId']==experiment
        counts.append(doc['pagination']['total'])
        assert counts[-1]==0
    return counts


def audit_ledger(db_bytes, evidence, get):
    # The worker closed/checkpointed SQLite. Open only an in-memory copy.
    db = sqlite3.connect(':memory:')
    try:
        assert db_bytes[:16]==b'SQLite format 3\x00'
        # sqlite3_deserialize cannot use a disk-backed WAL. Change only
        # the copy's two journal-format bytes after confirming a standalone DB.
        db.deserialize(db_bytes[:18]+b'\x01\x01'+db_bytes[20:])
        assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
        policy, stopped = db.execute('select policy,stopped from settings where id=1').fetchone()
        assert json.loads(policy)==dict(namespace=NAME,limit=6000000,stages=STAGE_LIMITS,models=MODEL_LIMITS)
        assert bool(stopped)==evidence['stopped']
        rows = [dict(request_id=r[0],stage=r[1],role=r[2],model=r[3],reserved=r[4],used=r[5],
                     state=r[6],**json.loads(r[7])) for r in db.execute('select * from events order by rowid')]
        assert rows==evidence['events']
    finally:
        db.close()
    stages = {k:0 for k in STAGE_LIMITS}
    breakdown = {s:{m:0 for m in limits} for s,limits in MODEL_LIMITS.items()}
    retained = confirmed = raw_count = identity_mismatches = 0
    states = Counter()
    order = [(s,m) for s in MODEL_LIMITS for m in MODEL_LIMITS[s]]
    sequence = []
    for r in rows:
        sid, model, rid = r['stage'],r['model'],r['request_id']
        sequence.append(order.index((sid,model)))
        event = json.loads(get('provider-responses/'+rid+'.json'))
        assert event['id']==rid and event['role']==r['role'] and event['automatic_retries']==r['sdk_retries']==0
        req = event['request']
        assert digest(json.dumps(req,ensure_ascii=True,separators=(',',':')).encode())==r['wire_sha256']
        assert req['model']==model and req['temperature']==0 and req['enable_thinking'] is True
        tools = {t['function']['name'] for t in req.get('tools',[])}
        assert 'store_diff' not in tools
        if sid=='2C-P3':
            assert tools=={'bash','submit'} and req['max_tokens']==4096
        else:
            assert req['max_tokens']==OUTPUT[sid][model]
            if sid=='2C-P2':
                assert not tools
        bound = len(json.dumps(req,ensure_ascii=True).encode())+4096+1024*len(req['messages'])
        bound += { 'MiniMax-M2.5':204800,'glm-5':202752,'deepseek-v4-pro':0 }[model]+req['max_tokens']+10
        assert r['reserved']==max(bound,AUTH['reservation_floors'][model])
        assert stages[sid]+r['reserved']<=STAGE_LIMITS[sid]
        assert breakdown[sid][model]+r['reserved']<=MODEL_LIMITS[sid][model]
        assert confirmed+retained+r['reserved']<=6000000
        states[r['state']]+=1
        if r['state'] in ('settled','bound_violation'):
            assert r['usage']==event['response']['usage'] and r['used']==r['usage']['total_tokens']
            identity_mismatches += event['response']['model']!=model
            assert get('provider-responses/'+rid+'.sse')
            raw_count+=1
            charge=r['used']
            confirmed+=charge
        else:
            assert r['state']=='unknown'
            charge=r['reserved']
            retained+=charge
        stages[sid]+=charge
        breakdown[sid][model]+=charge
    assert sorted(sequence)==sequence
    assert confirmed==evidence['confirmed_tokens'] and confirmed+retained==evidence['confirmed_plus_retained_reservations']
    assert states['unknown']==evidence['unknown_requests']
    return dict(calls=len(rows), confirmed_tokens=confirmed, retained_reservations=retained,
                confirmed_plus_retained_reservations=confirmed+retained, hard_limit=6000000,
                stopped=evidence['stopped'],unknown_requests=states['unknown'],bound_violations=states['bound_violation'],
                by_stage=stages,by_stage_model=breakdown, automatic_retries=0, fallbacks=0,
                response_identity_mismatches=identity_mismatches, provider_records_verified=len(rows),
                settled_sse_verified=raw_count,sqlite_integrity_checked=True,ledger_sha256=digest(db_bytes))


def recommendations(coaches,imo,swe,tokens):
    a,b=[],[]
    if not tokens['stopped'] and not tokens['response_identity_mismatches']:
        for row in coaches:
            if (row['closed_loop_rate']==row['single_step_decode_rate']==1 and row['file_fidelity']
                    and not row['unknown_requests'] and not row['budget_stopped']):
                b.append(row['model'])
        for row in imo:
            if row['valid_label_rate']==1 and row['answered']==10 and not row['unknown_requests']:
                a.append(dict(model=row['model'],domain='imo_grading',accuracy=row['exact_label_accuracy']))
        if ((swe.get('tool_closure_rate') or 0)>=.9 and swe.get('pass_at_1') is not None
                and not swe['unknown_requests'] and not swe['budget_stopped']):
            a.append(dict(model=swe['model'],domain='swe',pass_at_1=swe['pass_at_1']))
    return dict(status='pending_human_review',cell_3a=a,cell_3b=b,authorizations=CLOSED)


def main():
    plan=read(RUN/'plan.json')
    gate(RUN,plan)
    platform,state=control.poll(RUN,plan,show=False)
    assert platform in control.TERMINAL and state and state['terminal']
    print(platform,state['status'],state.get('error_type'),flush=True)
    store=direct_store()
    assert all(not store.object_exists(key) for key in plan['envelope_keys'].values())
    raw=worker()
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        names=set(t.getnames())
        def get(name):
            return t.extractfile('output/'+name).read()
        def item(name):
            return json.loads(get(name))
        assert get('reviewed-source-manifest.json')==(RUN/'bundle/source-manifest.json').read_bytes()
        summary=item('worker_summary.json')
        print('worker',summary['exit_code'],summary.get('step'),summary.get('model_api_calls'),flush=True)
        assert summary.get('engine_namespace_stopped')
        assert 'output/'+AUTH['ledger']+'-wal' not in names
        tokens=audit_ledger(get(AUTH['ledger']),item('ledger_export.private.json'),get)
        for k,v in item('token_summary.json').items():
            if k!='simulation_only':
                assert v==tokens[k]
        assert summary['model_api_calls']==tokens['calls'] and summary['api_tokens']==tokens['confirmed_tokens']
        assert summary['bailian_credential_received'] and summary['rock_credential_received']
        result=[item(n) if 'output/'+n in names else ([] if i<2 else {'status':'not_started'})
                for i,n in enumerate(REPORTS)]
        for row in result[2].get('source_cases',[]):
            if 'grader_log_sha256' in row:
                assert digest(get('s/grader-%d.private.log'%(row['index']-1)))==row['grader_log_sha256']
                row['grader_log_sha256_verified']=True
        created=item('sandbox.private.json')['created']
        assert len(created)==item('sandbox_shutdown.json')['experiments']
        assert not any(item('sandbox_shutdown.json')['active_counts'])
        counts=rock_zero(created)
        for name,report in zip(REPORTS,result):
            write(PUBLIC/name,report)
        write(PUBLIC/'token_summary.json',tokens)
        write(PUBLIC/'cross_family_admission_recommendations.json',recommendations(*result,tokens))
    write(PUBLIC/'final_process_shutdown.json',dict(task_id=read(RUN/'task.json')['task_id'],
          nebula_status=platform,terminal=True,worker_exit=summary['exit_code'],engine_namespace_stopped=True,
          verified_worker_sha256=digest(raw),project='my_project',rock_experiments=len(counts),
          active_counts=counts,remaining_rock_instances=sum(counts),remaining_encrypted_objects=0,
          both_received=True,authorizations=CLOSED))
    print('Reconciled',tokens['calls'],tokens['confirmed_tokens'],len(counts))


if __name__=='__main__':
    main()
