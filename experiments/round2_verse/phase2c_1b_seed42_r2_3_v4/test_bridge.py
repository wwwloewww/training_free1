"""Offline replay against the exact prior worker bytes; no live dependency allowed."""
import os, socket, subprocess
from unittest.mock import Mock
from types import SimpleNamespace
import pytest
from pathlib import Path
import bridge, evolve, backend, checkpoints
from contract import *
from isolation import tree_manifest
from transactions import digest_tree

@pytest.fixture(autouse=True)
def blocked(monkeypatch):
    def forbid(*a,**k):raise AssertionError('live dependency')
    monkeypatch.setattr(socket.socket,'connect',forbid)
    monkeypatch.setattr(subprocess,'Popen',forbid)

def test_tampered_worker(tmp_path):
    with pytest.raises(ValueError):bridge.restore_segment(Path.cwd(),tmp_path,b'bad')
    assert not list(tmp_path.iterdir())

@pytest.mark.parametrize('mutate',[False,True])
def test_restore_real_segment(tmp_path,monkeypatch,mutate):
    import shutil
    root=tmp_path/'root'
    (root/'phase2b_rev8_resume').mkdir(parents=True)
    for f in ['phase2b_rev8_resume/micro_prompt_contracts.json','neutral_optimizer_contract.txt','prior_grades.json']:
        shutil.copyfile(f,root/f)
    write(root/'engine-config.json',{})
    out=tmp_path/'out'
    out.mkdir()
    db,segment=bridge.restore_segment(root,out,Path(os.environ['PRIOR_WORKER']).read_bytes())
    assert db.summary()['remaining']==25152810
    base=Path(os.environ['BASELINE_FIXTURE']).read_bytes()
    first=Path(os.environ['ROUND1_FIXTURE']).read_bytes()
    c=backend.Context(root,out,dict(),None,{k:dict(instance_id=k) for k in TRAIN+VAL})
    c.db,c.segment,c.serial=db,segment,32
    c.broker=bridge.ReplayBroker(db,'https://fixture.aliyuncs.com/v1','dummy',out/'provider',lambda:True)
    c.base,c.private,_=evolve.adopt(base,out)
    c.cfg['split']=dict(lineage_sha256=read(c.base/'receipt.json')['lineage']['split_sha256'])
    evolve.resume(c,first)
    second=Path(os.environ['ROUND2_FIXTURE']).read_bytes()
    bridge.restore_parent(c,second)
    c.broker.replay=segment
    if mutate:segment.wire[6]=(b'wrong',segment.wire[6][1])
    def init(root,p):
        p.mkdir()
        h=c.base/'h'
        g=c.base/'g'
        return dict(swe=(h,tree_manifest(h)),imo_grading=(None,None)),g,tree_manifest(g)
    actions=[]
    class Roles:
        def __init__(self,p,b,h,x,g,gm,source,**kw):
            self.g,self.source,self.arm=g,source,AUTH['arm']
            self.host_pid_namespace='pid:[1]'
            self.active_runs={}
            self.backend=source
            self.probe_success=set()
            self.runtime=SimpleNamespace(active=set())
            self.records=[]
        def add(self,role):
            i=len(self.records)
            ts=dict(container_started_monotonic_ns=i*5+2,container_exited_monotonic_ns=i*5+3)
            identity=dict(role=role,pid_namespace='pid:[2]',pid=1,visible_pids=[1],uid=10001,g_assets_absent=True,**ts)
            start={k:identity[k] for k in ('role','uid','pid','visible_pids','pid_namespace','container_started_monotonic_ns')}
            self.records.append(dict(run=str(i),role=role,host_pid_namespace='pid:[1]',host_started_monotonic_ns=i*5+1,
                host_exited_monotonic_ns=i*5+4,identity=identity,start_receipt=start,**ts))
        def _actor(self,role,episode):
            n=c.broker.round
            actions.append((n,role))
            self.add(role)
            if role=='optimizer':
                assert n==3 and len(blobs)==3
                from test_replay import play
                play(self,episode,c.broker,monkeypatch)
                assert segment.live and segment.turn==7 and segment.probes==4
                assert self.probe_success=={'training_replay','training_fix_probe','validation_aggregate'}
                self.submitted=True
                self.probe_success={'training_replay','training_fix_probe','validation_aggregate'}
                (self.proposal/'memory.md').write_text('fixture')
            else:
                self.outer_finished=True
                (self.g/'notes.md').write_text('fixture '+str(n))
            rid=db.reserve(NAME,role,MODELS[role],300000,dict(round=n))
            db.settle(rid,dict(total_tokens=3,prompt_tokens=2,completion_tokens=1))
            return dict(turns=1)
        def execute(self,domain,item,h):
            assert c.broker.round==3
            with c.lock:self.add('executor')
            self.source.events.append(item)
            return dict(task_id=item,completed=True,normal_completion=True,agent_trace=[],passed=item in TRAIN)
        def close(self):pass
    blobs=[('baseline',base,digest(base)),('round-1',first,digest(first)),('round-2',second,digest(second))]
    def save(cfg,progress,name,path,attachments):
        raw=checkpoints.archive(path,attachments)
        assert name=='round-3'
        blobs.append((name,raw,digest(raw)))
        return dict(label=name,sha256=digest(raw))
    monkeypatch.setattr(evolve,'commit',save)
    monkeypatch.setattr(evolve,'Coordinator',Roles)
    monkeypatch.setattr(evolve,'workspace',init)
    runner=bridge.ContinuedRun(c,lambda **kw:None)
    if mutate:
        with pytest.raises(ValueError):runner.execute()
        assert actions==[(3,'optimizer')] and db.summary()['model_api_calls']==1493 and not segment.live
    else:
        runner.execute()
        assert actions==[(3,'optimizer'),(3,'outer_meta')]
        assert db.summary()['api_tokens']==29847196
        assert checkpoints.restore(blobs,tmp_path/'restore',tmp_path/'restore'/DB)['round']==3
    db.db.close()
