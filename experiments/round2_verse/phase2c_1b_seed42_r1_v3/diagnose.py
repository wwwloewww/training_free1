"""Offline reconstruction using verified optimizer messages and train-only tool returns."""
from .collect import *
from unittest.mock import Mock

def diagnose():
    gate()
    raw,_=worker()
    import oss2
    assert not list(oss2.ObjectIterator(store(),prefix=SCOPE+'checkpoints/'))
    sys.path[:0]=[str(BUNDLE),str(BUNDLE/'patched')]
    from phase2b_rev8_resume.codec import decode,encode,ALIASES
    from meter import Broker
    with tempfile.TemporaryDirectory(dir=WORK) as td,tarfile.open(fileobj=io.BytesIO(raw)) as t:
        e=Evidence(t)
        folder,=[n[7:-len('roles.private.json')] for n in e.names if n.endswith('/roles.private.json')]
        actor=folder+'actors/0001-optimizer/'
        result=e.item(actor+'output/actor_result')
        assert result['broker_HTTP_status']==400 and result['error_type']=='TransportHardStop'
        assert e.item('provider/failures')==[dict(error='ValueError',http=None,budget_402=False)]
        tools=e.item(actor+'inputs/episode')['tools']
        db=Path(td)/DB
        db.write_bytes(e.data(DB))
        with contextlib.closing(sqlite3.connect('file:'+str(db)+'?immutable=1',uri=True)) as conn:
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
        broker=Broker(Mock(), 'https://fixture.aliyuncs.com/v1','dummy',Path(td)/'offline',lambda:True)
        broker.opener=Mock()
        body=dict(seventh,model=ALIASES['optimizer'])
        del body['stream'],body['stream_options']
        try:broker.send(broker.issue('optimizer'),body)
        except ValueError as exc:assert str(exc)=='Wire cap'
        else:raise AssertionError('Expected pre-reservation wire cap')
        assert not broker.opener.open.called and not broker.budget.reserve.called
        overhead=4096+1024*len(seventh['messages'])
        proof=dict(last_settled_turn=6,last_payload_bytes=len(json.dumps(sixth).encode()),last_reconstruction_exact=True,
            reconstructed_turn=7,reconstructed_bytes=len(payload),framing_bytes=overhead,
            guarded_bytes=len(payload)+overhead,limit_bytes=983616,local_http=400,local_reason='Wire cap',
            model_calls_in_replay=0,reservations_in_replay=0)
        write(PUBLIC/'optimizer_stop.json',proof)
        print(proof)
if __name__=='__main__':diagnose()
