"""Zero-token private synthetic acceptance, unique key and scoped cleanup."""
from collect import *
import worker,urllib.error
def smoke():
    store_client=store()
    key=SCOPE+'transport-test/'+uuid.uuid4().hex
    mime='application/octet-stream'
    url=store_client.sign_url('PUT',key,600,headers={'Content-Type':mime,'x-oss-forbid-overwrite':'true'})
    assert not store_client.object_exists(key)
    with tempfile.TemporaryDirectory(dir=T) as path:
        root=Path(path)
        (root/'receipt.json').write_text('{"synthetic":true}')
        data,proof=worker.pack(root)
    def expect(code,immutable):
        try:worker.put(url,data,mime,immutable=immutable)
        except urllib.error.HTTPError as exc:
            assert exc.code==code
            if code==403:assert b'SignatureDoesNotMatch' in exc.read()
        else:raise AssertionError('Unexpected PUT success')
    expect(403,False)
    worker.put(url,data,mime,immutable=True)
    try:
        expect(409,True)
        back=fetch(key,T/(key.split('/')[-1]+'.gz'),proof['sha256'])
        with tarfile.open(fileobj=io.BytesIO(back)) as archive:
            index=json.load(archive.extractfile('output/ARCHIVE_SHA256.json'))
            assert sorted(archive.getnames())==sorted([*index,'output/ARCHIVE_SHA256.json'])
            for k,v in index.items():
                b=archive.extractfile(k).read()
                assert sha(b)==v['sha256'] and len(b)==v['bytes']
    finally:
        store_client.delete_object(key)
        assert not store_client.object_exists(key)
    proof=read(P/'unit_evidence.json')
    proof['transport']=dict(missing_signed_header=403,corrected_upload=True,overwrite=409,cli_readback=True,verified_members=len(index),cleanup=True,model_calls=0,sha256=sha(back),worker=sha((B/'worker.py').read_bytes()))
    write(P/'unit_evidence.json',proof)
if __name__=='__main__':smoke()

def journal_smoke():
    import gzip
    from recovery import Journal
    from meter import Ledger
    s=store()
    key=SCOPE+'transport-test/'+uuid.uuid4().hex
    cfg=dict(journal=dict(put=s.sign_url('PUT',key,600,headers={'Content-Type':'application/octet-stream'}),get=s.sign_url('GET',key,600)))
    assert not s.object_exists(key)
    with tempfile.TemporaryDirectory(dir=T) as tmp:
        db=Ledger(Path(tmp)/'dry.db')
        db.journal=Journal(cfg,db)
        try:
            db.journal.publish()
            db.journal.failure(TimeoutError('synthetic'))
            back=fetch(key,Path(tmp)/'journal.gz')
            record=json.loads(gzip.decompress(back))
            assert record['sequence']==2 and record['primary']['error']=='TimeoutError'
            assert record['ledger']==db.export() and not record['ledger']['events']
        finally:
            db.db.close()
            if s.object_exists(key):s.delete_object(key)
            assert not s.object_exists(key)
    proof=read(P/'unit_evidence.json')
    proof['journal']=dict(model_calls=0,overwrites=1,verified=True,cleanup=True,code=sha((B/'recovery.py').read_bytes()))
    write(P/'unit_evidence.json',proof)
