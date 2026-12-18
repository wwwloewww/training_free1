import io,tarfile,sqlite3,contextlib
from pins import *
import cloud_ack as ack
def pack(root):
    buf=io.BytesIO();index={}
    with tarfile.open(fileobj=buf,mode='w:gz',compresslevel=3) as t:
        for p in sorted(root.rglob('*')):
            assert not p.is_symlink()
            k=str(p.relative_to(root))
            assert p.is_dir() or p.is_file()
            index[k]=[p.stat().st_mode&511,sha(p.read_bytes()) if p.is_file() else None]
            t.add(p,arcname=k,recursive=False)
        raw=json.dumps(index,sort_keys=True).encode()
        m=tarfile.TarInfo('SHA256.json');m.size=len(raw);t.addfile(m,io.BytesIO(raw))
    return buf.getvalue()
def verify(data,dest=None):
    if dest:dest.mkdir()
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as t:
        index=json.load(t.extractfile('SHA256.json'))
        assert sorted(t.getnames())==sorted([*index,'SHA256.json'])
        for k,(mode,h) in index.items():
            p=Path(k)
            assert not p.is_absolute() and '..' not in p.parts and str(p)==k
            m=t.getmember(k)
            assert m.mode==mode and (m.isdir() if h is None else m.isfile())
            if h:
                raw=t.extractfile(m).read()
                assert sha(raw)==h
            if dest:
                if h:(dest/k).write_bytes(raw)
                else:(dest/k).mkdir()
                (dest/k).chmod(mode)
    return len(index)
def resume(data,dest):
    from isolation import tree_manifest
    n=verify(data,dest)
    s=read(dest/'state.json')
    assert s['retained_tree']==tree_manifest(dest/'retained')['tree_sha256']
    with contextlib.closing(sqlite3.connect('file:'+str(dest/'ledger.sqlite')+'?immutable=1',uri=True)) as db:
        assert db.execute('pragma integrity_check').fetchone()==('ok',)
        assert db.execute("select count(*) from events where state!='settled'").fetchone()==(0,)
        assert list(db.execute('select count(*),coalesce(sum(used),0) from events').fetchone())==[s['calls'],s['tokens']]
    return dict(label=s['label'],members=n,recomputed_calls=0,retained_tree=s['retained_tree'],api_tokens=s['tokens'])
def commit(point,tool,data,label):
    n=verify(data)
    proof=dict(label=label,sha256=sha(data),bytes=len(data),members=n)
    with ack.request(point['put'],data) as r:assert r.status==200
    back=ack.download(tool,point['get'],len(data))
    assert back==data and verify(back)==n
    with ack.request(point['ack_put'],json.dumps(proof,sort_keys=True).encode()) as r:assert r.status==200
    with ack.request(point['ack']) as r:assert json.load(r)==proof
    return proof
