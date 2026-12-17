"""Forensic export of the completed S0 readings. This is not a release or continuation gate."""
from .collect import *
from .checkpoints import archive
from ..phase2c_1.isolation import tree_manifest
from ..phase2b_rev8_resume.pid_isolation import overlapping_pairs
import itertools
KEY_HOLD=SCOPE+'checkpoints/baseline/quarantine.tar.gz'

def conflicts(rows):
    host,={r['host_pid_namespace'] for r in rows}
    overlapping_pairs(rows,host)
    collisions=[]
    for l,r in itertools.combinations(sorted(rows,key=lambda v:v['started_monotonic_ns']),2):
        if l['identity']['pid_namespace']!=r['identity']['pid_namespace']:continue
        interval=min(l['exited_monotonic_ns'],r['exited_monotonic_ns'])-r['started_monotonic_ns']
        if interval>0:
            collisions.append(dict(left=l['run'],right=r['run'],supervisor_overlap_s=round(interval/1e9,4)))
    return collisions

def recover():
    cfg=gate()
    summary=read(PUBLIC/'seed42_r1_3_summary.json')
    assert summary['job']['status']=='FAILED' and not summary['stages']
    assert summary['failure_frames'][-1]==dict(function='save',line=118,file='evolve.py')
    assert summary['ledger']['retained']==0 and summary['ledger']['model_api_calls']==558
    assert len(read(PUBLIC/'terminal_checks.json'))==29 and read(PUBLIC/'final_process_shutdown.json')['remaining_active_instances']==0
    raw,worker_proof=worker()
    with tarfile.open(fileobj=io.BytesIO(raw)) as t,tempfile.TemporaryDirectory(dir=WORK) as d:
        root=Path(d)
        e=Evidence(t)
        where,=[s[7:-len('roles.private.json')] for s in e.names if s.endswith('/roles.private.json')]
        rows=e.item(where+'roles.private')
        assert len(rows)==10
        clash,=conflicts(rows)
        grade_rows=read(PUBLIC/'grade_receipts.json')
        by_hash={r['task_sha256']:r for r in grade_rows}
        images={v:k for k,v in cfg['images'].items()}
        messages=[]
        for name in e.names:
            if re.fullmatch('output/provider/[0-9a-f]{32}.json',name):
                msg=json.loads(t.extractfile(name).read())['messages'][1]['content']
                messages.append((t.getmember(name).mtime,msg))
        assert len(messages)==summary['ledger']['model_api_calls']
        timing={}
        traces={}
        results={}
        for row in rows:
            assert row['role']=='executor' and row['status']=='completed' and not row['container_exit_code']
            who=row['run']
            a=where+who+'/'
            inputs=e.item(a+'inputs/episode')
            output=e.item(a+'output/actor_result')
            identity=output['identity']
            assert identity==row['identity'] and identity['uid']==10001 and identity['no_private_imo_mounts'] and identity['g_assets_absent']
            assert inputs['expected_harness_tree_sha256']==read(BUNDLE/'frozen-s0-manifest.json')['tree_sha256']
            case=images[inputs['public_instance']['bound_image']]
            r=by_hash[digest(case.encode())]
            assert r['cleanup']=='verified' and r['patch_sha256']==digest(output['patch'].encode())
            assert case not in results
            results[case]=r['passed']
            if case in TRAIN and not r['passed']:traces[case]=output['transcript']
            problem=inputs['public_instance']['problem_statement']
            ts=sorted(dt for dt,msg in messages if problem in msg)
            assert ts
            timing[who]=dict(first_request=ts[0],last_request=ts[-1],calls=len(ts),
                     result_written=t.getmember('output/'+a+'output/actor_result.json').mtime)
        assert sum(r['calls'] for r in timing.values())==len(messages)
        left,right=timing[clash['left']],timing[clash['right']]
        clash.update(request_gap_s=round(right['first_request']-left['last_request'],4),
                     result_to_request_gap_s=round(right['first_request']-left['result_written'],4))
        assert set(results)==set(TRAIN+VAL)
        train=[results[k] for k in TRAIN]
        val=[results[k] for k in VAL]
        state=root/'baseline'
        receipt=e.item('commits/baseline/receipt')
        assert receipt['baseline_train_score']==sum(train)/5 and receipt['baseline_val_score']==sum(val)/5
        frozen=read(BUNDLE/'frozen-s0-manifest.json')
        for name,mode in frozen['directories'].items():
            sub=state/'h'/name
            sub.mkdir(parents=True,exist_ok=True)
            sub.chmod(mode)
        (state/'h').chmod(frozen['root_mode'])
        (state/'g/skills').mkdir(parents=True)
        (state/'g/skills').chmod(0o755)
        for m in t:
            key=m.name.removeprefix('output/')
            if key.startswith('commits/baseline/'):
                dest=state/key.removeprefix('commits/baseline/')
            elif key.startswith('episodes/baseline/'):
                dest=root/'grades'/key.removeprefix('episodes/baseline/')
            else:continue
            assert m.isfile() and '..' not in dest.parts
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(t.extractfile(m).read())
            dest.chmod(m.mode & 0o777)
        (state/'g/teacher_code').chmod(0o755)
        assert tree_manifest(state/'h')==frozen
        assert digest_tree(state/'h')==receipt['h_sha256'] and digest_tree(state/'g')==receipt['g_sha256']
        assert not security_audit(state/'g') and not any(p.read_bytes() for p in (state/'g').rglob('*') if p.is_file())
        (state/DB).write_bytes(e.data(DB))
        (state/'g_r.diff').write_bytes(b'')
        doc=dict(status='quarantined',accepted=False,automatic_resume=False,source_worker_sha256=worker_proof['sha256'],
                 observed_train_passed=sum(train),observed_validation_passed=sum(val),actor_count=len(rows),
                 private_pid1_observations=len(rows),collision=clash,tree_sha256=dict(h0=receipt['h_sha256'],g0=receipt['g_sha256']),
                 error='supervisor_interval_namespace_collision',verified_grades=10,
                 empty_directories_reconstructed=True,baseline_started_to_last_actor_seconds=round(
                    (max(x['exited_monotonic_ns'] for x in rows)-min(x['started_monotonic_ns'] for x in rows))/1e9,3))
        write(state/'quarantine.json',doc)
        write(state/'metrics.json',dict(round=0,total=summary['ledger'],train_passed=sum(train),validation_passed=sum(val),grades=10))
        write(state/'private_resume.json',dict(traces=traces,serial=10,results=dict(train=train,validation=val),
                  split_sha256=SPLIT,role_count=10,history=[dict(generation=0,training_aggregate=dict(pass_at_1=sum(train)/5),
                  validation_aggregate=dict(pass_at_1=sum(val)/5))],timing=timing))
        payload=archive(state,[(root/'grades','grades')])
        proof=dict(object_suffix=KEY_HOLD[len(PREFIX):],sha256=digest(payload),bytes=len(payload),members=inspect(payload))
        b=store()
        if not b.object_exists(KEY_HOLD):
            b.put_object(KEY_HOLD,payload,headers={'x-oss-forbid-overwrite':'true'})
        _,actual=full_read(dict(proof,key=KEY_HOLD),True)
        assert actual==payload
        last=restore([('baseline',actual,digest(actual))],root/'test',root/'test'/DB)
        assert last==receipt
        doc.update(quarantine_archive=proof,offline_restore_verified=True,recomputed_model_calls=0)
        write(PUBLIC/'baseline_forensics.json',doc)
        summary.update(baseline_observations=doc,partial_stage='baseline_before_commit',pid_gate_passed=False)
        write(PUBLIC/'seed42_r1_3_summary.json',summary)
        r=read(PUBLIC/'resume_manifest.json')
        r.update(quarantined_baseline=proof,baseline_accepted=False,reason='PID lifetime evidence requires review')
        write(PUBLIC/'resume_manifest.json',r)
        print(doc,flush=True)

if __name__=='__main__':recover()
