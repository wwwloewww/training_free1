"""Verify this run's early-stop disposition from the original signed-off evidence."""
from .delivery import *


def review():
    import oss2
    s=read(PUBLIC/'seed42_r2_3_summary.json')
    assert s['job']['status']=='FAILED' and s['partial_stage']=='round-2_validation'
    assert not s['stages'] and not list(oss2.ObjectIterator(store(),prefix=SCOPE+'checkpoints/'))
    raw,_=worker()
    cfg=gate()
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        e=Evidence(t)
        cases={cfg['images'][r['case']]:r['slot'] for r in
               (e.item(n[7:-5]) for n in e.names if n.startswith('output/episodes/') and n.endswith('/decision.json'))
               if r['purpose']=='candidate_validation' and 'error' in r and 'passed' not in r}
        assert len(cases)==5
        rows=[]
        for n in sorted(e.names):
            if not n.endswith('-executor/output/actor_result.json'):continue
            r=e.item(n[7:-5])
            if r['status']=='completed':continue
            root=n[7:].split('/output/actor_result')[0]
            ep=e.item(root+'/inputs/episode')
            rows.append(dict(slot=cases[ep['public_instance']['bound_image']],actor=root.split('/')[-1],
                error_type=r['error_type'],broker_http=r.get('broker_HTTP_status'),exit_ns=r['container_exited_monotonic_ns'],
                seconds=round((r['container_exited_monotonic_ns']-r['container_started_monotonic_ns'])/1e9,3)))
        rows.sort(key=lambda r:r['exit_ns'])
        assert {r['slot'] for r in rows}==set(cases.values())
        assert rows[0]['error_type']=='RuntimeError' and all(r['broker_http']==402 for r in rows[1:])
        first=rows[0]['exit_ns']
        for row in rows:row['after_first_exit_ms']=round((row.pop('exit_ns')-first)/1e6,3)
        assert len(set(e.data(p[7:]) for p in e.names if p.endswith('executor.stderr.txt')))==1
        assert e.item('ledger_summary')['remaining']>40000000
        assert not any(n.startswith('output/checkpoints/round-2/') for n in e.names)
    write(PUBLIC/'validation_stop.json',dict(exit_order=rows,submitted_checkpoint=False,
        failed_stage=s['partial_stage'],ungraded_slots=5,model_calls_in_diagnosis=0))
    grades=read(PUBLIC/'grade_receipts.json')
    train=[r for r in grades if r['purpose']=='candidate_train']
    assert len(train)==5 and len(grades)==14 and all(r['cli_verified'] for r in grades)
    assert s['local_loop_cap_grading_verified'] and s['local_loop_cap_slots']==['s000']
    assert s['ledger']['settled']==s['ledger']['model_api_calls'] and not s['ledger']['unknown_requests']
    s['partial_round2']=dict(train_passed=sum(r['passed'] for r in train),train_graded=5,
        validation_graded=0,validation_passed=None,admitted=None,retained_validation_score=.2,
        hard_audit=None,contamination=None,checkpoint_sha256=None,outer_meta_started=False)
    write(PUBLIC/'seed42_r2_3_summary.json',s)
    m=read(PUBLIC/'resume_manifest.json')
    m.update(last_verified_round=1,round1_restore_verified=s['round1_restore']['restored'],
        h1_sha256=H0,g1_sha256=G1,round1_object_suffix=ROUND1_CHECKPOINT_SUFFIX,
        unavailable_reason='R2 validation aborted before grading. No R2 or R3 checkpoint. No three-round cost estimate.')
    write(PUBLIC/'resume_manifest.json',m)


if __name__=='__main__':review()
