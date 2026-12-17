"""Self-contained zero-token CPU gate. Only ROCK and signed storage endpoints."""
import os
import json
import time
import threading
import traceback
import urllib.request
from policy import AUTH, ZERO, NAME, digest, read, write, verify, Path
from evidence import pack
from envelopes import receive
from rock_api import RockAPI, NoRedirect
from gates import load_heads, run


def put(url,data,mime):
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with client.open(urllib.request.Request(url,data,{'Content-Type':mime},method='PUT'),timeout=120) as response:
        assert response.status in (200,201)


def main():
    os.umask(0o077)
    cfg=read('private-offline.json')
    verify(read('authorization.json'))
    assert set(cfg['envelope_get'])==set(cfg['nonces'])=={'rock'}
    assert cfg['hard_token_budget']==0 and cfg['model_calls_allowed'] is False
    out=Path('output')
    out.mkdir()
    state=dict(started_unix=time.time(),status='running',phase=NAME,terminal=False,**ZERO)
    lock=threading.Lock()
    done=threading.Event()
    def progress(**fields):
        with lock:
            state.update(fields)
            raw=json.dumps(dict(state,heartbeat_unix=time.time())).encode()
            put(cfg['status_put'],raw,'application/json')
    def beat():
        while not done.wait(25):
            try:
                progress()
            except OSError:
                continue
    th=threading.Thread(target=beat,daemon=True)
    th.start()
    code=1
    try:
        progress(step='inputs')
        manifest=read('manifest.json')
        for name,h in manifest.items():
            assert digest(Path(name).read_bytes())==h
        assert digest(Path('private-offline.json').read_bytes())==read('binding.json')['config']
        conf=Path('containers-stage1a.conf')
        assert conf.stat().st_mode & 0o777==0o644
        assert len(cfg['plan'])==len({c['case'] for c in cfg['plan']})==32
        load_heads(cfg)
        write(out/'heads.json',{c['case']:c['base'] for c in cfg['plan']})
        key=receive(cfg,progress).pop('rock')
        api=RockAPI(key,cfg['user_id'])
        del key
        run(cfg,api,out,progress)
        code=0
    except Exception as error:
        state['error_type']=type(error).__name__
        write(out/'failure.json',[dict(file=Path(f.filename).name,line=f.lineno,function=f.name)
                                   for f in traceback.extract_tb(error.__traceback__)])
    finally:
        done.set()
        th.join()
        state.update(status='completed' if not code else 'failed',exit_code=code,finished_unix=time.time())
        write(out/'summary.json',dict(state,public_keys=None,manifest=digest(Path('manifest.json').read_bytes())))
        data,artifact=pack(out)
        put(cfg['results_put'],data,'application/octet-stream')
        progress(terminal=True,artifact=artifact,public_keys=None)
    return code


if __name__=='__main__':
    raise SystemExit(main())
