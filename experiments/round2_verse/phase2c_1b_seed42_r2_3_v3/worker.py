"""Synthetic CPU test only. Never uses a model, sandbox or production object."""
import concurrent.futures, json, os, tempfile, time, urllib.request
from pathlib import Path
import cloud_ack as ack
from checkpoints import archive,inspect

def run(config,folder,result):
    tool=ack.install(config['tool'],folder)
    slots=config['slots']
    for spec in slots.values():
        spec.update(tool=str(tool),images=['synthetic'])
    out,err=b'output\x00\n',b'\xff'
    streams={}
    for key,v in [('stdout',out),('stderr',err)]:
        streams[key+'_bytes']=len(v)
        streams[key+'_sha256']=ack.sha(v)
    log=out+b'\n'+err
    data=json.dumps(dict(image='synthetic',head='a'*40,streams=streams,log_sha256=ack.sha(log))).encode()+b'\n'+log
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        hashes=list(pool.map(lambda i:ack.grade_ack(slots[str(i)],data),range(5)))
    ack.require(hashes==[ack.sha(data)]*5)
    result['grades']=len(hashes)
    proof=dict(sha256=hashes[0],bytes=len(data))
    ack.require(ack.confirm(slots['0'],proof)==proof)
    result['idempotent']=True
    from durable import upload_checkpoint
    upload_checkpoint(slots['bad'],data)
    try:
        ack.confirm(slots['bad'],dict(proof,sha256='0'*64))
    except ValueError:
        result['mismatch_rejected']=True
    else:
        raise RuntimeError('mismatch')
    root=folder/'state'
    root.mkdir()
    for label in ('round-2','round-3'):
        (root/'synthetic').write_text(label)
        result[label]=ack.commit(dict(rounds=slots),lambda **kw:None,label,root,[])
    result.update(passed=True,api_tokens=0,model_api_calls=0,mac_ack_count=0,cli_sha256=ack.TOOL_SHA)

if __name__=='__main__':
    os.umask(0o077)
    cfg=json.loads(Path(__file__).with_name('private.json').read_bytes())
    result=dict(passed=False,start=time.time())
    try:
        with tempfile.TemporaryDirectory() as tmp:
            run(cfg,Path(tmp),result)
    except Exception as exc:
        result['error']=type(exc).__name__
        import traceback
        result['frames']=[x.lineno for x in traceback.extract_tb(exc.__traceback__) if x.filename.endswith(('cloud_ack.py','worker.py'))]
    result['end']=time.time()
    with ack.request(cfg['result'],json.dumps(result).encode()) as reply:
        ack.require(reply.status==200)
    if not result['passed']:
        raise RuntimeError('ACK smoke failed')
