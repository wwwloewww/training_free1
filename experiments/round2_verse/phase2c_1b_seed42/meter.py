"""Trusted broker. Serialized admission, no automatic retry, measured settlement."""
import sqlite3,threading,time,urllib.parse,urllib.request,contextlib
from contract import *
from phase2b_rev8_resume.budget import Phase2BBudget,BudgetStop
from phase2b_rev8_resume.broker import Phase2BBroker
from phase2b_rev8_resume.codec import ALIASES,MESSAGE_CAPS
from phase2b_rev8_resume.codec_core import validate_wire
from phase2b_rev8_resume.native_streaming import collect_sse
from phase2b_rev8_resume.model_policy import new_qwen_bound
from infra.proxy.request_bounds import request_bound
from rock_api import NoRedirect

CHECK="""SELECT COUNT(CASE WHEN state='pending' THEN 1 END),
 COUNT(CASE WHEN state='unknown' THEN 1 END),
 COUNT(CASE WHEN state='bound_violation' THEN 1 END) FROM events"""

class Ledger(Phase2BBudget):
    def __init__(self,path,restore=False):
        if path.name!=DB or path.is_symlink() or path.exists()!=restore:raise PermissionError('Ledger scope')
        self.lock=threading.RLock()
        self.simulation_only=False
        self.limit,self.subcaps=LIMIT,{NAME:LIMIT}
        self.db=db=sqlite3.connect(path,timeout=30,check_same_thread=False,isolation_level=None)
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA synchronous=FULL')
        policy=json.dumps(AUTH,sort_keys=True)
        if not restore:
            db.executescript("""CREATE TABLE settings(id INTEGER PRIMARY KEY,policy TEXT NOT NULL, stopped INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE events(id TEXT PRIMARY KEY,stage TEXT NOT NULL,role TEXT NOT NULL,model TEXT NOT NULL,
              bound INTEGER NOT NULL,used INTEGER,state TEXT NOT NULL,metadata TEXT NOT NULL);""")
            db.execute('INSERT INTO settings(id,policy) VALUES(1,?)',(policy,))
        assert db.execute('SELECT policy,stopped FROM settings').fetchall()==[(policy,0)]
        assert db.execute(CHECK).fetchone()==(0,0,0)
    def reserve(self,stage,role,model,upper_bound,metadata):
        if stage!=NAME or role not in MODELS or model!=MODELS[role]:raise BudgetStop('Unauthorized')
        with self.lock:
            if any(self.db.execute(CHECK).fetchone()[1:]):raise BudgetStop('Unresolved request')
            return super().reserve(stage,role,model,upper_bound,metadata)
    def snapshot(self,path):
        with self.lock,contextlib.closing(sqlite3.connect(path)) as out:
            assert not any(self.db.execute(CHECK).fetchone())
            self.db.backup(out)
            assert out.execute('pragma integrity_check').fetchone()==('ok',)
    def summary(self):
        x=self.export()
        rows=x['events']
        prompt=cache=0
        roles={}
        for role in MODELS:
            subset=[r for r in rows if r['role']==role]
            roles[role]=dict(calls=len(subset),tokens=sum(r['used'] or 0 for r in subset))
        for r in rows:
            u=r.get('usage',{})
            prompt+=u.get('prompt_tokens',0)
            cache+=(u.get('prompt_tokens_details') or {}).get('cached_tokens',0) or 0
        total=x['confirmed_tokens']
        charged=x['confirmed_plus_retained_reservations']
        return dict(model_api_calls=len(rows),api_tokens=total,remaining=LIMIT-charged,
                    retained=charged-total,unknown_requests=x['unknown_requests'],roles=roles,
                    bound_violations=sum(r['state']=='bound_violation' for r in rows),
                    prompt_tokens=prompt,cached_tokens=cache,cache_rate=cache/prompt if prompt else None,
                    sdk_retries=0,automatic_retries=0)

class Lane:
    def __init__(self,n,interval):
        self.sem=threading.BoundedSemaphore(n)
        self.lock=threading.Lock()
        self.next=0
        self.interval=interval
    def pace(self):
        with self.lock:
            time.sleep(max(0,self.next-time.monotonic()))
            self.next=time.monotonic()+self.interval

class Broker(Phase2BBroker):
    def __init__(self,db,base,key,out,allowed):
        url=urllib.parse.urlsplit(base)
        assert url.scheme=='https' and url.hostname.endswith(('.aliyuncs.com','.aliyun.com')) and not (url.username or url.query or url.fragment)
        self.endpoint=base.rstrip('/')+'/chat/completions'
        self.key=key
        self.budget=db
        self.allowed=allowed
        self.out=out
        out.mkdir(mode=0o700)
        self.bindings=MODELS.copy()
        self.lock=threading.RLock()
        self.real_provider_calls=self.fixture_provider_calls=0
        self.capabilities,self.counts,self.sessions={}, {}, {}
        self.failed=threading.Event()
        self.failures=[]
        self.round=0
        self.local=threading.local()
        self.coach,self.executor=Lane(1,4),Lane(5,1)
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def tag_capability(self,capability,episode):
        if self.role_for(capability)=='executor':
            assert episode and self.local.session.ready
            self.sessions[capability]=self.local.session
    def check(self):
        if self.failed.is_set():raise BudgetStop('Stopped')
        if not self.allowed() or self.round not in (0,1,2,3):raise PermissionError('Gate closed')
    def dispatch(self,capability,body):
        try:
            return self.send(capability,body)
        except Exception as e:
            self.failed.set()
            with self.lock:
                self.failures.append(dict(error=type(e).__name__,http=getattr(e,'code',None),budget_402=isinstance(e,BudgetStop)))
                with self.budget.lock:self.budget.db.execute('UPDATE settings SET stopped=1')
                write(self.out/'failures.json',self.failures)
            raise
    def send(self,cap,body):
        self.check()
        role=self.role_for(cap)
        model=MODELS[role]
        if role!='executor' and not self.round:raise PermissionError('S0 only')
        assert body['model'] in (ALIASES[role],'openai/'+ALIASES[role])
        assert not set(body)-{'messages','model','temperature','enable_thinking','max_tokens','tools','tool_choice'}
        assert body['temperature']==0 and body['enable_thinking'] is True
        assert type(body['max_tokens'])==int and 0<body['max_tokens']<=32768
        messages=body['messages']
        assert 1<=len(messages)<=MESSAGE_CAPS[role]
        tools=body.get('tools',[])
        validate_wire(messages,tools,body.get('tool_choice','auto'))
        names={t['function']['name'] for t in tools}
        assert 'store_diff' not in names
        if role=='executor':
            assert (not names or {'bash','submit'}<=names) and self.sessions[cap].ready
        native=dict(body,model=model,stream=True,stream_options={'include_usage':True})
        raw=json.dumps(native,ensure_ascii=True).encode()
        if len(raw)+4096+1024*len(messages)>983616:raise ValueError('Wire cap')
        bound=new_qwen_bound(native) if role=='executor' else request_bound(native,model,dict(reservation_mode='qwen_text_wire_upper',reservation_tokens=300000))
        lane=self.executor if role=='executor' else self.coach
        with lane.sem:
            lane.pace()
            with self.lock:
                self.check()
                if self.counts[cap]>=self.capabilities[cap][1]:raise PermissionError('Role turn cap')
                rid=self.budget.reserve(NAME,role,model,bound,dict(round=self.round,wire_sha256=digest(raw),sdk_retries=0,automatic_retries=0))
                self.counts[cap]+=1
                self.real_provider_calls+=1
                if role=='executor':self.sessions[cap].model_calls+=1
            try:
                (self.out/(rid+'.json')).write_bytes(raw)
                req=urllib.request.Request(self.endpoint,raw,{'Authorization':'Bearer '+self.key,'Content-Type':'application/json','Connection':'close'})
                start=time.monotonic()
                with self.opener.open(req,timeout=600) as response,(self.out/(rid+'.sse')).open('xb') as f:
                    def capture():
                        for line in response:
                            f.write(line)
                            yield line
                    result=collect_sse(capture(),started=start,max_seconds=3300)
                self.budget.settle(rid,result['usage'])
                if result.get('model')!=model:raise PermissionError('Response model mismatch')
                return result
            except BaseException as e:
                self.failed.set()
                with self.budget.lock:
                    if self.budget.db.execute('SELECT state FROM events WHERE id=?',(rid,)).fetchone()==('pending',):
                        self.budget.unknown(rid,type(e).__name__)
                raise
            finally:
                with self.lock:
                    write(self.out/'usage.json',self.budget.summary())
