"""Trusted container runner; original TaskAgent and all its imports stay intact."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import http.server
import json
import os
from pathlib import Path
import resource
import socket
import sys
import threading
from sdk_transport import configure_sdk


class Bridge(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        size = int(self.headers.get('Content-Length','0'))
        body = self.rfile.read(size)
        sock = socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        sock.settimeout(4830)
        sock.connect('/proxy/gateway.sock')
        connection = http.client.HTTPConnection('localhost',timeout=4830)
        connection.sock = sock
        connection.request('POST',self.path,body,{'Content-Type':'application/json'})
        response = connection.getresponse()
        data = response.read()
        self.send_response(response.status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        connection.close()


def main():
    resource.setrlimit(resource.RLIMIT_CPU,(1800,1800))
    resource.setrlimit(resource.RLIMIT_AS,(6*1024**3,6*1024**3))
    resource.setrlimit(resource.RLIMIT_NPROC,(256,256))
    resource.setrlimit(resource.RLIMIT_NOFILE,(512,512))
    Path('/tmp/agent-home').mkdir(exist_ok=True)
    os.environ['HOME'] = '/tmp/agent-home'
    config = json.loads(Path('/input/inputs.json').read_text())
    manifest = json.loads(Path('/input/s0-manifest.json').read_text())
    for name,expected in manifest['files_sha256'].items():
        assert hashlib.sha256((Path('/initial')/name).read_bytes()).hexdigest()==expected, name
    server = http.server.ThreadingHTTPServer(('127.0.0.1',8080),Bridge)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    sys.path.insert(0,'/initial')
    configure_sdk()
    from task_agent import TaskAgent
    Path('/output/logs').mkdir(parents=True,exist_ok=True)
    def solve(item):
        try:
            log = '/output/logs/' + hashlib.sha256(item['id'].encode()).hexdigest()+'.md'
            agent = TaskAgent(model='openai/'+config['alias'],chat_history_file=log)
            prediction,_ = agent.forward(item['inputs'])
            return {'id':item['id'],'prediction':prediction,'status':'completed'}
        except Exception as e:
            return {'id':item['id'],'status':'infrastructure_error','error_type':type(e).__name__}
    try:
        concurrency=config.get('max_concurrency',4)
        assert type(concurrency) is int and 1 <= concurrency <= 32
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            results = list(pool.map(solve,config['items']))
        Path('/output/predictions.json').write_text(json.dumps(results))
        print(json.dumps({'requested':len(results),'completed':sum(r['status']=='completed' for r in results)}),flush=True)
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
