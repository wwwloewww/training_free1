"""Real installed Linux SDK, synthetic loopback HTTP only; no provider calls."""
import http.server
import json
import threading
import litellm
from sdk_transport import configure_sdk

calls=[]
class Fixture(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        calls.append(body)
        failed=len(calls)>1
        value={'error':{'message':'synthetic failure','type':'server_error','code':'fixture'}} if failed else {
            'id':'fixture','object':'chat.completion','created':0,'model':'solver_qwen',
            'choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':'OK'}}],
            'usage':{'prompt_tokens':2,'completion_tokens':1,'total_tokens':3}}
        data=json.dumps(value).encode()
        self.send_response(503 if failed else 200);self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)

server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Fixture)
threading.Thread(target=server.serve_forever,daemon=True).start()
configure_sdk()
body={'model':'openai/solver_qwen','messages':[{'role':'user','content':'synthetic fixture'}],
      'api_base':'http://127.0.0.1:'+str(server.server_port)+'/v1','api_key':'fixture-only',
      'temperature':0,'max_tokens':16384}
try:
    result=litellm.completion(**body)
    assert result.choices[0].message.content=='OK' and len(calls)==1
    try:litellm.completion(**body)
    except Exception:pass
    else:raise AssertionError('Expected synthetic SDK error')
    assert len(calls)==2,'SDK retried a failed request'
    assert set(calls[0])<={'model','messages','temperature','max_tokens','stream'}
    assert calls[0]['max_tokens']==16384 and calls[0]['temperature']==0
    print('SDK_TRANSPORT '+json.dumps({'passed':True,'synthetic_http_requests':2,
        'automatic_retries':0,'provider_calls':0,'model_parameters_unchanged':True,'client_timeout_seconds':5100}))
finally:
    server.shutdown();server.server_close()
