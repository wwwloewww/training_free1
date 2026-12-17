"""Reparse the failed event locally. Never export user content or model reasoning."""
from .collect import *
from ..phase2b_rev8_resume.native_streaming import IncompleteStream

def check():
    import oss2
    gate()
    assert not list(oss2.ObjectIterator(store(),prefix=SCOPE+'checkpoints/'))
    raw,_=worker()
    with tarfile.open(fileobj=io.BytesIO(raw)) as t,tempfile.TemporaryDirectory(dir=WORK) as tmp:
        e=Evidence(t)
        path=Path(tmp)/DB
        path.write_bytes(e.data(DB))
        with contextlib.closing(sqlite3.connect('file:'+str(path)+'?immutable=1',uri=True)) as db:
            (rid,metadata),=db.execute("select id,metadata from events where state='unknown'").fetchall()
        m=json.loads(metadata)
        stream=e.data('provider/'+rid+'.sse')
        req=e.item('provider/'+rid)
        assert req['thinking_budget']==16384 and req['max_tokens']==4096
        try:collect_sse(io.BytesIO(stream))
        except IncompleteStream as error:stats=error.transport
        else:raise AssertionError
        assert stats['failure_reason'] in ('Provider returned an error in SSE','Missing exact final usage or completion marker')
        status=Counter()
        for n in e.names:
            if n.endswith('/actor_result.json'):
                actor=e.item(n[7:-5])
                if actor['status']=='stopped':status[(actor['identity']['role'],actor['broker_HTTP_status'])]+=1
        assert status=={('optimizer',402):1,('executor',503):1}
        result=dict(stats,local_executor_http=503,local_optimizer_http=402,
                    seconds_to_unknown=round(m['unknown_unix']-m['reserved_unix'],4),
                    stream_sha256=digest(stream),model_calls_in_audit=0)
        for line in stream.splitlines():
            if not line.startswith(b'data:'):continue
            err=json.loads(line[5:]).get('error')
            if not err:continue
            message=err.get('message','')
            message=re.sub(r'(?i)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b|[a-zA-Z0-9_-]{25,}', '[redacted]',message)
            result['error_message_sha256']=digest(err['message'].encode())
            result['mentions']=[s for s in ('thinking_budget','max_tokens','range','context','input','content','invalid','length','limit','repetit','tool','parameter','token','sensitive','reasoning','too long','output','problem','format','function','timeout','policy','guard','safety') if s in message.lower()]
            result['diagnostic_terms']=re.findall(r'(?i)\b(?:tool|calls?|model|generated|is|was|has|been|detected|detector|repetitive|repetition|repeated|repeating|loop|in|the|of|to|due|error|and|stop|stopped|generation|response|output|arguments|excessive|content|request|please|try|again|tokens|highly|failed|aborted|a|too|many|calling|with|invalid|parameter|during|for|unexpected|patterns?|from|your|function|continuous|infinite|interrupted|terminated|while|may|be|or|adjust|parameters|avoid|adjusting|because|producing|caused|by|deterministic|temperature|sampling|increase|reduce|settings|stream|completion|redundant|results?|reasoning|text|limit|it|maximum|length|exceeded|argument|change|prompt|retry)\b',message)[:70]
            if (re.fullmatch(r'''[a-zA-Z0-9 .,()\[\]'":=<>!+%/_-]{1,175}''',message)
                and not re.search(r'[\w-]{25,}|sk-|bearer|authorization|prompt|messages|api.key|secret|password|://|LTAI|t-[a-f0-9]{16}',message,re.I)
                and not any(message in str(row) for row in req['messages'])):
                result['error_message']=message
        if 'diagnostic_terms' in result:result['diagnostic_terms']=' '.join(result['diagnostic_terms'])[:175]
        public_value_safe(result)
        write(PUBLIC/'stream_stop.json',result)
        print(result)

def public_value_safe(result):
    from .delivery import public_value
    public_value(result)

if __name__=='__main__':check()
