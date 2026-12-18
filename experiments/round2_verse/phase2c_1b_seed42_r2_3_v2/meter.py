"""Trusted broker. Serialized admission, no automatic retry, measured settlement."""
import re,sqlite3,threading,time,urllib.parse,urllib.request,contextlib
from contract import *
from phase2b_rev8_resume.budget import Phase2BBudget,BudgetStop
from phase2b_rev8_resume.broker import Phase2BBroker
from phase2b_rev8_resume.codec import ALIASES,MESSAGE_CAPS
from loop_guard import check_messages
from phase2b_rev8_resume.codec_core import validate_wire
from phase2b_rev8_resume.native_streaming import collect_sse
from rock_api import NoRedirect

CHECK="""SELECT COUNT(CASE WHEN state='pending' THEN 1 END),
 COUNT(CASE WHEN state='unknown' THEN 1 END),
 COUNT(CASE WHEN state='bound_violation' THEN 1 END) FROM events"""

def input_upper(raw,messages):
    return (len(raw)+1)//2+2048+64*len(messages)

def reservation(role,native,raw):
    upper=input_upper(raw,native['messages'])
    if upper>983616:raise ValueError('Wire cap')
    if role not in MODELS or MODELS[role]!=native['model']:raise PermissionError('Unbound role')
    return max(300000,upper+(262144 if role=='executor' else 0)+native['max_tokens']+10)

def rejection(body,secret):
    """Retain only short provider diagnostics, never raw request echoes."""
    try:
        doc=json.loads(body)
        msg=doc.get('error',doc)['message']
    except (ValueError,KeyError,AttributeError,TypeError):
        return 'unrecognized error'
    if not isinstance(msg,str) or secret in msg:return 'redacted'
    msg=re.sub(r'[\r\n]+',' ',msg).strip()
    if not re.fullmatch(r"""[\w .,()[\]'":=<>!+%/-]{1,175}""",msg):return 'redacted'
    if re.search(r'[\w-]{25,}|sk-|bearer|authorization|prompt|messages|api.key|reply\s+only|password|secret|://|LTAI|t-[a-f0-9]{16}',msg,re.I):
        return 'redacted'
    return msg

class Ledger(Phase2BBudget):
    def __init__(self,path,restore=False):
        if path.name!=DB or path.is_symlink() or path.exists()!=restore:raise PermissionError('Ledger scope')
        self.lock=threading.RLock()
        self.simulation_only=False
        self.limit,self.subcaps=LIMIT,{NAME:LIMIT,'stage0':MICRO}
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
        if stage=='stage0':
            if role!='provider_probe' or model!=MODELS['executor'] or upper_bound!=MICRO:raise BudgetStop('Preflight scope')
            with self.lock:
                events=self.export()['events']
                if events:raise BudgetStop('Single executor probe before R2')
                return super().reserve(stage,role,model,upper_bound,metadata)
        if type(metadata.get('round')) is not int or metadata['round'] not in ROUNDS_ALLOWED:raise BudgetStop('Round scope')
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
        for role in (*MODELS,'provider_probe'):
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
        self.round=2
        self.local=threading.local()
        self.coach,self.executor=Lane(1,4),Lane(5,1)
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def tag_capability(self,capability,episode):
        if self.role_for(capability)=='executor':
            assert episode and self.local.session.ready
            self.sessions[capability]=self.local.session
    def check(self):
        if self.failed.is_set():raise BudgetStop('Stopped')
        if not self.allowed() or type(self.round) is not int or self.round not in ROUNDS_ALLOWED:raise PermissionError('Gate closed')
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
        if role=='executor':check_messages(messages)
        names={t['function']['name'] for t in tools}
        assert 'store_diff' not in names
        if role=='executor':
            assert (not names or {'bash','submit'}<=names) and self.sessions[cap].ready
        native=dict(body,model=model,stream=True,stream_options={'include_usage':True})
        if role=='executor':native['thinking_budget']=THINK
        raw=json.dumps(native,ensure_ascii=True).encode()
        bound=reservation(role,native,raw)
        lane=self.executor if role=='executor' else self.coach
        with lane.sem:
            lane.pace()
            with self.lock:
                self.check()
                if self.counts[cap]>=self.capabilities[cap][1]:raise PermissionError('Role turn cap')
                rid=self.budget.reserve(NAME,role,model,bound,dict(round=self.round,input_upper=input_upper(raw,messages),thinking_budget=native.get('thinking_budget'),wire_sha256=digest(raw),sdk_retries=0,automatic_retries=0))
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
                    result=collect_sse(capture(),started=start,max_seconds=SSE_SECONDS)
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

    def preflight(self,path):
        assert not path.exists() and not self.budget.export()['events']
        doc=dict(passed=False,cap=MICRO,thinking_budget=THINK,rows=[])
        try:
            model=MODELS['executor']
            native=dict(model=model,temperature=0,enable_thinking=True,thinking_budget=THINK,
                        stream=True,stream_options=dict(include_usage=True),max_tokens=4096,
                        messages=[dict(role='user',content='Reply only OK.')])
            raw=json.dumps(native,ensure_ascii=True).encode()
            assert len(raw)+THINK+4096+4096<=MICRO
            row=dict(model=model,max_tokens=4096,http=None,wire_sha256=digest(raw),thinking_budget=THINK)
            doc['rows'].append(row)
            rid=self.budget.reserve('stage0','provider_probe',model,MICRO,dict(round=0,thinking_budget=THINK,
                sdk_retries=0,automatic_retries=0,wire_sha256=digest(raw)))
            (self.out/(rid+'.json')).write_bytes(raw)
            req=urllib.request.Request(self.endpoint,raw,{'Authorization':'Bearer '+self.key,
                                      'Content-Type':'application/json','Connection':'close'})
            try:
                start=time.monotonic()
                with self.opener.open(req,timeout=120) as response,(self.out/(rid+'.sse')).open('xb') as f:
                    row['http']=response.status
                    assert response.status==200
                    def capture():
                        for line in response:
                            f.write(line)
                            yield line
                    result=collect_sse(capture(),started=start,max_seconds=SSE_SECONDS)
                u=result['usage']
                self.budget.settle(rid,u)
                row.update(tokens=u['total_tokens'],model_matches=result['model']==model,
                           finish_reason=result['choices'][0]['finish_reason'])
                assert row['model_matches'] and row['finish_reason']=='stop' and min(u['prompt_tokens'],u['completion_tokens'])>0
            except Exception as exc:
                self.failed.set()
                row.update(error_type=type(exc).__name__,http=getattr(exc,'code',row['http']))
                if isinstance(exc,urllib.error.HTTPError):
                    try:body=exc.read(32768)
                    except OSError:body=b''
                    row.update(error_message=rejection(body,self.key),body_sha256=digest(body),mentions_thinking_budget=b'thinking_budget' in body)
                if self.budget.export()['events'][-1]['state']=='pending':
                    self.budget.unknown(rid,type(exc).__name__)
                self.budget.db.execute('UPDATE settings SET stopped=1')
                raise
            finally:
                write(self.out/'usage.json',self.budget.summary())
            doc['passed']=True
            return doc
        finally:
            summary=self.budget.summary()
            doc.update(confirmed=summary['api_tokens'],retained=summary['retained'])
            write(path,doc)
