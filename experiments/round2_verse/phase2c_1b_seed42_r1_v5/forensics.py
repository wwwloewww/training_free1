"""Read-only reproduction of the pre-implementation forensic gate."""
from experiments.round2_verse.phase2c_1b_seed42_r1_v4.collect import *
import itertools
if __name__ == "__main__":
    receipt=read(PUBLIC/'delivery_archive.json')
    assert receipt['sha256']=='91ab0b90e3facb37b95d66a9df0f0ce1db1bd0a8692cb6d732c48b2ddff04bc7'
    _,data=full_read(dict(receipt,key=PREFIX+receipt['object_suffix']),True)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        raw=t.extractfile('worker/results.tar.gz').read()
    assert digest(raw)==receipt['worker_sha256']
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        e=Evidence(t)
        db=sqlite3.connect(':memory:')
        buf=bytearray(e.data(DB))
        buf[18:20]=bytes([1,1])
        db.deserialize(bytes(buf))
        assert db.execute('pragma integrity_check').fetchone()==('ok',)
        (rid,meta),=db.execute("select id,metadata from events where state='unknown' and role='executor'").fetchall()
        wire=e.data('provider/'+rid+'.json')
        assert digest(wire)==json.loads(meta)['wire_sha256']
        sse=e.data('provider/'+rid+'.sse')
        assert b'invalid_parameter_error' in sse and digest(sse)==read(PUBLIC/'stream_stop.json')['stream_sha256']
        decision=e.item('episodes/round-1/s006/decision')
        assert decision['error'] and decision['case'] in VAL
        assert [n for n in e.names if n.endswith('/decision.json') and e.item(n[7:-5]).get('error')]==['output/episodes/round-1/s006/decision.json']
        msgs=json.loads(wire)['messages']
        turns=[m for m in msgs if m['role']=='assistant']
        calls=[c['function'] for m in turns for c in m.get('tool_calls',[])]
        sig=[(f['name'],json.dumps(json.loads(f['arguments']),sort_keys=True,separators=(',',':'))) for f in calls]
        assert all(n in ('bash','submit') for n,_ in sig)
        runs=[len(list(g)) for _,g in itertools.groupby(sig)]
        counts=Counter(sig)
        mx=max(runs,default=0)
        total=max(counts.values(),default=0)
        passed=mx>=2 or total>=3
        result=dict(slot='s006',assistant_turns=len(turns),request_turn=len(turns)+1,total_tool_calls=len(sig),trailing_consecutive_identical=runs[-1] if runs else 0,max_consecutive_identical=mx,max_total_identical=total,proceed=passed,model_calls=0,
            signatures=[dict(tool=n,args_sha256_prefix=digest(a.encode())[:12],count=c) for (n,a),c in counts.items()])
        if passed:result.update(MAX_CONSECUTIVE_IDENTICAL_TOOL_CALLS=max(2,min(3,mx-1)),MAX_TOTAL_IDENTICAL_TOOL_CALLS=max(3,min(5,total-1)))
        print({k:v for k,v in result.items() if k!='signatures'})
        print([r for r in result['signatures'] if r['count']>1])
        target=PUBLIC.parent/'phase2c_1b_seed42_r1_v5'
        assert read(target/'v4_s006_repetition_forensics.json')==result
