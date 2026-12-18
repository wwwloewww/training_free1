"""Nebula host-only ACK. Actors never receive this process's signed capabilities."""
import hashlib, http.server, json, os, re, secrets, subprocess, tempfile, threading, time
import urllib.error, urllib.parse, urllib.request
from pathlib import Path

TOOL_SHA='0970061c150262d67e2ff46045ce1237f1cbf0df4fcd9f126802a1dc7e0036bf'
HOST='dlporn-data-crawler.oss-cn-zhangjiakou.aliyuncs.com'
def sha(data):
    return hashlib.sha256(data).hexdigest()

def require(ok):
    if not ok:
        raise ValueError('OSS evidence rejected')

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        raise ValueError('Redirect rejected')

def request(url,body=None):
    p=urllib.parse.urlsplit(url)
    require(p.scheme=='https' and p.netloc==HOST and p.query)
    headers={} if body is None else {'Content-Type':'application/octet-stream','x-oss-forbid-overwrite':'true'}
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    return op.open(urllib.request.Request(url,body,headers,method="GET" if body is None else "PUT"),timeout=45)

def install(url,folder):
    with request(url) as stream:
        binary=stream.read(11304834)
    require(sha(binary)==TOOL_SHA)
    tool=Path(folder)/'ossutil64'
    with tool.open('xb') as f:
        f.write(binary)
    tool.chmod(0o500)
    return tool

def download(tool,url,size):
    # Single-object relay keeps signed URLs out of process arguments and CLI logs.
    route='/'+secrets.token_hex(32)
    class Relay(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def do_GET(self):
            if self.path!=route:
                return self.send_error(404)
            try:
                with request(url) as stream:
                    require(stream.status==200 and int(stream.headers['Content-Length'])==size)
                    self.send_response(200)
                    self.send_header('Content-Length',str(size))
                    self.end_headers()
                    while chunk:=stream.read(1048576):
                        self.wfile.write(chunk)
            except Exception:
                self.close_connection=True
    with tempfile.TemporaryDirectory() as temp, http.server.HTTPServer(('127.0.0.1',0),Relay) as server:
        thread=threading.Thread(target=server.serve_forever,args=(.05,),daemon=True)
        thread.start()
        target=Path(temp)/'evidence'
        try:
            run=subprocess.run([str(tool),'probe','--download','--url',
                'http://127.0.0.1:%d%s'%(server.server_port,route),str(target)],
                cwd=temp,env={'HOME':temp,'PATH':'/usr/bin:/bin','TMPDIR':temp},
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=120)
            if run.returncode or not target.is_file():
                raise IOError('CLI download failed')
            return target.read_bytes()
        finally:
            server.shutdown()
            thread.join()

def verify(data,proof,images):
    require(len(data)==proof['bytes'] and sha(data)==proof['sha256'])
    if 'label' in proof:
        if __package__:
            from ..phase2c_1b_seed42_r2_3_v2.checkpoints import inspect
        else:
            from checkpoints import inspect
        require(__debug__ and proof['label'] in ('round-2','round-3') and inspect(data)==proof['members']>0)
        return
    raw,log=data.split(b'\n',1)
    meta=json.loads(raw)
    require(meta['image'] in images and re.fullmatch('[0-9a-f]{40}',meta['head']))
    st=meta['streams']
    n=st['stdout_bytes']
    require(sha(log)==meta['log_sha256'] and n>=0 and log[n:n+1]==b'\n')
    for k,v in [('stdout',log[:n]),('stderr',log[n+1:])]:
        require(len(v)==st[k+'_bytes'] and sha(v)==st[k+'_sha256'])

def confirm(spec,proof):
    data=download(spec['tool'],spec['get'],proof['bytes'])
    verify(data,proof,spec.get('images',()))
    payload=json.dumps(proof,sort_keys=True).encode()
    try:
        with request(spec['ack_put'],payload) as r:
            require(r.status in (200,201))
    except urllib.error.HTTPError as exc:
        if exc.code not in (409,412):
            raise
    except OSError:
        pass  # Lost PUT response. Only an exact immutable readback can succeed.
    with request(spec['ack']) as r:
        require(r.read(len(payload)+1)==payload)
    return proof

def publish(spec,data,**extra):
    if __package__:
        from ..phase2c_1b_seed42_r2_3_v2.durable import upload_checkpoint
    else:
        from durable import upload_checkpoint
    proof=dict(sha256=sha(data),bytes=len(data),**extra)
    require(upload_checkpoint(spec,data)==proof['sha256'])
    for attempt in range(3):
        try:
            return confirm(spec,proof)
        except (OSError,subprocess.TimeoutExpired):
            if attempt==2:
                raise
            time.sleep(2**attempt)

def grade_ack(spec,data):
    return publish(spec,data)['sha256']

def commit(cfg,progress,label,folder,attachments):
    from checkpoints import archive,inspect
    data=archive(folder,attachments)
    progress(step='nebula_cli_verification',label=label)
    proof=publish(cfg['rounds'][label],data,label=label,members=inspect(data))
    progress(step='nebula_cli_confirmed',checkpoint=proof)
    return proof
