"""Offline reconstruction using verified optimizer messages and train-only tool returns."""
from .collect import *
import statistics

def calibrate():
    scope()
    from ..phase2c_1b_seed42_r1_v3.contract import DB as v3db
    proof=read(PUBLIC.parent/V3/'delivery_archive.json')
    assert proof['sha256']==PRIOR_R1_V3_DELIVERY
    _,archive=full_read(dict(proof,key=PREFIX+proof['object_suffix']),True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as delivery:
        raw=delivery.extractfile('worker/results.tar.gz').read()
    assert digest(raw)==proof['worker_sha256']
    sys.path[:0]=[str(LOCAL),str(SNAP),str(SNAP/'patched'),str(LOCAL.parent/'phase2c_1')]
    from phase2b_rev8_resume.codec import decode,encode,ALIASES
    from meter import input_upper,reservation
    with tempfile.TemporaryDirectory(dir=WORK) as td,tarfile.open(fileobj=io.BytesIO(raw)) as t:
        e=Evidence(t)
        folder,=[n[7:-len('roles.private.json')] for n in e.names if n.endswith('/roles.private.json')]
        actor=folder+'actors/0001-optimizer/'
        result=e.item(actor+'output/actor_result')
        assert result['broker_HTTP_status']==400 and result['error_type']=='TransportHardStop'
        assert e.item('provider/failures')==[dict(error='ValueError',http=None,budget_402=False)]
        tools=e.item(actor+'inputs/episode')['tools']
        db=Path(td)/DB
        db.write_bytes(e.data(v3db))
        with contextlib.closing(sqlite3.connect('file:'+str(db)+'?immutable=1',uri=True)) as conn:
            assert conn.execute('pragma integrity_check').fetchone()==('ok',)
            stats=[]
            for rid,role,model,state,meta in conn.execute('select id,role,model,state,metadata from events order by rowid'):
                m=json.loads(meta)
                wire=e.data('provider/'+rid+'.json')
                native=json.loads(wire)
                assert digest(wire)==m['wire_sha256'] and wire==json.dumps(native,ensure_ascii=True).encode()
                response=collect_sse(io.BytesIO(e.data('provider/'+rid+'.sse')))
                assert response['model']==model==native['model']==MODELS.get(role,MODELS['executor'])
                assert state=='settled' and response['usage']==m['usage']
                prompt=m['usage']['prompt_tokens']
                estimate=input_upper(wire,native['messages'])
                stats.append(dict(role=role,wire_sha256=digest(wire),wire_bytes=len(wire),message_count=len(native['messages']),
                                  prompt_tokens=prompt,input_upper=estimate,ratio=estimate/prompt))
            ids=[r[0] for r in conn.execute("select id from events where role='optimizer' and state='settled' order by rowid")]
        assert len(ids)==6
        def rebuild(rid,indices):
            native=e.item('provider/'+rid)
            assert 'thinking_budget' not in native
            response=decode(collect_sse(io.BytesIO(e.data('provider/'+rid+'.sse'))),tools)
            message=dict(role='assistant',content=response['content'])
            if 'reasoning_content' in response:message['reasoning_content']=response['reasoning_content']
            calls=[c for c in message['content'] if c['type']=='tool_use']
            assert len(calls)==len(indices)
            blocks=[]
            for c,i in zip(calls,indices):
                assert c['name'] in ('training_replay','training_fix_probe')
                decision=e.item(f'episodes/round-1/s{i-2:03d}/decision')
                assert decision['case']==c['input']['task_id'] and decision['case'] in TRAIN
                answer=e.item(folder+f'actors/{i:04d}-executor/output/actor_result')
                assert digest(answer['patch'].encode())==e.item(f'episodes/round-1/s{i-2:03d}/s{i-2:03d}.receipt')['patch_sha256']
                value=dict(completed=True,agent_trace=answer['transcript'],agent_patch=answer['patch'])
                blocks.append(dict(type='tool_result',tool_use_id=c['id'],content=json.dumps(value),is_error=False))
            suffix=encode('optimizer',ALIASES['optimizer'],dict(messages=[dict(role='user',content=''),message,dict(role='user',content=blocks)],tools=tools))
            native['messages'].extend(suffix['messages'][2:])
            return native
        sixth=rebuild(ids[4],[2])
        assert json.dumps(sixth).encode()==e.data('provider/'+ids[5]+'.json')
        seventh=rebuild(ids[5],[3,4])
        payload=json.dumps(seventh).encode()
        counts=dict(Counter(r['role'] for r in stats))
        assert len(stats)==150 and counts==dict(optimizer=6,executor=143,provider_probe=1)
        ratios=[r['ratio'] for r in stats]
        upper=input_upper(payload,seventh['messages'])
        assert len(payload)==1171930 and upper==589549 and reservation('optimizer',seventh,payload)>upper
        summary=dict(source_sha256=PRIOR_R1_V3_DELIVERY,requests=len(stats),roles=counts,model_calls=0,
            min_ratio=min(ratios),median_ratio=statistics.median(ratios),max_ratio=max(ratios),
            under_estimates=sum(v<1 for v in ratios),formula='(bytes+1)//2+2048+64*messages',
            turn6_exact=True,turn7_bytes=len(payload),turn7_messages=len(seventh['messages']),
            turn7_upper=upper,turn7_allowed=upper<=983616)
        print(summary)
        assert min(ratios)>1 and not summary['under_estimates']
        write(PUBLIC/'qwen_wire_calibration.json',dict(summary,measurements=stats))

if __name__=='__main__':calibrate()
