"""Trusted CPU-host gateway. Only this process sees signed OSS capabilities."""
import http.server
import json
from pathlib import Path
import socketserver
import threading
import time
import urllib.error
import urllib.request


class RPC:
    def __init__(self, config):
        self.config = config
        self.lock = threading.Lock()
        self.slot = 0
        self.exhausted = threading.Event()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, body, role, run_id, requested_model=None):
        if self.exhausted.is_set():
            return {'status':429,'payload':{'error':{'code':'hard_token_budget_exhausted'}}}
        with self.lock:
            slot = self.slot
            self.slot += 1
            if slot >= len(self.config['slots']):
                raise RuntimeError('Finite RPC slots exhausted')
        capability = self.config['slots'][slot]
        payload = json.dumps({'body':body,'role':role,'run_id':run_id,'seed':42,
                              'requested_model':requested_model}).encode()
        request = urllib.request.Request(capability['put'],data=payload,method='PUT',
                                         headers={'Content-Type':'application/json'})
        with self.opener.open(request,timeout=30):
            pass
        deadline = time.monotonic()+1500
        while time.monotonic()<deadline:
            try:
                with self.opener.open(capability['get'],timeout=30) as response:
                    result = json.load(response)
                if result['status'] == 429 and result['payload'].get('error',{}).get('code') == 'hard_token_budget_exhausted':
                    self.exhausted.set()
                return result
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise RuntimeError('RPC response read failed') from None
            time.sleep(1)
        raise TimeoutError('RPC response timeout; do not redispatch this slot')


def start(rpc, directory, role, run_id, expected_alias=None, max_requests=None):
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    directory.chmod(0o755)
    path = directory / 'gateway.sock'
    count_lock = threading.Lock()
    request_count = 0
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_GET(self):
            data = b'{"status":"gateway_up"}'
            self.send_response(200 if self.path == '/health' else 404)
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            nonlocal request_count
            try:
                if self.path != '/v1/chat/completions':
                    raise ValueError('Invalid proxy path')
                size = int(self.headers.get('Content-Length','0'))
                if not 0<size<=2000000:
                    raise ValueError('Invalid size')
                body = json.loads(self.rfile.read(size))
                requested_model = body.get('model')
                with count_lock:
                    if max_requests is not None and request_count >= max_requests:
                        raise ValueError('Per-step request limit exhausted')
                    request_count += 1
                legacy = {'gpt-4o','gpt-4o-mini','o3','o3-mini','o4-mini','gpt-5','gpt-5-mini','gpt-5.2'}
                if expected_alias is not None:
                    if requested_model!=expected_alias and requested_model not in legacy:
                        raise ValueError('Model outside frozen role policy')
                    body = {**body,'model':expected_alias}
                envelope = rpc.call(body,role,run_id,requested_model)
            except Exception as e:
                envelope = {'status':502,'payload':{'error':{'code':type(e).__name__}}}
            data = json.dumps(envelope['payload']).encode()
            self.send_response(envelope['status'])
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    server = socketserver.ThreadingUnixStreamServer(str(path),Handler)
    path.chmod(0o666)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server
