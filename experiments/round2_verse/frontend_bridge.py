"""Read-only actor frontend: loopback Chat -> one mounted role UDS, no provider key."""
import http.client
import http.server
import socket
import threading

class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self,path):super().__init__('localhost',timeout=5100);self.path=path
    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.sock.settimeout(self.timeout);self.sock.connect(self.path)


def start(path):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            if self.path!='/v1/chat/completions':self.send_error(404);return
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=8000000:self.send_error(400);return
            conn=UnixHTTPConnection(path)
            try:
                conn.request('POST',self.path,body=self.rfile.read(n),headers={'Content-Type':'application/json','Authorization':self.headers.get('Authorization','')})
                response=conn.getresponse();body=response.read();self.send_response(response.status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            finally:conn.close()
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    return server,thread
