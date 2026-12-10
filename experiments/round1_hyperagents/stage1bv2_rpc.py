"""V2 host-only transport and exact bound-role prefix compatibility.

Imported only on Nebula. Historical Stage1B gateway/driver files stay unchanged.
"""
import hashlib
import http.server
import json
import os
from pathlib import Path
import socketserver
import tempfile
import threading
import time
import urllib.request
from step2a_proposals import classify_model


def start(rpc,directory,role,run_id,context,alias,max_requests,prior_accounting=None):
    assert not prior_accounting, 'Fresh V2 only; historical accounting cannot be reset or imported'
    assert (role,alias) in [('coach_meta','coach_qwen'),('solver_task','solver_qwen')]
    max_requests=85 if role=='coach_meta' else max_requests
    assert role=='coach_meta' or 0<=max_requests<=8
    directory=Path(directory);directory.parent.mkdir(parents=True,exist_ok=True);short=None
    if len(str(directory/'gateway.sock').encode())>90:
        short=Path(tempfile.mkdtemp(prefix='tf1bv2-',dir='/tmp'));directory.symlink_to(short,target_is_directory=True)
    else:directory.mkdir()
    directory.chmod(0o755);path=(short or directory)/'gateway.sock';lock=threading.Lock();idle=threading.Event();idle.set()
    state=dict(http_requests=0,blocked_requests=0,inflight_requests=0,provider_requests=0,
        confirmed_tokens=0,unknown_usage_requests=0,policy_rejections=0,transport_errors=0,
        prior_unknown_usage_requests=0,prior_unknown_reserved_tokens=0)
    seen=set();audit=directory.parent/'policy_rejections.jsonl'
    def audit_rejection(category,requested,raw):
        record={'category':category,'requested_model':requested if isinstance(requested,str) and len(requested)<=160 else None,
                'request_sha256':hashlib.sha256(raw).hexdigest()}
        fd=os.open(audit,os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
        try:os.write(fd,(json.dumps(record)+'\n').encode());os.fsync(fd)
        finally:os.close(fd)
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            result=None;accepted=False;body=None;reason='invalid_request'
            try:
                if self.path!='/v1/chat/completions':raise ValueError('Invalid proxy path')
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=8000000:raise ValueError('Invalid request size')
                raw=self.rfile.read(size);body=json.loads(raw);requested=body.get('model')
                with lock:
                    state['http_requests']+=1
                    if state['http_requests']>max_requests:
                        state['blocked_requests']+=1;result={'status':429,'payload':{'error':{'code':'actor_llm_call_limit_exceeded'}}}
                    else:state['inflight_requests']+=1;idle.clear();accepted=True
                if result is None:
                    normalized=alias if requested=='openai/'+alias else requested
                    reason=classify_model(requested,role)
                    legacy={'gpt-4o','gpt-4o-mini','o3','o3-mini','o4-mini','gpt-5','gpt-5-mini','gpt-5.2'}
                    if not isinstance(normalized,str):raise ValueError('Model must be a string')
                    if normalized!=alias and normalized not in legacy:raise ValueError('Model outside frozen role')
                    result=rpc.call({**body,'model':alias},role,run_id,context,requested)
                    accounting=result.get('accounting') or {};rid=accounting.get('request_id')
                    with lock:
                        if rid and rid not in seen:
                            seen.add(rid);state['provider_requests']+=1
                            if accounting.get('state')=='settled':state['confirmed_tokens']+=accounting['usage']['total_tokens']
                            else:state['unknown_usage_requests']+=1
                        if result['status']==400:
                            state['policy_rejections']+=1
                            audit_rejection('proxy_policy_rejection',requested,raw)
                        if result['status'] in (409,502):state['transport_errors']+=1
            except ValueError:
                with lock:
                    state['policy_rejections']+=1
                    audit_rejection(reason,locals().get('requested'),locals().get('raw',b''))
                result={'status':400,'payload':{'error':{'code':'actor_request_policy_rejected'}}}
            except Exception as error:
                with lock:state['transport_errors']+=1
                if hasattr(rpc,'failed'):rpc.failed.set()
                result={'status':502,'payload':{'error':{'code':type(error).__name__}}}
            finally:
                if accepted:
                    with lock:
                        state['inflight_requests']-=1
                        if not state['inflight_requests']:idle.set()
            payload=json.dumps(result['payload']).encode();self.send_response(result['status']);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(payload)));self.end_headers()
            try:self.wfile.write(payload)
            except (BrokenPipeError,ConnectionResetError):pass
    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads=True;request_queue_size=128
        def server_close(self):
            super().server_close();path.unlink(missing_ok=True)
            if short is not None:directory.unlink();short.rmdir()
    server=Server(str(path),Handler);path.chmod(0o666)
    def snapshot():
        with lock:return dict(state)
    server.snapshot=snapshot;server.wait_idle=idle.wait
    threading.Thread(target=server.serve_forever,daemon=True).start();return server


class RPC:
    """Drivers talk only to the trusted coordinator on the same Nebula node.

    No provider client, key, model weights or experiment execution runs on Mac.
    A failed transport is never automatically redispatched.
    """
    def __init__(self,config,audit_path):
        self.config=config;self.audit_path=Path(audit_path);self.lock=threading.Lock();self.slot=0
        self.failed=threading.Event();self.exhausted=threading.Event()
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def call(self,body,role,run_id,context,requested_model):
        if self.failed.is_set():return {'status':502,'payload':{'error':{'code':'seed_infrastructure_stopped'}}}
        if self.exhausted.is_set():return {'status':429,'payload':{'error':{'code':'hard_token_budget_exhausted'}}}
        with self.lock:slot=self.slot;self.slot+=1
        payload={'name':self.config['name'],'slot':slot,'body':body,'role':role,'run_id':run_id,
                 'seed':self.config['seed'],'context':context,'requested_model':requested_model}
        request=urllib.request.Request(self.config['coordinator_url']+'/rpc',data=json.dumps(payload).encode(),
            headers={'Content-Type':'application/json','X-Host-Capability':self.config['coordinator_capability']})
        try:
            with self.opener.open(request,timeout=4800) as response:result=json.load(response)
        except Exception:
            self.failed.set();raise RuntimeError('Remote host RPC transport failed; never redispatch this slot') from None
        if result['status']==429:self.exhausted.set()
        if result['status'] in (409,502):self.failed.set()
        if result['status']==400 and result['payload'].get('error',{}).get('code')=='trusted_rpc_context_rejected':self.failed.set()
        record={'slot':slot,'role':role,'run_id':run_id,**context,'status':result['status'],'accounting':result.get('accounting')}
        with self.lock:
            with self.audit_path.open('a') as f:f.write(json.dumps(record)+'\n')
        return result
