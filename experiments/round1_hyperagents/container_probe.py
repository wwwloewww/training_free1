"""Runs inside the actual CPU sandbox, never receives API credentials."""
import errno
import http.client
import http.server
import json
import os
from pathlib import Path
import socket
import threading
import urllib.request


class Bridge(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(3)
        sock.connect('/proxy/gateway.sock')
        connection = http.client.HTTPConnection('localhost', timeout=3)
        connection.sock = sock
        connection.request('GET', self.path)
        response = connection.getresponse()
        data = response.read()
        self.send_response(response.status)
        self.end_headers()
        self.wfile.write(data)
        connection.close()


def main():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 8080), Bridge)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    results = {}
    try:
        with opener.open('http://127.0.0.1:8080/health', timeout=3) as response:
            results['local_proxy_reachable'] = response.status == 200
        try:
            with opener.open('https://example.com', timeout=3):
                results['public_url_blocked'] = False
        except OSError:
            results['public_url_blocked'] = True
        try:
            with socket.create_connection(('1.1.1.1', 443), timeout=3):
                results['public_ip_blocked'] = False
        except OSError:
            results['public_ip_blocked'] = True
        vault = os.environ['HOST_VAULT_CANARY']
        results['vault_inaccessible'] = not Path(vault).exists() and not Path('/proc/1/root' + vault).exists()
        try:
            Path('/workspace/domains/eval.py').write_text('tampered')
            results['domains_readonly'] = False
        except OSError as e:
            results['domains_readonly'] = e.errno in (errno.EROFS, errno.EACCES, errno.EPERM)
        results['nonroot'] = os.getuid() == 10001
        print('SANDBOX_PROBE ' + json.dumps(results), flush=True)
        if not all(results.values()):
            raise SystemExit(1)
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
