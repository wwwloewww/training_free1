"""Host-only recovery. No model credentials, message bodies or signed URLs in diagnostics."""
from pins import *
import gzip,sys,traceback,threading,urllib.request,sqlite3,contextlib
import cloud_ack
import checkpoint

S0_PROOF=dict(bytes=77688,label='S0',members=24,sha256='6bc4ee7e9c860e6a6f0f36d00a8078beef5a08cd53ada5aab1acfb2e156c45d5')

def restore_base(data,out,root,db):
    assert len(data)==S0_PROOF['bytes'] and sha(data)==S0_PROOF['sha256']
    path=out/'states'/'S0'
    path.parent.mkdir()
    proof=checkpoint.resume(data,path)
    state=read(path/'state.json')
    assert proof['members']==24 and proof['retained_tree']==S0
    assert (state['label'],state['seed'],state['calls'],state['tokens'])==('S0',42,102,673844)
    assert state['g_hashes']==read(root/'trees.json')
    row,=state['completed']
    assert row['train']['exact_label_accuracy']==.58 and row['validation']['exact_label_accuracy']==.52
    assert row['train']['valid_label_rate']==row['validation']['valid_label_rate']==1
    with contextlib.closing(sqlite3.connect('file:'+str(path/'ledger.sqlite')+'?immutable=1',uri=True)) as prior:
        policy,stopped=prior.execute('select policy,stopped from settings').fetchone()
        assert not stopped and json.loads(policy)==ORIGINAL
        rows=prior.execute('select * from events order by rowid').fetchall()
        assert db.db.execute('select count(*) from events').fetchone()==(0,)
        db.db.executemany('insert into events values(?,?,?,?,?,?,?,?)',rows)
        assert db.db.execute('select * from events order by rowid').fetchall()==rows
    assert db.summary()['substage_tokens']==dict(micro=256,S0=673588,**dict.fromkeys(ARM,0))
    write(out/'baseline_restore.json',proof)
    return [row],{'S0':S0_PROOF}

def diagnostic(error):
    return dict(error=type(error).__name__,http=getattr(error,'code',None),
        frames=[dict(file=Path(f.filename).name,line=f.lineno,function=f.name)
                for f in traceback.extract_tb(error.__traceback__)[-12:]])

class Journal:
    def __init__(self,cfg,db):
        self.spec=cfg['journal']
        self.db=db
        self.primary=None
        self.sequence=0
    def publish(self):
        # Serialize both snapshot and GET under the ledger lock, including concurrent settlements.
        with self.db.lock:
            self.sequence+=1
            value=dict(sequence=self.sequence,primary=self.primary,ledger=self.db.export(),summary=self.db.summary())
            data=gzip.compress(json.dumps(value,sort_keys=True).encode(),compresslevel=1)
            req=urllib.request.Request(self.spec['put'],data,{'Content-Type':'application/octet-stream'},method='PUT')
            op=urllib.request.build_opener(urllib.request.ProxyHandler({}),cloud_ack.NoRedirect())
            with op.open(req,timeout=45) as reply:assert reply.status==200
            with cloud_ack.request(self.spec['get']) as reply:assert reply.read(len(data)+1)==data
    def failure(self,error):
        with self.db.lock:
            if self.primary is None:
                self.primary=diagnostic(error)
                print(json.dumps(self.primary),file=sys.stderr,flush=True)
            try:self.publish()
            except Exception as exc:print('journal failure',type(exc).__name__,file=sys.stderr,flush=True)
