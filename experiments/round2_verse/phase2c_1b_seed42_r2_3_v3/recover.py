"""Read-only, pinned recovery to the input of outer_meta. No checkpoint creation."""
import io, gzip, json, sys, tarfile
from pathlib import Path
from ..phase2c_1b_seed42_r2_3_v2 import delivery as old
from ..phase2c_1b_seed42_r2_3_v2.trace_view import compact_trace
from .cloud_ack import sha,require,verify

DELIVERY='92cee9daaccb81ad9c6759c62cc2f27ff0a2ad448748efb0d5e9287b557d5e96'
WORKER='97682c77db8e3ae5e68278f0aad12628cca8475bc2c42911d6d130ea6b7f9d68'
def recover(raw,receipts):
    require(sha(raw)==WORKER)
    t=tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw)),mode='r:')
    e=old.Evidence(t)
    frozen=e.item('reviewed-source-manifest')['files']
    for f in ('patched/verse/runtime/swe_judge.py','phase2b_rev8_resume/rev9_probes.py',
              'phase2b_rev8_resume/visibility.py','phase2b_rev8_resume/experiment_backend.py'):
        require(sha((old.SNAP/f).read_bytes())==frozen[f])
    sys.path[:0]=[str(old.SNAP),str(old.SNAP/'patched')]
    from verse.runtime import swe_judge as judge
    from phase2b_rev8_resume.rev9_probes import Rev9ProbeFirewall
    from phase2b_rev8_resume.experiment_backend import metric_rows
    stats,_=old.ledger(e)
    require(stats['api_tokens']==22325084 and stats['remaining']==32674916 and
            stats['unknown_requests']==stats['retained']==stats['roles']['outer_meta']['calls']==0)
    pid=old.roles_evidence(e,2)
    require(pid['roles']=={'executor':24,'optimizer':1} and pid['conflicts']==0)
    r1='checkpoints/round-1/'
    previous=e.item(r1+'receipt')
    private=e.item(r1+'private_resume')
    require(private['split_sha256']==old.SPLIT and previous['validation_score']==.2)
    def files(path):
        return {n[len(path)+7:]:sha(e.data(n[7:])) for n in e.names if n.startswith('output/'+path)}
    # Worker tar omits empty directories. R1 index modes are pinned by both original digests.
    dirs='harness_code middleware skills subagents tool_notes'.split()
    for name,subdirs,h in [('h',dirs,old.H0),('g',['skills','teacher_code'],old.G1)]:
        manifest={k:[0o644,v] for k,v in files(r1+name+'/').items()}
        manifest.update({k:[0o755,None] for k in subdirs})
        require(sha(json.dumps(manifest,sort_keys=True).encode())==previous[name+'_sha256']==h)
    root,=[n[7:-len('roles.private.json')] for n in e.names if n.startswith('output/e/r2-') and n.endswith('/roles.private.json')]
    actors=root+'actors/'
    optimizer=e.item(actors+'0001-optimizer/output/actor_result')
    require(optimizer['submitted'] and optimizer['turns']==stats['roles']['optimizer']['calls'])
    firewall=Rev9ProbeFirewall(old.TRAIN,old.VAL)
    messages=optimizer['messages']
    evidence=[dict(task_id=r['task_id'],trace=compact_trace(r['trace'])) for r in firewall.training_evidence(private['traces'])]
    require(json.loads(messages[0]['content'])==dict(round=2,aggregate_history=private['history'],
            training_failures=evidence,training_task_ids=old.TRAIN))
    blocks=[c for m in messages[1:] for c in m['content']]
    for c in blocks:
        if c.get('name') in firewall.LIMITS:
            reply,=[b for b in blocks if b.get('tool_use_id')==c['id']]
            try:
                firewall.accept(c['name'],c['input'])
            except PermissionError:
                require(reply['is_error'])
            else:
                require(not reply['is_error'])
    require(len(firewall.calls)==6)
    candidates=set()
    answers=[]
    for i in range(2,26):
        base=actors+f'{i:04d}-executor/'
        episode=e.item(base+'inputs/episode')
        answer=e.item(base+'output/actor_result')
        require(answer['status']=='completed')
        answers.append((i>=16,episode['public_instance']['bound_image'],sha(answer['patch'].encode())))
        if i>=16:
            tree=dict(files={k:dict(mode=0o644,sha256=v) for k,v in files(base+'fresh-s0/').items()},
                      directories={k:0o755 for k in dirs},root_mode=0o777)
            h=sha(json.dumps(tree,sort_keys=True,separators=(',',':')).encode())
            require(h==episode['expected_harness_tree_sha256'])
            candidates.add(h)
    candidate,=candidates
    require(len(receipts)==24)
    partitions={'candidate_train':old.TRAIN,'candidate_validation':old.VAL}
    groups={k:{} for k in partitions}
    for i,r in enumerate(receipts):
        slot=f's{i:03d}'
        base='episodes/round-2/'+slot+'/'
        row=e.item(base+'decision')
        k=row['case']
        require(r['slot']==row['slot']==slot and row['cleanup']=='verified' and r['task_sha256']==sha(k.encode()))
        require(r['purpose']==row['purpose'] and r['normal_completion']==row['normal_completion'])
        require(r['cli_verified'] and r['offline_recovered']==(19<=i<=22)==('checkpoint' not in row))
        instance=judge._as_instance(e.item('private-records/'+k))
        meta=e.item(base+slot+'.receipt')
        answers.remove((i>=14,meta['image'],meta['patch_sha256']))
        log=e.data(base+slot+'.private.log')
        data=e.data(base+slot+'.receipt.json')+b'\n'+log
        verify(data,dict(bytes=len(data),sha256=r['checkpoint_sha256']),[meta['image']])
        require(meta['head']==row['solver_head']==instance['base_commit'] and sha(log)==r['log_sha256'])
        require(meta['test_sha256']==sha(instance['test_patch'].encode()) and meta['patch_sha256']==r['patch_sha256'])
        script=judge._build_eval_script(instance,instance['FAIL_TO_PASS']+instance['PASS_TO_PASS'])
        require(sha(script.encode())==meta['script_sha256'])
        passed=bool(judge._resolved_from_log(instance,log.decode(errors='replace')))
        require(passed==r['passed'])
        if i>=14:
            purpose='candidate_train' if i<19 else 'candidate_validation'
            require(row['purpose']==purpose and k in partitions[purpose] and k not in groups[purpose])
            groups[purpose][k]=dict(passed=passed,normal_completion=row['normal_completion'])
        else:
            require(row['purpose']=='probe')
    require(not answers)
    train,val=[metric_rows([groups[p][k] for k in keys]) for p,keys in partitions.items()]
    require(val['pass_at_1']==previous['validation_score'])
    history=private['history']+[dict(generation=2,training_aggregate=train,validation_aggregate=val)]
    outer=dict(round=2,aggregate_history=history,current_validation=val['pass_at_1'],
               probe_calls=firewall.calls,training_failures=evidence)
    prompt=json.dumps(outer,ensure_ascii=False).encode()
    return outer,dict(source_sha256=DELIVERY,worker_sha256=WORKER,roles=pid,official_regraded=24,
        recovered_late=4,formal_tree_copies=10,candidate_tree=candidate,train=train,validation=val,
        admitted=False,h_retained=old.H0,g_input=old.G1,outer_input_sha256=sha(prompt),
        accepted_probes=len(firewall.calls),next_slot='s024',prior_calls=stats['model_api_calls'],
        spent=stats['api_tokens'],remaining=stats['remaining'],new_model_calls=0,new_tokens=0,
        round2_committed=False,next_action='outer_meta',paid_resume_started=False)

def main():
    proof=old.read(old.PUBLIC/'delivery_archive.json')
    require(proof['sha256']==DELIVERY and proof['worker_sha256']==WORKER)
    row=dict(proof,key=old.KEY,layout='delivery',kind=old.NAME)
    _,data=old.full_read(row,True)
    require(sha(data)==DELIVERY and old.members(data,row)==proof['members'])
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(data)),mode='r:') as t:
        receipts=json.load(t.extractfile('public/grade_receipts.json'))
        _,report=recover(t.extractfile('worker/results.tar.gz').read(),receipts)
    old.write(old.PUBLIC.with_name(Path(__file__).parent.name)/'r2_recovery.json',report)
    print(report)

if __name__=='__main__':
    main()
