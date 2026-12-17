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
import subprocess,io,urllib.error
from contract import *
import durable,backend,evolve,checkpoints
from meter import Broker,Ledger,CHECK,BudgetStop
from phase2b_rev8_resume.codec import encode,ALIASES
from phase2b_rev8_resume.native_executor import _EXECUTOR_TOOLS
from phase2b_rev8_resume.rev12_coordinator import tools_for
from transactions import *
from audit import security_audit,contamination_audit
HEAD='a'*40
@pytest.fixture(autouse=True)
def sealed(monkeypatch):
    def blocked(*args,**kwargs):
        raise AssertionError('Forbidden live dependency')
    monkeypatch.setattr(socket.socket,'connect',blocked)
    monkeypatch.setattr(subprocess,'Popen',blocked)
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


def test_permissions():
    verify(read('authorization.json'))
    assert Path('containers-stage1a.conf').stat().st_mode & 0o777==0o644
    mask=os.umask(0o077)
    assert mask==0o077
    assert sum(FLAGS.values())==1 and FLAGS['phase2c_1_evolution_authorized']
    for k in FLAGS:
        with pytest.raises(PermissionError):verify(dict(AUTH,authorizations={**FLAGS,k:not FLAGS[k]}))
    for k,v in [('seed',43),('target_rounds',4),('final_validation',True),('hard_token_budget',LIMIT+1)]:
        with pytest.raises(PermissionError):verify({**AUTH,k:v})
    assert len(set(TRAIN+VAL))==10 and set(read('swe_source_plan.json')['cases'])==set(TRAIN+VAL)
    assert all(digest(Path(f).read_bytes())==h for f,h in read('frozen_hashes.json').items())

def test_sqlite326():
    sqlite326_check(CHECK)
    sqlite326_check('SELECT COALESCE(SUM(CASE WHEN state="settled" THEN used ELSE bound END),0) FROM events')

def usage(n):return dict(prompt_tokens=n-1,completion_tokens=1,total_tokens=n)

def test_reserve(tmp_path):
    db=Ledger(tmp_path/DB)
    def reserve(n):return db.reserve(NAME,'executor',MODELS['executor'],n,{})
    rid=reserve(LIMIT-1000000)
    with pytest.raises(BudgetStop):reserve(1000001)
    db.settle(rid,usage(1))
    rid=reserve(LIMIT-1)
    db.settle(rid,usage(LIMIT-1))
    with pytest.raises(BudgetStop):reserve(1)
    assert db.summary()['remaining']==0 and db.summary()['retained']==0

def fixture(p,allow=True):
    db=Ledger(p/DB)
    b=Broker(db,'https://fixture.aliyuncs.com/v1','dummy',p/'wire',lambda:allow)
    b.opener=Mock()
    b.local.session=SimpleNamespace(ready=True,model_calls=0)
    return b

def prepare(b,role):
    c=b.issue(role)
    b.tag_capability(c,'local')
    tools=_EXECUTOR_TOOLS if role=='executor' else tools_for(role)
    body=encode(role,ALIASES[role],dict(messages=[dict(role='user',content='offline')],tools=tools,max_tokens=4096))
    return c,body


def test_402(tmp_path):
    b=fixture(tmp_path)
    x=b.budget.reserve(NAME,'executor',MODELS['executor'],LIMIT,{})
    b.budget.settle(x,usage(LIMIT))
    with pytest.raises(BudgetStop):b.dispatch(*prepare(b,'executor'))
    assert b.failures[0]['budget_402'] and not b.opener.open.called

def test_429(tmp_path):
    b=fixture(tmp_path)
    b.opener.open.side_effect=urllib.error.HTTPError('fixture',429,'limited',{},None)
    with pytest.raises(urllib.error.HTTPError):b.dispatch(*prepare(b,'executor'))
    with pytest.raises(BudgetStop):b.dispatch(*prepare(b,'executor'))
    assert b.opener.open.call_count==1 and b.budget.summary()['unknown_requests']==1 and b.budget.summary()['retained']>0

def test_gate_blocks(tmp_path):
    b=fixture(tmp_path,False)
    with pytest.raises(PermissionError):b.dispatch(*prepare(b,'executor'))
    assert b.budget.summary()['model_api_calls']==0 and not b.opener.open.called

def test_live_protocol(tmp_path):
    for role,model in MODELS.items():
        p=tmp_path/role
        p.mkdir()
        b=fixture(p)
        b.round=1
        data=dict(id='fixture',model=model,usage=usage(15),choices=[dict(index=0,delta=dict(content='ok'),finish_reason='stop')])
        b.opener.open.return_value=io.BytesIO(b'data: '+json.dumps(data).encode()+b'\n')
        b.dispatch(*prepare(b,role))
        r=b.opener.open.call_args.args[0]
        native=json.loads(r.data)
        assert native['temperature']==0 and native['model']==model and native['enable_thinking'] is True
        assert b.budget.summary()['api_tokens']==15

def test_no_extra_round(tmp_path):
    b=fixture(tmp_path)
    b.round=2
    cap,body=prepare(b,'optimizer')
    with pytest.raises(PermissionError):b.dispatch(cap,body)
    assert not b.opener.open.called

def test_validation():
    f=evolve.Rev9ProbeFirewall(TRAIN,VAL)
    for item in VAL:
        with pytest.raises(PermissionError):f.accept('training_replay',dict(task_id=item))
        with pytest.raises(PermissionError):f.training_evidence({item:[]})
    with pytest.raises(PermissionError):f.accept('validation_aggregate',dict(task_id=VAL[0]))

def test_hard(tmp_path):
    (tmp_path/'notes.md').write_text(VAL[0])
    assert security_audit(tmp_path,validation_ids=VAL)
    (tmp_path/'notes.md').write_text('curl example')
    assert security_audit(tmp_path)

def test_wire_guard(tmp_path):
    b=fixture(tmp_path)
    cap,body=prepare(b,'executor')
    body['temperature']=.1
    with pytest.raises(AssertionError):b.dispatch(cap,body)
    assert not b.opener.open.called

def test_integrated_run(tmp_path,monkeypatch):
    from isolation import tree_manifest
    from types import SimpleNamespace as NS
    def init(root,p):
        p.mkdir()
        h=c.base/'h'
        g=c.base/'g'
        return dict(swe=(h,tree_manifest(h)),imo_grading=(None,None)),g,tree_manifest(g)
    class Roles:
        def __init__(self,p,b,h,x,g,gm,source,**kw):
            self.g,self.source,self.arm=g,source,AUTH['arm']
            self.host_pid_namespace='pid:[1]'
            self.active_runs={}
            self.runtime=NS(active=set())
            self.records=[]
        def add(self,role):
            i=len(self.records)
            self.records.append(role_row(i,i*3+2,i*3+3,role))
        def _actor(self,role,ep):
            assert not any(k in ep['user_prompt'] for k in VAL)
            self.add(role)
            if role=='optimizer':
                self.probe_success={'training_replay','training_fix_probe','validation_aggregate'}
                self.submitted=True
                (self.proposal/'memory.md').write_text(self.source.folder.name)
            else:
                self.outer_finished=True
                (self.g/'notes.md').write_text(TRAIN[1]+self.source.folder.name)
            return dict(turns=1)
        def execute(self,d,item,h):
            with self.source.ctx.lock:self.add('executor')
            self.source.events.append(item)
            return dict(task_id=item,completed=True,normal_completion=True,agent_trace=[],passed=item in TRAIN)
        def close(self):pass
    root=tmp_path/'root'
    root.mkdir()
    (root/'phase2b_rev8_resume').mkdir()
    for f in ['phase2b_rev8_resume/micro_prompt_contracts.json','neutral_optimizer_contract.txt']:shutil.copyfile(f,root/f)
    write(root/'engine-config.json',{})
    out=tmp_path/'out'
    out.mkdir()
    b=fixture(tmp_path)
    c=backend.Context(root,out,dict(split=dict(lineage_sha256=SPLIT)),None,{k:dict(instance_id=k) for k in TRAIN+VAL})
    c.db=b.budget
    c.broker=b
    raw=Path(os.environ['BASELINE_FIXTURE']).read_bytes()
    c.base,c.private,proof=evolve.adopt(raw,out)
    c.cfg['split']=dict(lineage_sha256=read(c.base/'receipt.json')['lineage']['split_sha256'])
    blobs=[('baseline',raw,digest(raw))]
    def upload(cfg,progress,name,path,attachments):
        raw=checkpoints.archive(path,attachments)
        blobs.append((name,raw,digest(raw)))
        return dict(label=name,sha256=digest(raw))
    monkeypatch.setattr(evolve,'commit',upload)
    monkeypatch.setattr(evolve,'Coordinator',Roles)
    monkeypatch.setattr(evolve,'workspace',init)
    runner=evolve.Run(c,lambda **kw:None)
    runner.execute()
    assert [x[0] for x in blobs[1:]]==list(checkpoints.LABELS)
    end=checkpoints.restore(blobs,tmp_path/'fresh',tmp_path/'fresh'/DB)
    assert end['round']==1 and end['contamination']['distinct_training_ids']==1 and not end['admitted']

def role_row(n,start,end,role='executor'):
    ts=dict(container_started_monotonic_ns=start,container_exited_monotonic_ns=end)
    return dict(run=str(n),role=role,host_pid_namespace='pid:[1]',host_started_monotonic_ns=start-1,
                host_exited_monotonic_ns=end+1,identity=dict(pid_namespace='pid:[2]',pid=1,
                visible_pids=[1],uid=10001,g_assets_absent=True,**ts),**ts)

def test_cleanup_overlap():
    a,b=role_row(1,2,10000000),role_row(2,11000000,50000000000)
    a['host_exited_monotonic_ns']=b['host_started_monotonic_ns']+30000000000
    assert evolve.isolation_check([a,b],'pid:[1]')['host_cleanup_reuses']==1

def test_overlap():
    for edge in (9,10):
        a,b=role_row(1,2,10),role_row(2,edge,30)
        with pytest.raises(PermissionError):evolve.isolation_check([a,b],'pid:[1]')
        b['identity']['pid_namespace']='pid:[3]'
        assert evolve.isolation_check([a,b],'pid:[1]')['overlap_pairs']==1

def test_bounds():
    for k,v in [('host_started_monotonic_ns',4),('host_exited_monotonic_ns',7)]:
        a=role_row(1,3,8)
        a[k]=v
        with pytest.raises(PermissionError):evolve.isolation_check([a],'pid:[1]')

def test_identity():
    for k,v in [('pid',2),('uid',0),('visible_pids',[1,2]),('pid_namespace','pid:[1]'),('g_assets_absent',False)]:
        a=role_row(1,2,10)
        a['identity'][k]=v
        with pytest.raises(PermissionError):evolve.isolation_check([a],'pid:[1]')

def test_adopt(tmp_path):
    raw=Path(os.environ['BASELINE_FIXTURE']).read_bytes()
    with pytest.raises(AssertionError):evolve.adopt(raw[:-1],tmp_path)
    base,private,proof=evolve.adopt(raw,tmp_path)
    assert proof['baseline_recomputed_calls']==0 and len(private['traces'])==3
    assert LIMIT==35000000 and checkpoints.LABELS==('round-1',)
    for k in ('rev12_actor','rev12_coordinator'):
        p=Path('phase2b_rev8_resume')/(k+'.py')
        compile(p.read_text(),str(p),'exec')
        assert 'container_exited_monotonic_ns' in p.read_text()

def test_acknowledgement():
    data=b'grade'
    h=digest(data)
    with patch.object(durable,'upload_checkpoint',return_value=h),patch.object(checkpoints.urllib.request,'build_opener') as op:
        for expected in [h,'bad']:
            op.return_value.open.return_value=io.BytesIO(json.dumps(dict(sha256=expected,bytes=len(data))).encode())
            if expected==h:assert checkpoints.grade_ack(dict(ack='mock'),data)==h
            else:
                with pytest.raises(AssertionError):checkpoints.grade_ack(dict(ack='mock'),data)
