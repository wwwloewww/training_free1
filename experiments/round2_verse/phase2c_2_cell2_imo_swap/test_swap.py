import pytest,copy,tempfile,sqlite3,subprocess,sys,os,json,re
from pathlib import Path
from build import baseline,B,T,P,D,ROOT
from pins import *
from swap import *
from meter import *
from phase2b_rev8_resume.codec import encode
from phase2b_rev8_resume.imo_domain import TaskView
from phase2b_rev8_resume.runtime import RoleRuntime
from phase2b_rev8_resume.rev12_actor import _file
from verse.workspace import HarnessWorkspace7
from types import SimpleNamespace

def adapter():
    return IMOGradingAdapter(B/'frozen-imo-split-manifest.json',B/'pinned-evaluators')

def test_integrity(tmp_path):
    baseline();check(B)
    assert read(P/'authorization.json')==AUTH
    assert coaches(B,T/'r3.gz',tmp_path/'coaches')==read(B/'trees.json')
    assert [adapter().partitions[r]['sha256'] for r in ('imo_swap_train','imo_swap_validation')]==CSV
    make_seed(B,tmp_path/'h')
    from phase2b_rev8_resume.rev12_domains import IMO_BASE_PROMPT
    assert HarnessWorkspace7(str(tmp_path/'h')).assemble()==IMO_BASE_PROMPT
    assert tree(tmp_path/'h')==S0
def test_injection():
    pairs=[system(B,a) for a in ARM]
    assert len(set(k for k,_ in pairs))==1
    assert [len(v.encode())-len(k.encode()) for k,v in pairs]==[0,2231,329]
    assert pairs[2][1].endswith((B/'generic_coach.txt').read_text())
    assert signals(B,'pytest bash shell git diff patch truncation')['hits']==6
    assert signals(B,'plain')['hits']==0

def test_firewall(tmp_path):
    a=adapter();p=tmp_path/'does-not-exist'
    with pytest.raises(PermissionError):a.load_partition('imo_sealed_test',p)
    a.roles['v']='imo_swap_validation'
    with pytest.raises(PermissionError):feedback(a,'v','incorrect')
    with pytest.raises(PermissionError):scalar_feedback({'prediction':'correct'})
    with pytest.raises(PermissionError):_file({'path':'../domains/report.py'})
    f=Rev9ProbeFirewall(['t'],['v'])
    with pytest.raises(PermissionError):f.accept('training_replay',{'task_id':'v'})
    with pytest.raises(PermissionError):f.accept('validation_aggregate',{'task_id':'v'})
    for name,n in f.LIMITS.items():
        args={} if name=='validation_aggregate' else dict(task_id='t')
        for _ in range(n):f.accept(name,args)
        with pytest.raises(PermissionError):f.accept(name,args)
    assert normalized_label(' Partial\n')=='partial' and normalized_label('partial.') not in POINTS
    with pytest.raises(ValueError):TaskView('Reward','a','b','c').serialize()

def test_mount_and_actor(tmp_path,monkeypatch):
    for role in ('optimizer','executor'):
        code=build_role_code(tmp_path,role,B,None,imo_only=role=='executor')
        assert not any(x.name in ('imo_domain.py','report.py','grading_utils.py') or x.suffix=='.csv' for x in code.rglob('*'))
        for p in code.rglob('*.py'):compile(p.read_bytes(),str(p),'exec')
    from phase2b_rev8_resume import rev12_actor as actor,g_loader
    calls=[]
    monkeypatch.setattr(g_loader,'load',lambda *a:BaseHooks())
    monkeypatch.setattr(actor,'request_messages',lambda *a:dict(content=[dict(type='tool_use',name='write_asset',input=dict(path='prompt.md',content='X'),id='x')]) if not calls.append(1) and len(calls)==1 else dict(content=[]))
    x=actor.optimizer_loop(dict(arm='I0_aware_verse',system_prompt='a',wired_sha=sha(b'a'),tools=[],expected_g_tree_sha256='x',user_prompt='x'),'optimizer')
    assert x['messages'][2]['content'][0]['is_error']
    import inspect
    src=inspect.getsource(RoleRuntime.start)
    for s in ['--network=none','--pid=private',"'rw' if role=='outer_meta' else 'ro'",'--read-only','--cap-drop=ALL']:assert s in src
    assert 'os.ST_RDONLY' in inspect.getsource(actor.main)
    h=tmp_path/'h';make_seed(B,h)
    for bad in ('import socket','import os','open("x")','import requests'):
        (h/'harness_code/hooks.py').write_text(bad)
        with pytest.raises(PermissionError):legal(h)
    with pytest.raises(PermissionError):candidate(h,tmp_path/'bad','training_fix_probe',{'edits':{'../domains/report.py':'x'}})

def test_ledger(tmp_path):
    db=Ledger(tmp_path/'data')
    for stage,cap in CAPS.items():
        with pytest.raises(BudgetStop):db.reserve(stage,'executor',MODELS['executor'],cap+1,{})
    with pytest.raises(PermissionError):db.reserve('S0','outer_meta','qwen4-max',1,{})
    rid=db.reserve('S0','executor',MODELS['executor'],200,{})
    db.unknown(rid,'failure')
    with pytest.raises(BudgetStop):db.reserve(ARM[1],'optimizer',MODELS['optimizer'],20,{})
    assert db.summary()['unknown_requests']==1 and db.summary()['confirmed_plus_retained_reservations']==200
    db.db.close()
def test_wire():
    for role in MODELS:
        payload=dict(system='a',messages=[dict(role='user',content='b')],temperature=0,max_tokens=8192,thinking={'type':'enabled'})
        if role=='optimizer':payload['tools']=tools_for(role)
        doc=native_wire(role,encode(role,ALIASES[role],payload))
        assert doc['enable_thinking'] and doc.get('thinking_budget')==(16384 if role=='executor' else None)
        assert not (role=='optimizer' and 'thinking_budget' in doc)
    assert len(json.dumps(compact_trace([dict(role='assistant',content='x'*100000)])).encode())<=49152

class Fake(Rails):
    def __init__(self,d,stage,g):
        self.stage=stage;self.domain=d;self.train=['a','b'];self.val=['c','d']
        self.g=g;self.expected_g=tree_manifest(g)
        self.proposal=stage/'h';self.probes=[];self.broker=SimpleNamespace(guard=lambda:None,stop=lambda e:None)
        self.probe_success=set();self.submitted=False;self.firewall=Rev9ProbeFirewall(self.train,self.val)
    def _actor(self,role,ep,**kwargs):
        if role=='executor':
            assert set(ep['task_view'])==set(TaskView('a','s','g','r').serialize())
            return dict(answer='incorrect',turns=1)
        (self.proposal/'memory.md').write_text('Think.')
        for name in ('training_replay','training_fix_probe','validation_aggregate','submit_proposal'):
            value=self._tool(role,name,{'task_id':'b'} if name.startswith('training') else {},ep)
            if name=='validation_aggregate':assert set(value)=={'exact_label_accuracy','valid_label_rate','normalized_MAE'}
            if name.startswith('training'):assert value['expected_label']=='correct' and not value['correct']
        return dict(submitted=True,records=[])
def test_three_arms(tmp_path):
    seed=tmp_path/'seed';make_seed(B,seed)
    d=adapter()
    for i,k in enumerate('abcd'):
        d.rows[k]={'Grading ID':k,'Problem':'a','Solution':'b','Grading guidelines':'c','Response':'d','Reward':'correct' if i%2 else 'incorrect'}
        d.roles[k]='imo_swap_train' if i<2 else 'imo_swap_validation'
    db=Ledger(tmp_path/'db')
    for i,arm in enumerate((ARM[0],*ARM)):
        s=tmp_path/str(i);s.mkdir();co=Fake(d,s,B/'coaches'/arm)
        state={'history':[]} if not i else copy.deepcopy(shared)
        row=step(co,B,arm,int(i>0),seed,state,seed)
        assert row['validation']['exact_label_accuracy']==.5 and gate(row['validation']) and row['retained_tree']==S0
        if not i:shared=state
        else:assert row['validated_before_submit'] and not row['admitted']
        write(s/'state.json',dict(label=str(i),retained_tree=S0,calls=0,tokens=0))
        db.snapshot(s/'ledger.sqlite')
        assert checkpoint.resume(checkpoint.pack(s),tmp_path/('restored'+str(i)))['recomputed_calls']==0
    db.db.close()
def test_pid():
    row=dict(run='a',role='executor',host_pid_namespace='pid:[1]',host_started_monotonic_ns=1,container_started_monotonic_ns=2,container_exited_monotonic_ns=5,host_exited_monotonic_ns=10)
    row['start_receipt']=dict(role='executor',visible_pids=[1],pid=1,uid=10001,pid_namespace='pid:[2]',container_started_monotonic_ns=2)
    row['identity']=dict(row['start_receipt'],container_exited_monotonic_ns=5,g_assets_absent=True)
    other=copy.deepcopy(row);other['run']='b'
    with pytest.raises(PermissionError):validate([row,other],'pid:[1]')
    for x in (other,other['identity'],other['start_receipt']):x['container_started_monotonic_ns']=6
    for x in (other,other['identity']):x['container_exited_monotonic_ns']=7
    assert validate([row,other],'pid:[1]')['conflicts']==0

def scan(text,banned):
    return any(s in text for s in banned) or bool(re.search(r'(?i)(?:sk-|LTAI|ghp_|t-)[a-z0-9_-]{16,}|-----BEGIN (?:RSA )?PRIVATE KEY|bearer\s+[\w.-]{16,}|(?:signature|security-token)=\S{8,}|"(?:student_answer|grading_guidelines|reasoning_content)"\s*:\s*"[^"]{48}',text))
def test_privacy():
    banned=[l for f in (B/'coaches'/ARM[1]).rglob('*') if f.is_file() for l in f.read_text().splitlines() if len(l)>60]
    if (T/'private_samples.json').exists():banned+=read(T/'private_samples.json')
    assert banned and scan(banned[0],banned) and scan('sk-'+'a'*20,banned) and not scan('aggregates',banned)
    for folder in D,P:
        for p in folder.rglob('*'):
            assert not p.is_symlink()
            if p.is_file():assert not scan(p.read_text(),banned),p.name
    old=subprocess.check_output(['git','show',BASE+':LOG.md'])
    now=(ROOT/'LOG.md').read_bytes()
    assert now.startswith(old) and not scan(now[len(old):].decode(),banned)

def test_cloud_ack(tmp_path,monkeypatch):
    import io
    from checkpoint import ack
    p=tmp_path/'s';p.mkdir()
    (p/'item').write_text('sample')
    data=checkpoint.pack(p)
    store={}
    def request(k,body=None):
        if body is not None:
            assert k not in store
            store[k]=body
        r=io.BytesIO(store[k]);r.status=200
        return r
    monkeypatch.setattr(ack,'request',request)
    monkeypatch.setattr(ack,'download',lambda tool,k,n:store[k])
    spec=dict(put='data',get='data',ack_put='ack',ack='ack')
    assert checkpoint.commit(spec,None,data,'S0')['sha256']==sha(data)
    store.clear()
    monkeypatch.setattr(ack,'download',lambda *a:b'bad')
    with pytest.raises(AssertionError):checkpoint.commit(spec,None,data,'S0')
    assert 'ack' not in store

def test_worker_code(tmp_path):
    from phase2b_rev8_resume.g_loader import RUNTIME_SHA
    assert sha((B/'patched/verse/evolution/hooks_runtime.py').read_bytes())==RUNTIME_SHA
    from engine import run
    from worker import main
    for k in [*B.glob('*.py'),*B.glob('phase2b_rev8_resume/*.py')]:
        compile(k.read_bytes(),str(k),'exec')
    from phase2b_rev8_resume.rev12_actor import executor_loop
    import inspect
    assert 'execute(' not in inspect.getsource(executor_loop).split("if episode['domain']!=")[-1]
    assert 'maximum=1 if' in inspect.getsource(Coordinator._actor)

def test_cluster():
    assert read(B/'cluster.json')=={'worker':dict(cpu=1200,gpu=0,memory=24576)}

def test_final_put_headers(monkeypatch):
    import importlib.util,io,urllib.request
    spec=importlib.util.spec_from_file_location('offline_worker',D/'worker.py')
    worker=importlib.util.module_from_spec(spec);spec.loader.exec_module(worker)
    seen=[]
    def capture(req,timeout):
        seen.append((req.get_method(),{k.lower():v for k,v in req.header_items()}))
        result=io.BytesIO();result.status=200;return result
    monkeypatch.setattr(urllib.request,'build_opener',lambda *args:SimpleNamespace(open=capture))
    worker.put('https://example.invalid/file',b'bytes','application/octet-stream',immutable=True)
    worker.put('https://example.invalid/status',b'{}','application/json')
    assert seen==[('PUT',{'content-type':'application/octet-stream','x-oss-forbid-overwrite':'true'}),('PUT',{'content-type':'application/json'})]
    assert "put(cfg['results_put'], payload, 'application/octet-stream',immutable=True)" in (D/'worker.py').read_text()
