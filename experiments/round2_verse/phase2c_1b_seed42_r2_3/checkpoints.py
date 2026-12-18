"""Every commit has its own immutable object and controller-side OSS CLI acknowledgement."""
if __package__:from .contract import *
else:from contract import *
import io,tarfile,sqlite3,shutil,time,urllib.request,urllib.error,difflib,contextlib

LABELS=('round-2','round-3')

def changes(old,new,target):
    def files(root):
        return {f.relative_to(root).as_posix():f.read_text() for f in root.rglob('*') if f.is_file()}
    a,b=files(old),files(new)
    names=sorted(k for k in a.keys()|b.keys() if a.get(k)!=b.get(k))
    diff=''.join(''.join(difflib.unified_diff(a.get(k,'').splitlines(True),b.get(k,'').splitlines(True),
                           fromfile='before/'+k,tofile='after/'+k)) for k in names).encode()
    target.write_bytes(diff)
    return dict(changed_files=names,diff_bytes=len(diff),diff_sha256=digest(diff))

def archive(folder,attachments):
    stream=io.BytesIO()
    files={}
    with tarfile.open(fileobj=stream,mode='w:gz') as t:
        for root,prefix in [(folder,'state'),*attachments]:
            assert root.is_dir() and not root.is_symlink()
            for p in [root,*sorted(root.rglob('*'))]:
                assert not p.is_symlink() and (p.is_file() or p.is_dir())
                key=prefix if p==root else prefix+'/'+p.relative_to(root).as_posix()
                assert key not in files
                info=tarfile.TarInfo(key)
                info.mode=p.stat().st_mode&0o777
                data=p.read_bytes() if p.is_file() else b''
                if p.is_dir():info.type=tarfile.DIRTYPE
                info.size=len(data)
                t.addfile(info,io.BytesIO(data))
                files[key]=[info.mode,p.is_dir(),digest(data)]
        raw=json.dumps(files,sort_keys=True).encode()
        info=tarfile.TarInfo('index.json')
        info.size=len(raw)
        t.addfile(info,io.BytesIO(raw))
    return stream.getvalue()

def inspect(raw,path=None):
    if path is not None:path.mkdir(parents=True,exist_ok=False)
    seen={}
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        index=json.load(t.extractfile('index.json'))
        for m in t:
            name=m.name
            if name=='index.json':continue
            assert name not in seen and not Path(name).is_absolute() and '..' not in Path(name).parts
            assert m.isfile() or m.isdir()
            data=t.extractfile(m).read() if m.isfile() else b''
            seen[name]=[m.mode,m.isdir(),digest(data)]
            assert index[name]==seen[name]
            if path and name.startswith('state/'):
                p=path/Path(name).relative_to('state')
                if m.isdir():p.mkdir()
                else:p.write_bytes(data)
                p.chmod(m.mode)
    assert seen==index
    return len(seen)

def restore(blobs,target,db_name):
    if __package__:from .transactions import digest_tree
    else:from transactions import digest_tree
    last=None
    for i,(name,raw,h) in enumerate(blobs):
        assert ('baseline','round-1',*LABELS)[i]==name and digest(raw)==h
        path=target/name
        inspect(raw,path)
        row=read(path/'receipt.json')
        assert row['round']==i and row['h_sha256']==digest_tree(path/'h') and row['g_sha256']==digest_tree(path/'g')
        if last:
            assert row['h_previous']==last['h_sha256'] and row['g_previous']==last['g_sha256']
            assert row['lineage']==last['lineage']
        with contextlib.closing(sqlite3.connect('file:'+str(path/(DB if i>1 else R1_DB if i else OLD_DB))+'?immutable=1',uri=True)) as c:
            assert c.execute('pragma integrity_check').fetchone()==('ok',)
            assert not c.execute("select count(*) from events where state!='settled'").fetchone()[0]
            assert c.execute('select coalesce(sum(used),0) from events').fetchone()[0]==read(path/'metrics.json')['total']['api_tokens']
        last=row
    if last:
        assert not db_name.exists()
        shutil.copyfile(path/(DB if i>1 else R1_DB if i else OLD_DB),db_name)
    return last

def commit(cfg,progress,label,folder,attachments):
    from durable import upload_checkpoint
    from rock_api import NoRedirect
    assert label in LABELS
    raw=archive(folder,attachments)
    spec=cfg['rounds'][label]
    proof=dict(label=label,sha256=digest(raw),bytes=len(raw),members=inspect(raw))
    assert upload_checkpoint(spec,raw)==proof['sha256']
    progress(step='waiting_cli',checkpoint=proof)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    deadline=time.monotonic()+1800
    while time.monotonic()<deadline:
        try:
            with opener.open(spec['ack'],timeout=30) as reply:
                assert json.load(reply)==proof
                return proof
        except urllib.error.HTTPError as e:
            if e.code!=404:raise
        time.sleep(5)
    raise TimeoutError('Missing CLI round confirmation')

def grade_ack(spec,data):
    from durable import upload_checkpoint
    from rock_api import NoRedirect
    h=upload_checkpoint(spec,data)
    assert h==digest(data)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    deadline=time.monotonic()+900
    while time.monotonic()<deadline:
        try:
            with opener.open(spec['ack'],timeout=30) as response:
                assert json.load(response)==dict(sha256=h,bytes=len(data))
                return h
        except urllib.error.HTTPError as e:
            if e.code!=404:raise
        time.sleep(3)
    raise TimeoutError('Missing CLI grade confirmation')
