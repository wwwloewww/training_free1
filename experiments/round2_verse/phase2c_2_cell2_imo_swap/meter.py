"""One fresh SQLite ledger. No retries, no persistent provider credentials."""
from pins import *
import contextlib,sqlite3,threading,time,urllib.request,urllib.parse
from phase2b_rev8_resume.budget import Phase2BBudget,BudgetStop
from phase2b_rev8_resume.broker import Phase2BBroker
from phase2b_rev8_resume.codec import ALIASES,MESSAGE_CAPS
from phase2b_rev8_resume.codec_core import validate_wire
from phase2b_rev8_resume.native_streaming import collect_sse
from cloud_ack import NoRedirect
MODELS={'executor':'qwen3.7-plus-2026-05-26','optimizer':'qwen4-max'}
SSE_SECONDS=1200

def totals(rows):
    counts={}
    for role in ('executor','optimizer','outer_meta'):
        group=[r for r in rows if r['role']==role]
        u=[r['usage'] for r in group if 'usage' in r]
        prompt=sum(v['prompt_tokens'] for v in u)
        cache=sum((v.get('prompt_tokens_details') or {}).get('cached_tokens',0) or 0 for v in u)
        counts[role]=dict(calls=len(group),tokens=sum(r['used'] or 0 for r in group),prompt=prompt,cached=cache,cache_rate=cache/prompt if prompt else None)
    return counts

class Ledger(Phase2BBudget):
    def __init__(self,path):
        assert not path.exists()
        self.lock=threading.RLock()
        self.limit,self.subcaps,self.simulation_only=TOTAL-OLD_G0,CAPS,False
        self.db=db=sqlite3.connect(str(path),timeout=30,check_same_thread=False,isolation_level=None)
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=FULL')
        db.executescript("""CREATE TABLE settings(id INTEGER PRIMARY KEY,policy TEXT NOT NULL, stopped INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE events(id TEXT PRIMARY KEY,stage TEXT NOT NULL,role TEXT NOT NULL,model TEXT NOT NULL,
              bound INTEGER NOT NULL,used INTEGER,state TEXT NOT NULL,metadata TEXT NOT NULL);""")
        db.execute('INSERT INTO settings(id,policy) VALUES(1,?)',(json.dumps(AUTH,sort_keys=True),))
    def reserve(self,stage,role,model,upper_bound,metadata):
        with self.lock:
            if self.journal and stage not in ARM:raise BudgetStop()
            if model!=MODELS.get(role) or (stage=='S0' and role!='executor'):raise PermissionError()
            if self.db.execute("select count(*) from events where state not in ('settled','pending')").fetchone()[0]:raise BudgetStop()
            if stage=='micro' and self.db.execute("select count(*) from events where stage=? and role=?",(stage,role)).fetchone()[0]:raise BudgetStop()
            rid=super().reserve(stage,role,model,upper_bound,metadata)
            self.persist()
            return rid
    journal=None
    def persist(self):
        if self.journal:
            try:self.journal.publish()
            except BaseException:
                self.db.execute('UPDATE settings SET stopped=1')
                raise
    def settle(self,rid,usage):
        with self.lock:
            super().settle(rid,usage)
            self.persist()
    def unknown(self,rid,reason_type):
        with self.lock:
            super().unknown(rid,reason_type)
            self.persist()
    def snapshot(self,p):
        with self.lock,contextlib.closing(sqlite3.connect(str(p))) as db:
            self.db.backup(db)
            assert db.execute('pragma integrity_check').fetchone()==('ok',)
    def summary(self):
        x=self.export();rows=x.pop('events')
        x.update(original_total=TOTAL,prior_g0_charge=OLD_G0,unverified_reserve=OLD_G0-OBSERVED_G0,
            original_budget_charged=OLD_G0+x['confirmed_plus_retained_reservations'],api_tokens=x['confirmed_tokens'],model_api_calls=len(rows),roles=totals(rows),
            substage_tokens={k:sum(r['used'] or 0 for r in rows if r['stage']==k) for k in CAPS},
            sdk_retries=0,automatic_retries=0,grader_llm_calls=0,bound_violations=sum(r['state']=='bound_violation' for r in rows))
        return x

def native_wire(role,body):
    assert body['model'] in (ALIASES[role],'openai/'+ALIASES[role])
    assert not set(body)-{'messages','model','temperature','enable_thinking','max_tokens','tools','tool_choice'}
    assert body['temperature']==0 and body['enable_thinking'] is True and 0<body['max_tokens']<=32768
    ms=body['messages'];tools=body.get('tools',[])
    assert 1<=len(ms)<=MESSAGE_CAPS[role]
    validate_wire(ms,tools,body.get('tool_choice','auto'))
    if role=='executor':assert not tools and len(ms)==2
    doc=dict(body,model=MODELS[role],stream=True,stream_options={'include_usage':True})
    if role=='executor':doc['thinking_budget']=16384
    return doc

class Proxy(Phase2BBroker):
    def __init__(self,out,key,base,db):
        url=urllib.parse.urlsplit(base)
        assert url.scheme=='https' and url.hostname.endswith('.aliyuncs.com') and not (url.username or url.query or url.fragment)
        self.endpoint=base.rstrip('/')+'/chat/completions'
        self.budget=db;self.key=key;self.out=out;out.mkdir()
        self.bindings=MODELS.copy()
        self.capabilities={};self.counts={};self.lock=threading.RLock()
        self.failed=threading.Event();self.stage='micro';self.generation=0
        self.failures=[];self.next_at=0
    def stop(self,e):
        self.failed.set()
        with self.lock,self.budget.lock:
            self.budget.db.execute('UPDATE settings SET stopped=1')
            if self.budget.journal:self.budget.journal.failure(e)
            self.failures.append(dict(error=type(e).__name__,http=getattr(e,'code',None)))
            write(self.out/'failures.json',self.failures)
    def guard(self):
        if self.failed.is_set():raise BudgetStop('stopped')
    def dispatch(self,capability,body):
        try:
            role=self.role_for(capability)
            with self.lock:
                if self.counts[capability]>=self.capabilities[capability][1]:raise PermissionError()
                self.counts[capability]+=1
            return self.send(role,native_wire(role,body))
        except BaseException as e:
            self.stop(e);raise
    def send(self,role,doc):
        micro=self.stage=='micro'
        raw=json.dumps(doc,ensure_ascii=True).encode()
        upper=(len(raw)+1)//2+2048+64*len(doc['messages'])
        assert upper<=983616
        bound=25000 if micro else max(300000,upper+(262144 if role=='executor' else 0)+doc['max_tokens']+10)
        if micro:assert upper+doc['max_tokens']+doc.get('thinking_budget',0)<bound
        # Drain pending reservations rather than tripping a false fuse at high concurrency.
        with self.lock:
            while True:
                self.guard()
                with self.budget.lock:
                    used,pending=self.budget.db.execute("SELECT COALESCE(SUM(used),0),COALESCE(SUM(CASE WHEN state='pending' THEN bound ELSE 0 END),0) FROM events WHERE stage=?",(self.stage,)).fetchone()
                if not pending or used+pending+bound<=self.budget.subcaps[self.stage]:break
                time.sleep(.2)
            time.sleep(max(0,self.next_at-time.monotonic()))
            self.guard()
            self.next_at=time.monotonic()+(1 if role=='executor' else 4)
            rid=self.budget.reserve(self.stage,role,doc['model'],bound,dict(generation=self.generation,input_upper=upper,wire_sha256=sha(raw),thinking_budget=doc.get('thinking_budget')))
        try:
            (self.out/(rid+'.json')).write_bytes(raw)
            req=urllib.request.Request(self.endpoint,raw,{'Authorization':'Bearer '+self.key,'Content-Type':'application/json','Connection':'close'})
            op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
            limit=300 if role=='executor' else SSE_SECONDS
            self.guard()
            start=time.monotonic()
            with op.open(req,timeout=limit) as r,(self.out/(rid+'.sse')).open('xb') as f:
                assert r.status==200
                def lines():
                    for line in r:
                        f.write(line);yield line
                answer=collect_sse(lines(),started=start,max_seconds=min(limit,SSE_SECONDS))
            self.budget.settle(rid,answer['usage'])
            assert answer['model']==doc['model'] and time.monotonic()-start<=limit
            if role=='optimizer' and not micro:assert sha(doc['messages'][0]['content'].encode())==self.wired
            return answer
        except BaseException as e:
            self.stop(e)
            with self.budget.lock:
                if self.budget.db.execute('select state from events where id=?',(rid,)).fetchone()==('pending',):self.budget.unknown(rid,type(e).__name__)
            raise
        finally:
            with self.lock:write(self.out/'usage.json',self.budget.summary())
    def micro(self):
        rows=[]
        for role in MODELS:
            doc=native_wire(role,dict(model=ALIASES[role],temperature=0,enable_thinking=True,max_tokens=4096,
                messages=[dict(role='system',content='Be concise.'),dict(role='user',content='Reply only OK.')]))
            v=self.send(role,doc)
            rows.append(dict(model=v['model'],http=200,finish_reason=v['choices'][0]['finish_reason'],tokens=v['usage']['total_tokens'],thinking_budget_sent='thinking_budget' in doc))
            write(self.out/'micro.json',rows)
            assert rows[-1]['finish_reason']=='stop' and rows[-1]['tokens']>0
        return rows
