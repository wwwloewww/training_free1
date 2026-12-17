"""All network connections and credential lookups are forbidden in this suite."""
import ctypes
import os
import shutil
import socket
import sqlite3
import re
import threading
from types import SimpleNamespace
from unittest.mock import Mock,patch
import pytest
if __package__:
    from . import engine, gates, rock_api, envelopes, durable
    from .policy import *
else:
    import engine, gates, rock_api, envelopes, durable
    from policy import *
Adaptive, resume = engine.Adaptive, engine.resume

ROOT=Path(__file__).parent
HEAD='a'*40
ZERO_CAPS=''.join('Cap'+k+': 0000000000000000\n' for k in ('Inh','Prm','Eff','Bnd','Amb'))


@pytest.fixture(autouse=True)
def sealed(monkeypatch):
    def blocked(*args,**kwargs):
        raise AssertionError('Forbidden live dependency')
    monkeypatch.setattr(socket.socket,'connect',blocked)
    monkeypatch.setattr(engine.subprocess,'Popen',blocked)
    original=Path.open
    def checked(p,*args,**kwargs):
        if p.name=='bailian.json':
            blocked()
        return original(p,*args,**kwargs)
    monkeypatch.setattr(Path,'open',checked)
    env_get=type(os.environ).__getitem__
    def safe(self,key):
        if key=='DASHSCOPE_API_KEY':
            blocked()
        return env_get(self,key)
    monkeypatch.setattr(type(os.environ),'__getitem__',safe)


class Store:
    def __init__(self):
        self.data={}
    def get(self,k):
        return self.data.get(k)
    def put(self,k,v):
        assert self.data.setdefault(k,v)==v
        return digest(v)


class Roles:
    offline=True
    def __init__(self,root):
        self.root=root
        self.calls=[]
        self.n=0
        self.lock=threading.Lock()
    def initialize(self,db):
        db.execute('create table events(role,state)')
    def invoke(self,role,model,timeout,db,protocol,**kw):
        assert model==('qwen3.7-plus-2026-05-26' if role=='executor' else 'qwen4-max')
        assert timeout=={'optimizer':14400,'outer_meta':3600,'executor':3300}[role]
        assert protocol==dict(arm='I0_aware_verse',seed_wisdom=False,temperature=0,enable_thinking=True,
                              automatic_retries=0,sdk_retries=0,store_diff=False,fallback=False)
        with self.lock:
            db.execute("insert into events values (?, 'settled')",(role,))
            self.calls.append(role)
        if role=='executor':
            return dict(patch=kw['case'])
        self.n=kw['number']
        if role=='optimizer':
            (kw['h']/'h.txt').write_text(str(self.n))
        else:
            (kw['g']/'notes.md').write_text('train_alpha '+str(self.n))
        return dict(turns=1)
    def grader(self,case,scheduler):
        folder=self.root/f'{self.n}-{case}'
        folder.mkdir()
        return session(),dict(base_commit=HEAD,FAIL_TO_PASS=['x'],PASS_TO_PASS=[],test_patch='tests'),judge(self.n%2==1),folder


def session():
    s=Mock(head=HEAD,actual=HEAD,image='fixture',scrub_git=False,purpose={})
    out=b'>>>>> Start Test Output\n1 passed\n>>>>> End Test Output'
    s.official_grade.return_value=out.decode()+'\n'
    s.receipts=[dict(stdout_bytes=len(out),stdout_sha256=digest(out),stderr_bytes=0,stderr_sha256=digest(b''),exit_code=0)]
    return s


def judge(verdict):
    j=Mock()
    j._resolved_from_log.return_value=verdict
    j._build_eval_script.return_value='fixture'
    return j


def setup_seed(p):
    h,g=p/'h',p/'g'
    h.mkdir()
    g.mkdir()
    (g/'notes.md').write_text('base')
    split=dict(seeds={'42':['train_alpha','train_b','train_c','train_d','train_e']},validation=['val_'+x for x in 'ijklm'],final_validation=['final_'+x for x in 'ABCDEFGHIJKL'])
    return dict(seed=42,split=split,h0=h,g0=g,score=0,roles=Roles(p),remote=Store(),rock_capacity=6,min_start_interval=.8)


def test_resume_new_host_after_every_round(tmp_path):
    cfg=setup_seed(tmp_path)
    remote=cfg['remote']
    for stop in range(1,7):
        def write(k,b):
            h=Store.put(remote,k,b)
            if k==f'seed-42/round-{stop}/atomic.json':
                raise OSError('interrupted after object commit')
            return h
        with patch.object(remote,'put',write),pytest.raises(OSError):
            resume(tmp_path/f'job-{stop}',**cfg)
        assert len(cfg['roles'].calls)==7*stop
    restored=resume(tmp_path/'empty',**cfg)
    assert len(restored)==6 and len(cfg['roles'].calls)==42
    assert [r['admitted'] for r in restored]==[True,False,False,False,False,False]
    for i,r in enumerate(restored,1):
        assert not r['security_issues'] and r['contamination']['distinct_training_ids']==1
        assert 0<r['contamination']['b_literal_byte_fraction']<1
        assert remote.get(f'seed-42/round-{i}/ledger.sqlite') and remote.get(f'seed-42/round-{i}/checkpoint.json')
    with sqlite3.connect(tmp_path/'empty/ledger.sqlite') as db:
        assert db.execute('select count(*) from events').fetchone()==(42,)


def test_gap_fails_closed(tmp_path):
    cfg=setup_seed(tmp_path)
    resume(tmp_path/'job',**cfg)
    del cfg['remote'].data['seed-42/round-3/atomic.json']
    with pytest.raises(PermissionError):
        resume(tmp_path/'job2',**cfg)
    assert len(cfg['roles'].calls)==42


def test_tampered_ledger(tmp_path):
    cfg=setup_seed(tmp_path)
    resume(tmp_path/'job',**cfg)
    cfg['remote'].data['seed-42/round-3/ledger.sqlite']=b'corrupt'
    with pytest.raises(AssertionError):
        resume(tmp_path/'job2',**cfg)


def test_hard_audit(tmp_path):
    cfg=setup_seed(tmp_path)
    (cfg['g0']/'notes.md').write_text('reference_secret')
    with pytest.raises(PermissionError):
        resume(tmp_path/'job',banned_answers=['train_alpha'],**cfg)
    assert not cfg['remote'].get('seed-42/round-1/atomic.json')


def test_no_live_roles(tmp_path):
    cfg=setup_seed(tmp_path)
    cfg['roles'].offline=False
    with pytest.raises(PermissionError):
        resume(tmp_path/'job',**cfg)


def test_zero():
    p=ROOT/'authorization.json' if not __package__ else ROOT.parents[2]/'results/round2_verse'/NAME/'authorization.json'
    verify(read(p))
    assert envelopes.NAMES==('rock',) and len(CLOSED)==4 and not any(CLOSED.values())
    for flag in CLOSED:
        with pytest.raises(PermissionError):
            verify(dict(AUTH,authorizations=dict(CLOSED,**{flag:True})))
    with pytest.raises(PermissionError):
        verify(dict(AUTH,hard_token_budget=1))
    assert not any('PROXY' in k.upper() for k in clean_env())


def test_role_limits():
    assert WALL==dict(optimizer=14400,outer_meta=3600,validation_aggregate=10800,executor_swe=3300)
    assert PIP_ENV=='PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/,PIP_DEFAULT_TIMEOUT=90,PIP_RETRIES=10,PIP_DISABLE_PIP_VERSION_CHECK=1'


def test_conf(tmp_path):
    assert os.umask(0o077)==0o077
    if __package__:
        from .control import bundle
        p=tmp_path/'package'
        bundle(p)
    else:
        p=ROOT
    assert (p/'containers-stage1a.conf').stat().st_mode&0o777==0o644


def test_sqlite326():
    sqlite326_check(engine.SQL)


def test_unsettled_ledger():
    with sqlite3.connect(':memory:') as db:
        db.execute('create table events(state)')
        for state in ('unknown','pending','bound_violation'):
            db.execute('delete from events')
            db.execute('insert into events values (?)',(state,))
            with pytest.raises(PermissionError):
                engine.check_db(db)


def test_adaptive_drain():
    now=[0.]
    s=Adaptive(16,.8,lambda:now[0],lambda t:now.__setitem__(0,now[0]+t))
    for _ in range(12):
        assert s.acquire(10)
    assert abs(now[0]-8.8)<1e-6
    s.observe('pending_timeout')
    s.observe('rate_limited')
    assert (s.active,s.limit,s.interval)==(12,6,1.6)
    assert not s.acquire(0)
    for _ in range(12):
        s.release()
    assert len(s.history)==1 and s.active==0
    seen=[]
    def fail(case):
        seen.append(case)
        raise RuntimeError()
    with pytest.raises(RuntimeError):
        s.map(['one'],fail)
    assert seen==['one']


def test_grade_survives_bad_stop(tmp_path):
    closed=[]
    s=session()
    def bad():
        closed.append(True)
        raise RuntimeError('lost stop')
    s.close.side_effect=bad
    def remote(k,v):
        assert not closed and (tmp_path/'official.private.log').exists()
        return digest(v)
    d=durable.grade(s,dict(base_commit=HEAD,FAIL_TO_PASS=['x'],PASS_TO_PASS=[],test_patch='test'),
                    'diff',judge(False),tmp_path,'official',remote,{})
    assert closed and not d['passed'] and d['cleanup']=='unverified' and d['checkpoint']


def test_bad_stream_and_close(tmp_path):
    s=session()
    s.receipts[0]['stdout_sha256']='bad'
    s.close.side_effect=RuntimeError('stop')
    out={}
    with pytest.raises(AssertionError):
        durable.grade(s,dict(base_commit=HEAD,FAIL_TO_PASS=['x'],PASS_TO_PASS=[],test_patch='test'),
                      'diff',judge(True),tmp_path,'official',Mock(),out)
    assert out==dict(cleanup='unverified',cleanup_error='RuntimeError')


def test_oss_mismatch(tmp_path):
    with pytest.raises(AssertionError):
        durable.grade(session(),dict(base_commit=HEAD,FAIL_TO_PASS=['x'],PASS_TO_PASS=[],test_patch='test'),
                      'diff',judge(True),tmp_path,'official',lambda *a:'bad',{})
    assert (tmp_path/'official.receipt.json').is_file()


def test_ramp_cutoff():
    called=[]
    def wave(n):
        called.append(n)
        return dict(requested=n,remaining_active_instances=0,passed=n==32)
    assert gates.ramp(wave)['recommended_rock_capacity']==32 and called==[128,64,32]
    with pytest.raises(RuntimeError):
        gates.ramp(lambda n:dict(requested=n,remaining_active_instances=1,passed=False))
    assert gates.ramp(lambda n:dict(requested=n,remaining_active_instances=0,passed=True))['recommended_rock_capacity']==128


def test_ramp_threshold():
    good=dict(verified_live=True,rate_limited=False,outcome='passed',pull_rate_limited=False)
    bad=dict(good,verified_live=False,outcome='pending_timeout')
    assert gates.summary([good]*122+[bad]*6,0)['passed']
    assert not gates.summary([good]*121+[bad]*7,0)['passed']
    assert not gates.summary([dict(good,rate_limited=True)]*128,0)['passed']


def test_audit_and_concurrent(tmp_path):
    cases=[dict(case=str(i),base=HEAD,role='train',seed=42,slot=i,image='repo@sha256:'+'a'*64) for i in range(32)]
    cases[-1]['base']='c'*40
    cfg=dict(run_id='fixture',plan=cases,checkpoints={})
    api=Gateway()
    class Points(dict):
        def __missing__(self,k):
            return k
    cfg['checkpoints']=Points()
    with patch.object(rock_api.time,'sleep'),patch.object(gates,'upload_checkpoint',side_effect=lambda k,v:digest(v)):
        gates.run(cfg,api,tmp_path,Mock())
    assert len(api.created)==len(api.stopped)==160
    assert api.peak==128
    assert read(tmp_path/'audit.json')[-1]['outcome']=='head_mismatch'
    assert read(tmp_path/'ramp.json')['recommended_rock_capacity']==128
    assert read(tmp_path/'shutdown.json')['remaining_active_instances']==0


def test_bad_isolation_fails(tmp_path):
    api=Gateway(bad='isolation')
    with patch.object(rock_api.time,'sleep'),pytest.raises(PermissionError):
        gates.ROCKContainerSession(api,'r@sha256:'+'a'*64,HEAD,threading.BoundedSemaphore(1)).start()
    assert api.stopped==['0']


class Gateway(rock_api.RockAPI):
    """Mock the HTTP boundary, retaining real polling, session checks and log hashing."""
    def __init__(self, states=(), bad=None):
        super().__init__('dummy', 123)
        self.states, self.bad = iter(states), bad
        self.sandboxes, self.logs, self.markers = {}, {}, {}
        self.payloads = []
        self.peak, self.stopped, self.timeouts = 0, [], []

    def _request(self, endpoint, data=None, *, headers=None, query=None, **kwargs):
        with self.lock:
            if endpoint == 'actions/search':
                rows = [r for r in self.sandboxes.values() if r['experimentId'] == data['experimentId']
                        and r['state'] not in self.TERMINAL]
                return {'list': rows, 'total': len(rows)}
            if endpoint == 'start_async':
                self.payloads.append(data.copy())
                self.timeouts.append(data['startup_timeout'])
                sid = str(len(self.sandboxes))
                state = next(self.states, 'running')
                self.sandboxes[sid] = dict(sandboxId=sid, namespace='my_project', state=state,
                    isAlive=state == 'running', image=data['image'], experimentId=headers['X-Experiment-Id'],
                    auto_clear_seconds=4200 + int(sid) % 12, disk_limit_rootfs='20Gi', metadata={'stages': {'image_pull': {'status': 'waiting'}},
                                                       'detail': 'normal'})
                self.peak = max(self.peak, sum(s['state'] == 'running' for s in self.sandboxes.values()))
                return {'sandboxId': sid}
            if endpoint == 'get_status':
                return dict(self.sandboxes[query['sandbox_id']])
            if endpoint == 'stop':
                sid = data['sandbox_id']
                self.stopped.append(sid)
                self.sandboxes[sid].update(state='stopped', isAlive=False)
                return {}
            if endpoint == 'execute':
                return self.shell(data['sandbox_id'], data['command'][-1])
            raise AssertionError(endpoint)

    def shell(self, sid, cmd):
        code, out = 0, ''
        if 'rev-parse HEAD' in cmd:
            out = 'bad' if self.bad == 'head' else HEAD
        elif 'chown -Rh' in cmd and self.bad == 'ownership':
            code = 1
        elif 'cat /proc/self/status' in cmd:
            out = ZERO_CAPS + ('NoNewPrivs: 0\nlo' if self.bad == 'isolation' else 'NoNewPrivs: 1\nlo')
        elif 'git init -q' in cmd and self.bad == 'git_baseline':
            code = 1
        elif cmd.startswith('sha256sum -- '):
            out = sha256(self.logs[cmd.split()[-1]].encode()).hexdigest()
        elif cmd.startswith('cat -- '):
            out = self.logs[cmd.split()[-1]]
        elif '>/opt/phase2c-logs/' in cmd:
            base = re.search(r'>(/opt/phase2c-logs/[0-9a-f]+)\.out', cmd)[1]
            if 'git check-ignore' in cmd:
                code = 0 if self.bad == 'ignore' else 1
            elif 'which python' in cmd:
                out = '/opt/conda/envs/testbed/bin/python\n/opt/conda/envs/testbed/bin/pytest\npytest 8.0\n'
            elif 'printf' in cmd:
                self.markers[sid] = re.search(r'[a-f0-9]{64}', cmd)[0]
                out = self.markers[sid]
            elif 'git diff HEAD' in cmd:
                marker = 'wrong' if self.bad == 'patch' else self.markers[sid]
                out = 'diff --git a/x b/x\n+++ b/phase2c_native_probe.py\n+' + marker + '\n'
            self.logs[base + '.out'], self.logs[base + '.err'] = out, ''
            out = ''
        return dict(exit_code=code, stdout=out, stderr='')


def sqlite326_check(query):
    """Parse against the actual 3.26 amalgamation built in the local test cache."""
    lib = ctypes.CDLL(os.environ['SQLITE326'])
    assert lib.sqlite3_libversion_number() == 3026000
    db = ctypes.c_void_p()
    assert lib.sqlite3_open(b':memory:', ctypes.byref(db)) == 0
    try:
        sql = b'CREATE TABLE events(state,used,bound);' + query.encode()
        lib.sqlite3_errmsg.restype = ctypes.c_char_p
        if lib.sqlite3_exec(db, sql, None, None, None):
            raise sqlite3.OperationalError(lib.sqlite3_errmsg(db).decode())
    finally:
        lib.sqlite3_close(db)


def test_resume_at_64(tmp_path):
    cases=[dict(case=str(i),base=HEAD,role='train',seed=42,slot=i,image='repo@sha256:'+'a'*64) for i in range(32)]
    class Points(dict):
        def __missing__(self,k):
            return k
    cfg=dict(run_id='fixture',plan=cases,checkpoints=Points(),
             resume=dict(prior=dict(requested=128,passed=False,remaining_active_instances=0),
                         verified=[str(i) for i in range(25)],**gates.ZERO))
    api=Gateway()
    with patch.object(rock_api.time,'sleep'),patch.object(gates,'upload_checkpoint',side_effect=lambda k,v:digest(v)):
        gates.run(cfg,api,tmp_path,Mock())
    assert len(api.created)==len(api.stopped)==64
    assert api.peak==64
    assert read(tmp_path/'ramp.json')['recommended_rock_capacity']==64
    assert not list(tmp_path.glob('b128*'))
