"""Host-only, one-capability UDS service for model transport and scoped tools."""
from pathlib import Path
import hmac
import http.server
import json
import socketserver
import threading
from .broker import Rejected
from .budget import BudgetStop


def start_role_server(path, broker, capability, tool_handler):
    path=Path(path)
    if path.exists():raise ValueError('Never reuse a role socket')
    expected_role=broker.role_for(capability)
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            status=500;result={'error':'internal_error'}
            try:
                token=self.headers.get('Authorization','').removeprefix('Bearer ')
                if not hmac.compare_digest(token,capability) or broker.role_for(token)!=expected_role:
                    raise Rejected('Wrong role/socket capability')
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=8000000:raise Rejected('Wire size boundary')
                body=json.loads(self.rfile.read(length))
                if self.path=='/v1/chat/completions':
                    result=broker.dispatch(token,body)
                elif self.path=='/v1/tools':
                    if not isinstance(body,dict) or set(body)!={'tool','arguments'} or not isinstance(body['tool'],str) or not isinstance(body['arguments'],dict):
                        raise Rejected('Invalid scoped tool request')
                    result={'result':tool_handler(expected_role,body['tool'],body['arguments'])}
                else:raise Rejected('Unknown endpoint')
                status=200
            except BudgetStop:status=402;result={'error':'hard_token_budget_stop'}
            except (ValueError,KeyError,TypeError,PermissionError):status=400;result={'error':'role_or_tool_contract_rejected'}
            except Exception as error:status=503;result={'error':'infrastructure_stop','error_type':type(error).__name__}
            data=json.dumps(result).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    class Server(socketserver.ThreadingUnixStreamServer):daemon_threads=True
    server=Server(str(path),Handler);path.chmod(0o666)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    return server,thread
