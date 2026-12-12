"""Trusted host-only metering endpoint and authorization-guarded Bailian transport.

The provider is unreachable under Phase2A authorization. The same request shape
is exercised with OfflineBroker synthetic fixtures. Never mounted into optimizer
or executor containers; only the role-specific UDS is exposed to the frontend.
"""
from pathlib import Path
import http.server
import json
import socketserver
import threading
import urllib.error
import urllib.parse
import urllib.request
from adapter import NoRedirect
from broker import Rejected
from infra.proxy.ledger import BudgetExhausted

class BailianProvider:
    synthetic_fixture=False
    def __init__(self,authorization,base_url,key_supplier):
        if authorization.get('verse_remote_api_authorized') is not True or authorization.get('model_calls_allowed') is not True or authorization.get('phase')!='2B-approved':
            raise PermissionError('PHASE2A_ZERO_API_NO_CREDENTIAL_READ')
        url=urllib.parse.urlsplit(base_url)
        if url.scheme!='https' or url.username or url.password or url.query or url.fragment:
            raise ValueError('Explicit audited TLS business-space endpoint required')
        self.url=base_url.rstrip('/')+'/chat/completions'
        self.key=key_supplier()
        if not self.key:raise ValueError('Missing host-only provider credential')
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
    def __call__(self,body):
        from infra.proxy.streaming import collect_sse
        import time
        # No SDK, fallback, retry loop or redirects. Unknowns stay charged in the
        # owning broker ledger; this transport never cancels/resets reservations.
        data={**body,'stream':True,'stream_options':{'include_usage':True}}
        req=urllib.request.Request(self.url,data=json.dumps(data).encode(),method='POST',headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json','Connection':'close'})
        started=time.monotonic()
        with self.opener.open(req,timeout=600) as response:
            return collect_sse(response,max_seconds=3600,started=started)


def start_uds(path,broker):
    path=Path(path)
    if path.exists():raise ValueError('Never reuse an unknown role socket')
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            status=500;result={'error':'broker_request_failed'}
            try:
                if self.path!='/v1/chat/completions':raise Rejected('unknown_endpoint')
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=8000000:raise Rejected('wire_size_limit')
                body=json.loads(self.rfile.read(n));cap=self.headers.get('Authorization','').removeprefix('Bearer ')
                result=broker.dispatch(cap,body);status=200
            except BudgetExhausted:status=402;result={'error':'hard_token_budget_exhausted'}
            except (ValueError,KeyError,TypeError):status=400;result={'error':'frozen_proxy_policy_rejection'}
            except Exception:status=503;result={'error':'infrastructure_stopped_unknown_reservation_retained'}
            payload=json.dumps(result).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads=True
    server=Server(str(path),Handler);path.chmod(0o666)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    return server,thread
