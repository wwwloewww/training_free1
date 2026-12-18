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
    for k,v in [('seed',43),('thinking_budget',0),('stage0_cap',20001),('target_rounds',4),('final_validation',True),('hard_token_budget',LIMIT+1)]:
        with pytest.raises(PermissionError):verify({**AUTH,k:v})
    assert len(set(TRAIN+VAL))==10 and set(read('swe_source_plan.json')['cases'])==set(TRAIN+VAL)
    assert all(digest(Path(f).read_bytes())==h for f,h in read('frozen_hashes.json').items())

def test_sqlite326():
    sqlite326_check(CHECK)
    sqlite326_check('SELECT COALESCE(SUM(CASE WHEN state="settled" THEN used ELSE bound END),0) FROM events')

def usage(n):return dict(prompt_tokens=n-1,completion_tokens=1,total_tokens=n)

def test_reserve(tmp_path):
    db=Ledger(tmp_path/DB)
    def reserve(n):return db.reserve(NAME,'executor',MODELS['executor'],n,dict(round=2))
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
    x=b.budget.reserve(NAME,'executor',MODELS['executor'],LIMIT,dict(round=2))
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
        b.round=3
        data=dict(id='fixture',model=model,usage=usage(15),choices=[dict(index=0,delta=dict(content='ok'),finish_reason='stop')])
        b.opener.open.return_value=io.BytesIO(b'data: '+json.dumps(data).encode()+b'\n')
        b.dispatch(*prepare(b,role))
        r=b.opener.open.call_args.args[0]
        native=json.loads(r.data)
        if role=='executor':assert native['thinking_budget']==16384
        else:assert 'thinking_budget' not in native
        assert native['stream'] and native['stream_options']=={'include_usage':True}
        assert b.budget.export()['events'][0]['thinking_budget']==(16384 if role=='executor' else None)
        assert native['temperature']==0 and native['model']==model and native['enable_thinking'] is True
        assert b.budget.summary()['api_tokens']==15

@pytest.mark.parametrize('number',[-1,0,1,4])
def test_no_extra_round(tmp_path,number):
    b=fixture(tmp_path)
    b.round=number
    with pytest.raises(BudgetStop):b.budget.reserve(NAME,'executor',MODELS['executor'],1,dict(round=number))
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

@pytest.mark.parametrize('stop',['none','safety','402'])
def test_integrated_run(tmp_path,monkeypatch,stop):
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
                assert b.round in (2,3)
                assert len(json.loads(ep['user_prompt'])['aggregate_history'])==b.round
                if b.round==2:assert digest_tree(self.g)==G1
                if b.round==3:
                    assert [r[0] for r in blobs]==['baseline','round-1','round-2']
                    assert digest_tree(self.g)==read(out/'checkpoints/round-2/receipt.json')['g_sha256']
                    if stop=='402':
                        b.budget.reserve(NAME,'executor',MODELS['executor'],LIMIT,dict(round=3))
                        b.dispatch(*prepare(b,'optimizer'))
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
    first=Path(os.environ['ROUND1_FIXTURE']).read_bytes()
    with pytest.raises(AssertionError):evolve.resume(c,first[:-1])
    evolve.resume(c,first)
    blobs=[('baseline',raw,digest(raw)),('round-1',first,ROUND1_CHECKPOINT_SHA256)]
    def upload(cfg,progress,name,path,attachments):
        assert name in checkpoints.LABELS and name not in [r[0] for r in blobs]
        if stop=='safety':
            rid=b.budget.reserve(NAME,'executor',MODELS['executor'],LIMIT,dict(round=2))
            b.budget.settle(rid,usage(LIMIT-R3_RESERVE+1))
        raw=checkpoints.archive(path,attachments)
        blobs.append((name,raw,digest(raw)))
        return dict(label=name,sha256=digest(raw))
    monkeypatch.setattr(evolve,'commit',upload)
    monkeypatch.setattr(evolve,'Coordinator',Roles)
    monkeypatch.setattr(evolve,'workspace',init)
    runner=evolve.Run(c,lambda **kw:None)
    if stop=='none':runner.execute()
    else:
        with pytest.raises(BudgetStop):runner.execute()
        if stop=='402':assert b.failures[0]['budget_402']
    assert not b.opener.open.called
    assert read(out/'round1_restore.json')['recomputed_calls']==0
    assert [x[0] for x in blobs[2:]]==list(checkpoints.LABELS[:2 if stop=='none' else 1])
    end=checkpoints.restore(blobs,tmp_path/'fresh',tmp_path/'fresh'/DB)
    for i in range(2,len(blobs)):
        a=tmp_path/'fresh'/f'round-{i-1}'
        p=tmp_path/'fresh'/f'round-{i}'
        checkpoints.changes(a/'g',p/'g',tmp_path/'expected.diff')
        assert (p/f'g_{i}.diff').read_bytes()==(tmp_path/'expected.diff').read_bytes()
    assert end['round']==len(blobs)-1 and end['contamination']['distinct_training_ids']==1 and not end['admitted']

def role_row(n,start,end,role='executor'):
    ts=dict(container_started_monotonic_ns=start,container_exited_monotonic_ns=end)
    row=dict(run=str(n),role=role,host_pid_namespace='pid:[1]',host_started_monotonic_ns=start-1,
                host_exited_monotonic_ns=end+1,identity=dict(role=role,pid_namespace='pid:[2]',pid=1,
                visible_pids=[1],uid=10001,g_assets_absent=True,**ts),**ts)
    row['start_receipt']={k:row['identity'][k] for k in ('role','uid','pid','visible_pids','pid_namespace','container_started_monotonic_ns')}
    return row

def test_cleanup_overlap():
    a,b=role_row(1,2,10000000),role_row(2,11000000,50000000000)
    a['host_exited_monotonic_ns']=b['host_started_monotonic_ns']+30000000000
    assert evolve.isolation_check([a,b],'pid:[1]')['host_cleanup_reuses']==1

def test_overlap():
    for edge in (9,10):
        a,b=role_row(1,2,10),role_row(2,edge,30)
        with pytest.raises(PermissionError):evolve.isolation_check([a,b],'pid:[1]')
        b['start_receipt']['pid_namespace']=b['identity']['pid_namespace']='pid:[3]'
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
        if k in a['start_receipt']:a['start_receipt'][k]=v
        with pytest.raises(PermissionError):evolve.isolation_check([a],'pid:[1]')

def test_adopt(tmp_path):
    raw=Path(os.environ['BASELINE_FIXTURE']).read_bytes()
    with pytest.raises(AssertionError):evolve.adopt(raw[:-1],tmp_path)
    base,private,proof=evolve.adopt(raw,tmp_path)
    assert proof['baseline_recomputed_calls']==0 and len(private['traces'])==3
    assert LIMIT==55000000 and checkpoints.LABELS==('round-2','round-3') and SLOTS==80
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

def micro_response(model,finish='stop'):
    data=dict(id='fixture',model=model,usage=usage(15),choices=[dict(index=0,delta=dict(content='ok'),finish_reason=finish)])
    f=io.BytesIO(b'data: '+json.dumps(data).encode()+b'\n')
    f.status=200
    return f

def test_micro(tmp_path):
    b=fixture(tmp_path,False)
    b.opener.open.side_effect=[micro_response(MODELS['executor'])]
    result=b.preflight(tmp_path/'result.json')
    assert result['passed'] and result['confirmed']==15 and result['retained']==0
    assert b.opener.open.call_count==1
    for call in b.opener.open.call_args_list:
        req=json.loads(call.args[0].data)
        assert req['model']=='qwen3.7-plus-2026-05-26' and req['max_tokens']==4096
        assert req['thinking_budget']==16384 and req['temperature']==0 and req['stream'] and req['enable_thinking']
        assert req['stream_options']==dict(include_usage=True)
    with pytest.raises(AssertionError):b.preflight(tmp_path/'again.json')

def test_micro_refusal(tmp_path,monkeypatch):
    b=fixture(tmp_path,False)
    b.opener.open.side_effect=urllib.error.HTTPError('fixture',400,'bad',{},io.BytesIO(b'{"error":{"message":"Invalid thinking_budget value."}}'))
    monkeypatch.setattr(evolve,'Broker',lambda *args:b)
    monkeypatch.setattr(evolve,'receive',lambda *args:dict(rock='fake',bailian='fake'))
    api=Mock()
    monkeypatch.setattr(evolve,'API',api)
    cfg=dict(swe_cases=TRAIN+VAL,rounds=dict.fromkeys(checkpoints.LABELS),images={k:None for k in TRAIN+VAL},
             hard_token_budget=LIMIT,operation=NAME,base_url='fake')
    out=tmp_path/'offline'
    out.mkdir()
    with pytest.raises(urllib.error.HTTPError):evolve.run(Path.cwd(),out,cfg,lambda **kw:None)
    doc=read(out/'thinking_budget_preflight.json')
    assert not doc['passed'] and doc['rows'][0]['http']==400 and doc['rows'][0]['mentions_thinking_budget']
    assert doc['rows'][0]['error_message']=='Invalid thinking_budget value.'
    assert not api.called and not (out/'baseline').exists() and b.opener.open.call_count==1

def test_micro_truncation(tmp_path):
    b=fixture(tmp_path,False)
    b.opener.open.side_effect=[micro_response(MODELS['executor'],'length')]
    with pytest.raises(AssertionError):b.preflight(tmp_path/'test.json')
    assert not read(tmp_path/'test.json')['passed']

def test_start_persistence(tmp_path):
    from phase2b_rev8_resume import rev12_actor as actor
    row=role_row(1,2,10)
    actor.persist_start(tmp_path,row['identity'],2)
    assert read(tmp_path/'actor_start.json')==row['start_receipt']
    assert not (tmp_path/'actor_start.tmp').exists() and not (tmp_path/'actor_result.json').exists()
    code=Path(actor.__file__).read_text().split('def main():')[1]
    assert code.index('persist_start(')<code.index('start_frontend(')<code.index('optimizer_loop(')
    row['start_receipt']['uid']=0
    with pytest.raises(PermissionError):evolve.isolation_check([row],'pid:[1]')

def test_micro_cap(tmp_path):
    db=Ledger(tmp_path/DB)
    rid=db.reserve('stage0','provider_probe',MODELS['executor'],MICRO,{})
    db.settle(rid,usage(2001))
    with pytest.raises(BudgetStop):db.reserve('stage0','provider_probe',MODELS['executor'],MICRO,{})

def test_timeout(tmp_path):
    from phase2b_rev8_resume.native_streaming import collect_sse,StreamWallTimeout
    import time
    assert SSE_SECONDS==1200<WALL['executor_swe']
    with pytest.raises(StreamWallTimeout):collect_sse([b'data: {}'],started=time.monotonic()-1201,max_seconds=SSE_SECONDS)

@pytest.mark.parametrize('label',checkpoints.LABELS)
def test_round_cli(tmp_path,label):
    state=tmp_path/'checkpoint'
    state.mkdir()
    write(state/'receipt.json',dict(round=int(label[-1])))
    raw=checkpoints.archive(state,[])
    proof=dict(label=label,sha256=digest(raw),bytes=len(raw),members=checkpoints.inspect(raw))
    cfg=dict(rounds={label:dict(ack='mock')})
    with patch.object(durable,'upload_checkpoint',return_value=digest(raw)),patch.object(checkpoints.urllib.request,'build_opener') as op,patch.object(checkpoints,'archive',return_value=raw):
        op.return_value.open.return_value=io.BytesIO(json.dumps(proof).encode())
        assert checkpoints.commit(cfg,Mock(),label,state,[])==proof
        op.return_value.open.return_value=io.BytesIO(b'{}')
        with pytest.raises(AssertionError):checkpoints.commit(cfg,Mock(),label,state,[])

def test_only_executor_probe(tmp_path):
    db=Ledger(tmp_path/DB)
    assert MICRO==25000 and AUTH['stage0_model']==MODELS['executor']
    with pytest.raises(BudgetStop):db.reserve('stage0','provider_probe',MODELS['optimizer'],MICRO,{})
    with pytest.raises(BudgetStop):db.reserve('stage0','provider_probe',MODELS['executor'],MICRO+1,{})

def test_role_wire_exact(tmp_path):
    for role in MODELS:
        p=tmp_path/role
        p.mkdir()
        b=fixture(p)
        cap,body=prepare(b,role)
        expected=dict(body,model=MODELS[role],stream=True,stream_options={'include_usage':True})
        if role=='executor':expected['thinking_budget']=16384
        b.opener.open.return_value=micro_response(MODELS[role])
        b.dispatch(cap,body)
        assert b.opener.open.call_args.args[0].data==json.dumps(expected,ensure_ascii=True).encode()

def test_injected_budget_rejected(tmp_path):
    b=fixture(tmp_path)
    cap,body=prepare(b,'outer_meta')
    with pytest.raises(AssertionError):b.dispatch(cap,dict(body,thinking_budget=16384))
    assert not b.opener.open.called

def test_rejection_confidentiality():
    from meter import rejection
    for msg in ('dummy','Reply only OK.','Authorization: abc','prompt leaked','https://invalid','Z'*30):
        assert rejection(json.dumps(dict(message=msg)).encode(),'dummy')=='redacted'
    assert rejection(b'{"message":"thinking_budget must be > 0."}','dummy')=='thinking_budget must be > 0.'

def test_http_503_redaction(tmp_path):
    b=fixture(tmp_path,False)
    body=json.dumps(dict(error=dict(message='dummy',request='Reply only OK.'))).encode()
    b.opener.open.side_effect=urllib.error.HTTPError('fixture',503,'bad',{},io.BytesIO(body))
    proof=tmp_path/'proof.json'
    with pytest.raises(urllib.error.HTTPError):b.preflight(proof)
    assert read(proof)['rows'][0]['error_message']=='redacted' and b.opener.open.call_count==1
    assert 'dummy' not in proof.read_text() and 'Reply only' not in proof.read_text()

def test_exact_model_required(tmp_path):
    b=fixture(tmp_path,False)
    b.opener.open.return_value=micro_response(MODELS['optimizer'])
    with pytest.raises(AssertionError):b.preflight(tmp_path/'result.json')
    assert not read(tmp_path/'result.json')['passed']

def test_v3_calibration():
    import statistics
    from meter import input_upper
    doc=read(os.environ['CALIBRATION'])
    assert doc['source_sha256']==PRIOR_R1_V3_DELIVERY and doc['roles']==dict(optimizer=6,executor=143,provider_probe=1)
    assert doc['requests']==len(doc['measurements'])==150 and doc['model_calls']==doc['under_estimates']==0
    ratios=[]
    for row in doc['measurements']:
        upper=input_upper(bytes(row['wire_bytes']),range(row['messages']))
        assert upper==row['input_upper']>row['prompt_tokens']
        ratios.append(upper/row['prompt_tokens'])
    assert (min(ratios),statistics.median(ratios),max(ratios))==(doc['min_ratio'],doc['median_ratio'],doc['max_ratio'])

def test_v3_seventh():
    from meter import input_upper,reservation
    raw=bytes(1171930)
    native=dict(model=MODELS['optimizer'],max_tokens=32768,messages=[{}]*24)
    assert input_upper(raw,native['messages'])==589549
    assert reservation('optimizer',native,raw)==589549+32768+10
    assert reservation('outer_meta',native,raw)==589549+32768+10
    assert reservation('executor',dict(native,model=MODELS['executor']),raw)==589549+262144+32768+10
    assert reservation('optimizer',native,b'x')==300000

def test_exact_limit():
    from meter import reservation
    native=dict(model=MODELS['optimizer'],max_tokens=32768,messages=[{}])
    raw=bytes((983616-2048-64)*2)
    assert reservation('optimizer',native,raw)==983616+32768+10
    with pytest.raises(ValueError,match='Wire cap'):reservation('optimizer',native,raw+b'1')

def test_compact_step():
    from trace_view import compact_trace,wire
    text='a'*1500+'X'*400+'b'*1500
    trace=[dict(role='user',content=text)]
    view=compact_trace(trace)
    assert view['steps'][0]['content']=='a'*1500+'\n...[omitted 400 chars]...\n'+'b'*1500
    assert view['trace_compacted'] and view['raw_trace_sha256']==digest(wire(trace))
    assert view['compacted_trace_bytes']==len(wire(view)) and trace[0]['content']==text

def test_compact_long():
    from trace_view import compact_trace,wire
    trace=[dict(role='user',content=str(i)+'中'*4000+'end') for i in range(200)]
    trace[12]=dict(role='assistant',name='bash',arguments='ls',content='test')
    trace[13]['content']='x'*4000+'\nError: wrong input\n'+'y'*4000
    before=wire(trace)
    first=compact_trace(trace)
    assert first==compact_trace(trace) and before==wire(trace)
    assert len(wire(first))==first['compacted_trace_bytes']<=49152
    assert len(first['steps'])==200 and first['raw_trace_sha256']==digest(before)
    assert first['steps'][12]['name']=='bash' and 'wrong input' in first['steps'][13]['error']
    for i in [0,1,2,*range(192,200)]:
        value=first['steps'][i]['content']
        assert value.startswith(str(i)) and value.endswith('end')

def test_training_view_boundary(tmp_path):
    from trace_view import wire
    ctx=SimpleNamespace(out=tmp_path,lock=threading.Lock())
    source=backend.Source(ctx,tmp_path,tmp_path/'episodes')
    raw=dict(completed=True,agent_trace=[dict(role='user',content='x'*5000)]*100,agent_patch='补丁'*12000)
    before=wire(raw)
    with pytest.raises(PermissionError):source.training_feedback('training_replay',VAL[0],raw)
    result=source.training_feedback('training_fix_probe',TRAIN[0],raw)
    assert wire(raw)==before and len(wire(result))<=49152
    assert len(result['agent_patch'].encode())<=16384 and result['agent_patch'].endswith('补丁')
    assert result['agent_trace']['raw_trace_sha256']==digest(wire(raw['agent_trace']))


def test_v4_thresholds():
    import loop_guard as g
    p=Path(os.environ['FORENSIC_GATE'])
    assert digest(p.read_bytes())==FORENSICS
    r=read(p)
    a,b=r['max_consecutive_identical'],r['max_total_identical']
    assert (r['trailing_consecutive_identical'],a,b)==(1,1,10)
    assert r['assistant_turns']==r['total_tool_calls']==sum(s['count'] for s in r['signatures'])==51
    assert r['proceed'] and (a>=2 or b>=3)
    assert max(2,min(3,a-1))==g.MAX_CONSECUTIVE_IDENTICAL_TOOL_CALLS==r['MAX_CONSECUTIVE_IDENTICAL_TOOL_CALLS']==AUTH['loop_consecutive']
    assert max(3,min(5,b-1))==g.MAX_TOTAL_IDENTICAL_TOOL_CALLS==r['MAX_TOTAL_IDENTICAL_TOOL_CALLS']==AUTH['loop_total']


@pytest.mark.parametrize('pattern',['aa','ababababa'])
def test_presend(tmp_path,pattern):
    b=fixture(tmp_path)
    cap,body=prepare(b,'executor')
    for i,v in enumerate(pattern):
        fn=dict(name='bash',arguments=json.dumps(dict(command=v),indent=i))
        call=dict(id='t'+str(i),type='function',function=fn)
        body['messages'].extend([dict(role='assistant',content=None,tool_calls=[call]),
                                  dict(role='tool',tool_call_id=call['id'],content='ok')])
    original=json.dumps(body)
    with pytest.raises(PermissionError,match='repetition limit'):b.dispatch(cap,body)
    assert original==json.dumps(body) and not b.opener.open.called
    assert b.budget.summary()['model_api_calls']==0


@pytest.mark.parametrize('turns,commands,counts',[
    (['a','a'],'aa',(2,2)),(['aab'],'aa',(2,2)),
    (list('ababababa'),'ababababa',(1,5)),(list('abac!'),'abac',None)])
def test_loop_through_grader(tmp_path,monkeypatch,turns,commands,counts):
    import guarded_native_executor as native
    from phase2b_rev8_resume.codec import decode
    from verse.runtime import swe_judge
    assert native._EXECUTOR_TOOLS==_EXECUTOR_TOOLS
    b=fixture(tmp_path)
    b.round=3
    cap,_=prepare(b,'executor')
    solver,grader=session(),session()
    solver.execute.return_value='observation'
    solver.get_patch.return_value='current patch'
    solver.experiment,grader.experiment='a','b'
    solver.startup_attempts=grader.startup_attempts=[]
    solver.isolation=grader.isolation={}
    proxy=Mock(wraps=solver)
    proxy.close=Mock()  # TaskSession releases the capability, host owns ROCK shutdown.
    monkeypatch.setattr(native,'_SESSION_FACTORY',lambda image:proxy)
    def invoke(model,region,body):
        index=b.opener.open.call_count
        assert len(body['messages'])==1+2*index
        calls=[]
        for j,v in enumerate(turns[index]):
            fn=dict(name='submit',arguments='{}') if v=='!' else dict(name='bash',arguments=json.dumps(dict(command=v)))
            calls.append(dict(index=j,id=f't{index}_{j}',type='function',function=fn))
        data=dict(id='fixture',model=MODELS['executor'],usage=usage(15),
                  choices=[dict(index=0,delta=dict(tool_calls=calls),finish_reason='tool_calls')])
        b.opener.open.return_value=io.BytesIO(b'data: '+json.dumps(data).encode()+b'\n')
        return decode(b.dispatch(cap,encode('executor',model,body)),body['tools'])
    monkeypatch.setattr(native,'_invoke_bedrock_raw',invoke)
    steps=[]
    def actor(ep):
        p,t=native.run_task(ep['public_instance'],'fixture','metered-messages',ALIASES['executor'],steps_out=steps)
        return dict(status='completed' if p is not None else 'failed',patch=p,transcript=t,steps=steps,turns=len(steps))
    instance=dict(problem_statement='fixture',base_commit=HEAD,FAIL_TO_PASS=['x'],PASS_TO_PASS=[],test_patch='test')
    monkeypatch.setattr(swe_judge,'_as_instance',lambda r:r)
    monkeypatch.setattr(swe_judge,'_build_eval_script',lambda *a:'script')
    monkeypatch.setattr(swe_judge,'_parse_pytest_log',lambda *a:True)
    monkeypatch.setattr(swe_judge,'_resolved_from_log',lambda *a:True)
    monkeypatch.setattr(backend,'audit_harness',lambda h:[])
    monkeypatch.setattr(backend,'grade_ack',lambda k,data:digest(data))
    c=backend.Context(None,tmp_path,dict(grades={'s000':{}}),SimpleNamespace(created={'a':1,'b':2}),{TRAIN[0]:instance})
    c.session=Mock(side_effect=[solver,grader])
    c.broker=b
    src=backend.Source(c,None,tmp_path/'episodes')
    result=src.execute('swe',TRAIN[0],None,actor)
    assert result['completed'] and result['passed'] and result['normal_completion']==(counts is None)
    assert [c.args[0] for c in solver.execute.call_args_list]==list(commands)
    proxy.close.assert_called_once()
    solver.close.assert_called_once()
    grader.official_grade.assert_called_once_with('script','current patch','test')
    grader.close.assert_called_once()
    assert src.events[0]['checkpoint']
    if counts:
        assert src.events[0]['loop_cap']==dict(kind='repetitive_tool_loop_cap',consecutive=counts[0],total=counts[1])
        assert result['agent_trace'][-1]['content']==native.LOOP_END
    else:
        assert steps[-1]['kind']=='submit'
    summary=b.budget.summary()
    assert summary['api_tokens']==15*len(turns) and summary['unknown_requests']==summary['retained']==0


def rock_fixture(monkeypatch,out,err,fail_at='',count=0,exception=None):
    import rock_session,rock_api,base64
    monkeypatch.setattr(rock_api.time,'sleep',lambda _:None)
    api=Mock()
    api.diagnostic=SimpleNamespace(fields=dict(http=200,business_code='502',private='private-data'))
    env=rock_session.ROCKContainerSession(api,'fixture@sha256:'+'b'*64,HEAD,None,purpose=dict(slot=15))
    env.ready=True
    env.calls=[]
    def execute(sid,cmd,timeout):
        step=env.step
        env.calls.append(step)
        if step==fail_at and env.calls.count(step)<=count:
            raise exception or rock_api.ReadFailure('application_error')
        raw=err if '.err' in cmd else out
        body=''
        if cmd.startswith('stat '):
            path=cmd.split()[-1]
            body=f'{len(raw)}\n{digest(raw)}  {path}\n'
        elif cmd.startswith('dd '):
            assert 'count=1' in cmd and 'base64 -w 0' in cmd
            i=int(re.search('skip=([0-9]+)',cmd)[1])
            n=rock_session.BLOCK
            body=base64.b64encode(raw[i*n:(i+1)*n]).decode()
        else:assert 'unshare --net' in cmd
        return dict(stdout=body,stderr='',exit_code=0)
    api.execute.side_effect=execute
    return env


def test_s015_boundary(monkeypatch):
    p=Path(os.environ['S015_FIXTURE'])
    d=read(p)
    cross=p.with_name('s015_rock_crosscheck.json')
    assert digest(p.read_bytes())==S015 and digest(cross.read_bytes())==d['crosscheck_sha256']
    r=read(cross)
    assert r['slot']==d['slot']=='s015' and d['model_calls']==d['settled_calls']==6
    assert r['platform_http']==200 and not r['sandbox_access_entry'] and not r['sandbox_command_entry']
    assert r['stdout_hash_matches'] and r['last_operation']=='sha256_stderr'
    assert d['cloud_authorized_by_gate'] and r['exact_platform_error_code'] is None
    env=rock_fixture(monkeypatch,b'x'*r['stdout_reconstructed_bytes'],b'',r['last_operation'],3)
    assert env.execute('fixture')=='x'*2463
    assert env.calls==['command_once','sha256_stdout','base64_stdout']+['sha256_stderr']*4
    assert len(env.read_retries)==3


def test_binary_read(monkeypatch):
    out=b'\xff\x00\r\n'+bytes(range(256))*2048
    err=b'\xfe\n'
    env=rock_fixture(monkeypatch,out,err,'base64_stdout',1)
    result=env.execute('fixture')
    assert env.last_raw==(out,err) and env.receipts[-1]['stdout_sha256']==digest(out)
    assert result.startswith('\ufffd\x00\r\n') and result.endswith('\ufffd\n')
    assert env.calls.count('command_once')==1 and env.calls.count('base64_stdout')==18


def test_binary_grade_preserved(monkeypatch,tmp_path):
    out=b'>>>>> Start Test Output\n'+b'\xff\r\n'*60000+b'1 passed\n>>>>> End Test Output'
    err=b'\x80stderr'
    env=rock_fixture(monkeypatch,out,err)
    env.scrub_git=False
    env.actual=HEAD
    env.start=Mock()
    env.close=Mock()
    env.official_grade=lambda *a: (env._logged('fixture',limited=True),b'\n'.join(env.last_raw))[1]
    r=durable.grade(env,dict(base_commit=HEAD,FAIL_TO_PASS=['x'],PASS_TO_PASS=[],test_patch='test'),
        'diff',judge(True),tmp_path,'official',lambda k,v:digest(v),{})
    assert r['passed'] and (tmp_path/'official.private.log').read_bytes()==out+b'\n'+err
    assert env.calls.count('command_once')==1


@pytest.mark.parametrize('stage,limit',[('command_once',1),('sha256_stderr',4),('base64_stdout',4)])
def test_stop_and_redact(tmp_path,monkeypatch,stage,limit):
    env=rock_fixture(monkeypatch,b'text',b'err',stage,10)
    src=backend.Source(SimpleNamespace(),None,tmp_path/'round-2')
    src.sessions['fixture']=env
    slot=src.folder/'s015'
    slot.mkdir()
    with pytest.raises(backend.ReadFailure):
        src.executor_tool(dict(task_session='fixture'),'task_execute',dict(command='private-data'))
    r=read(slot/'tool_failure.json')
    assert env.calls.count(stage)==limit and env.calls.count('command_once')==1
    assert r['step']==stage and r['slot']=='s015' and r['tool_name']=='task_execute'
    assert r['reason']=='application_error' and r['business_code']=='502' and r['frames']
    assert 'private-data' not in json.dumps(r) and not list(slot.glob('*.new'))


@pytest.mark.parametrize('code',[401,403,429,503])
def test_rock_http(monkeypatch,code):
    import rock_api
    monkeypatch.setattr(rock_api.time,'sleep',lambda _:None)
    api=backend.API('dummy','1')
    with patch.object(rock_api.urllib.request,'build_opener') as op:
        fn=op.return_value.open
        fn.side_effect=urllib.error.HTTPError('fixture',code,'fixture',{},None)
        with pytest.raises((PermissionError,RuntimeError)):api._request('get_status')
        assert fn.call_count==(4 if code==503 else 1)
        fn.reset_mock()
        with pytest.raises((PermissionError,RuntimeError)):api.execute('sid','fixture',timeout=10)
        assert fn.call_count==1


@pytest.mark.parametrize('code',[403,429,502])
def test_rock_business_error(monkeypatch,code):
    import rock_api
    monkeypatch.setattr(rock_api.time,'sleep',lambda _:None)
    api=backend.API('dummy','1')
    with patch.object(rock_api.urllib.request,'build_opener') as op:
        def response(*a,**kw):
            item=io.BytesIO(json.dumps(dict(code=code,status='Failed')).encode())
            item.status=200
            item.headers={'x-request-id':'private-data'}
            return item
        fn=op.return_value.open
        fn.side_effect=response
        with pytest.raises((RuntimeError,PermissionError)):api._request('actions/search')
        assert fn.call_count==(4 if code==502 else 1)
        assert api.diagnostic.fields['request_id_sha256']==digest(b'private-data')
