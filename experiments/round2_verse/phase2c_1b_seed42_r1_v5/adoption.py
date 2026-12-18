"""Adopt the exact signed-off S0 once. The old SQLite database remains read-only."""
import sqlite3,contextlib
if __package__:
    from .contract import *
    from .checkpoints import inspect
    from .transactions import digest_tree
else:
    from contract import *
    from checkpoints import inspect
    from transactions import digest_tree

def adopt(raw,root):
    assert len(raw)==171778 and digest(raw)==QUARANTINED_BASELINE_SHA256
    path=root/'baseline'
    assert inspect(raw,path)==64
    receipt=read(path/'receipt.json')
    assert digest_tree(path/'g')==receipt['g_sha256']==receipt['lineage']['g0_sha256']==G0
    assert digest_tree(path/'h')==receipt['h_sha256']==receipt['lineage']['h0_sha256']==H0
    assert receipt['baseline_train_score']==.4 and receipt['baseline_val_score']==receipt['validation_score']==.2
    assert receipt['round']==0 and receipt['lineage']['seed']==42
    with contextlib.closing(sqlite3.connect('file:'+str(path/OLD_DB)+'?immutable=1',uri=True)) as c:
        assert c.execute('pragma integrity_check').fetchone()==('ok',)
        assert c.execute('select count(*),sum(used) from events').fetchone()==(558,HISTORY_TOKENS)
        assert not c.execute("select 1 from events where stage!=? or role!='executor' or state!='settled' or used>bound",(PRIOR,)).fetchone()
    private=read(path/'private_resume.json')
    assert private['split_sha256']==SPLIT and len(private['traces'])==3
    train,val=private["results"]["train"],private["results"]["validation"]
    assert len(train)==len(val)==5 and sum(train)==2 and sum(val)==1
    assert set(private["traces"])=={k for k,v in zip(TRAIN,train) if not v} and all(private["traces"].values())
    assert private['history']==[dict(generation=0,training_aggregate=dict(pass_at_1=.4),validation_aggregate=dict(pass_at_1=.2))]
    return path,private,dict(h0=H0,g0=G0,baseline_train_score=.4,baseline_val_score=.2,history_tokens=HISTORY_TOKENS,
        history_calls=558,history_db_sha256=digest((path/OLD_DB).read_bytes()),source_sha256=digest(raw),members=64,
        failed_train_traces=3,baseline_recomputed_calls=0,gate0_rerun=False,waiver_scope='only the pinned historical baseline',adopted=True)
