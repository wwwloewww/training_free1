"""Trusted Stage1B host gateway; per-question limits cannot be reset by actors."""
import http.server
import json
from pathlib import Path
import socketserver
import threading
import time
import tempfile
import urllib.error
import urllib.request


def transport(fn):
    """Only idempotent OSS I/O is retried; a provider RPC slot is never changed."""
    for attempt in range(3):
        try:return fn()
        except urllib.error.HTTPError as error:
            if error.code<500 or attempt==2:raise
        except (urllib.error.URLError,TimeoutError,ConnectionError):
            if attempt==2:raise
        time.sleep(attempt+1)


class RPC:
    def __init__(self,config,audit_path):
        self.config=config;self.lock=threading.Lock();self.slot=0
        self.exhausted=threading.Event();self.audit_path=Path(audit_path)
        self.failed=threading.Event()
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self,body,role,run_id,context,requested_model):
        if self.failed.is_set():
            return {'status':502,'payload':{'error':{'code':'seed_infrastructure_stopped'}}}
        if self.exhausted.is_set():
            return {'status':429,'payload':{'error':{'code':'hard_token_budget_exhausted'}}}
        with self.lock:
            slot=self.slot;self.slot+=1
            if slot>=len(self.config['slots']):raise RuntimeError('Finite RPC slots exhausted')
        cap=self.config['slots'][slot]
        data=json.dumps({'body':body,'role':role,'run_id':run_id,'seed':self.config['seed'],
                         'context':context,'requested_model':requested_model}).encode()
        req=urllib.request.Request(cap['put'],data=data,method='PUT',headers={'Content-Type':'application/json'})
        def upload():
            with self.opener.open(req,timeout=30):pass
        transport(upload)
        deadline=time.monotonic()+4800
        while time.monotonic()<deadline:
            try:
                def download():
                    with self.opener.open(cap['get'],timeout=30) as response:return json.load(response)
                result=transport(download)
                if result['status']==429 and result['payload'].get('error',{}).get('code')=='hard_token_budget_exhausted':
                    self.exhausted.set()
                if result['status'] in (409,502):self.failed.set()
                if result['status']==400 and result['payload'].get('error',{}).get('code')=='trusted_rpc_context_rejected':self.failed.set()
                record={'slot':slot,'role':role,'run_id':run_id,**context,
                        'status':result['status'],'accounting':result.get('accounting')}
                with self.lock:
                    with self.audit_path.open('a') as file:file.write(json.dumps(record)+'\n')
                return result
            except urllib.error.HTTPError as error:
                if error.code!=404:
                    self.failed.set();raise RuntimeError('RPC response read failed') from None
            time.sleep(1)
        self.failed.set();raise TimeoutError('RPC response timeout; this slot must never be redispatched')


def start(rpc,directory,role,run_id,context,alias,max_requests):
    directory=Path(directory);short=None
    if len(str(directory/'gateway.sock').encode())>90:
        # Nebula's package path plus per-item provenance exceeds AF_UNIX's
        # kernel path limit. Actors still mount only this exact socket folder.
        directory.parent.mkdir(parents=True,exist_ok=True)
        short=Path(tempfile.mkdtemp(prefix='tf1b-rpc-',dir='/tmp'))
        directory.symlink_to(short,target_is_directory=True)
    else:directory.mkdir(parents=True,exist_ok=True)
    directory.chmod(0o755)
    path=(short or directory)/'gateway.sock'
    lock=threading.Lock();idle=threading.Event();idle.set()
    state={'http_requests':0,'blocked_requests':0,'inflight_requests':0,'provider_requests':0,
           'confirmed_tokens':0,'unknown_usage_requests':0,'policy_rejections':0,'transport_errors':0}
    seen=set()
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            result=None;accepted=False
            try:
                if self.path!='/v1/chat/completions':raise ValueError('Invalid proxy path')
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=8000000:raise ValueError('Invalid request size')
                body=json.loads(self.rfile.read(size));requested=body.get('model')
                with lock:
                    state['http_requests']+=1
                    if state['http_requests']>max_requests:
                        state['blocked_requests']+=1
                        result={'status':429,'payload':{'error':{'code':'actor_llm_call_limit_exceeded'}}}
                    else:
                        state['inflight_requests']+=1;idle.clear();accepted=True
                if result is None:
                    legacy={'gpt-4o','gpt-4o-mini','o3','o3-mini','o4-mini','gpt-5','gpt-5-mini','gpt-5.2'}
                    if requested!=alias and requested not in legacy:raise ValueError('Model outside frozen role')
                    result=rpc.call({**body,'model':alias},role,run_id,context,requested)
                    accounting=result.get('accounting') or {}
                    rid=accounting.get('request_id')
                    with lock:
                        if rid and rid not in seen:
                            seen.add(rid);state['provider_requests']+=1
                            if accounting.get('state')=='settled':state['confirmed_tokens']+=accounting['usage']['total_tokens']
                            else:state['unknown_usage_requests']+=1
                        if result['status']==400:state['policy_rejections']+=1
                        if result['status'] in (409,502):state['transport_errors']+=1
            except ValueError:
                with lock:state['policy_rejections']+=1
                result={'status':400,'payload':{'error':{'code':'actor_request_policy_rejected'}}}
            except Exception as error:
                with lock:state['transport_errors']+=1
                if hasattr(rpc,'failed'):rpc.failed.set()
                result={'status':502,'payload':{'error':{'code':type(error).__name__}}}
            finally:
                if accepted:
                    with lock:
                        state['inflight_requests']-=1
                        if state['inflight_requests']==0:idle.set()
            raw=json.dumps(result['payload']).encode()
            self.send_response(result['status']);self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(raw)));self.end_headers()
            try:self.wfile.write(raw)
            except (BrokenPipeError,ConnectionResetError):pass
    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads=True
        request_queue_size=128
        def server_close(self):
            super().server_close()
            path.unlink(missing_ok=True)
            if short is not None:
                directory.unlink(missing_ok=True);short.rmdir()
    server=Server(str(path),Handler);path.chmod(0o666)
    def snapshot():
        with lock:return dict(state)
    server.snapshot=snapshot;server.wait_idle=idle.wait
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server
