"""Synthetic Stage 1A API probes through a local ledger HTTP gateway.

This restricted gateway accepts only probe messages, not general agent traffic.
It must not be used to claim the evolution proxy is ready.
"""
import concurrent.futures
import http.server
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import urllib.error
import urllib.request
from infra.proxy.ledger import BudgetExhausted, Ledger


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    config = json.loads(Path(os.environ['BAILIAN_CONFIG']).read_text())
    credential = config['credential']
    key = os.environ.get('DASHSCOPE_API_KEY')
    if not key:
        secret = subprocess.run(['/usr/bin/security', 'find-generic-password', '-s',
                                 credential['service'], '-a', credential['account'], '-w'],
                                capture_output=True, text=True, timeout=20)
        if secret.returncode:
            raise RuntimeError('Keychain credential unavailable')
        key = secret.stdout.strip()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    work = Path('work/probe')
    work.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    # Reserve the entire conservative context bound before each tiny synthetic
    # request. Unknown HTTP outcomes retain this reservation across restarts.
    ledger = Ledger(str(work / 'ledger.sqlite'), 49000000)

    def upstream(path, data=None):
        request = urllib.request.Request(config['base_url'].rstrip('/') + path,
                  data=None if data is None else json.dumps(data).encode(),
                  headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        with opener.open(request, timeout=120) as response:
            return json.load(response)

    models = upstream('/models')
    ids = [x['id'] for x in models['data']]
    preferred = {'qwen': ['qwen4-max', 'qwen3.6-plus', 'qwen-plus', 'qwen-max', 'qwen-turbo'],
                 'deepseek': ['deepseek-v4-pro', 'deepseek-v3.2', 'deepseek-v3'],
                 'glm': ['glm-5', 'glm-4.7', 'glm-4.6'],
                 'minimax': ['MiniMax-M2.5', 'MiniMax-M2.1', 'minimax-m2.5']}
    selected = {}
    for family, candidates in preferred.items():
        available = [x for x in candidates if x in ids]
        if not available:
            available = [x for x in ids if family.lower() in x.lower()]
        selected[family] = available[:2 if family == 'qwen' else 1]

    class Gateway(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            status, result = 500, {'error': 'internal'}
            try:
                if self.path != '/v1/chat/completions':
                    raise ValueError('Invalid route')
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 32768:
                    raise ValueError('Probe body too large')
                body = json.loads(self.rfile.read(length))
                if set(body) != {'model', 'messages', 'max_tokens'} or body['max_tokens'] != 256:
                    raise ValueError('Restricted probe request')
                if body['model'] not in ids:
                    raise ValueError('Unlisted model')
                with lock:
                    rid = ledger.reserve(2000000, {'run_id': 'stage1a-api-probe', 'seed': 42,
                              'stage': '1A', 'role': 'solver_task', 'model': body['model']})
                start = time.monotonic()
                response = upstream('/chat/completions', body)
                with lock:
                    ledger.settle(rid, response['usage'])
                result = {'usage': response['usage'], 'latency_ms': round((time.monotonic()-start)*1000),
                          'model': response.get('model'), 'finish_reason': response['choices'][0].get('finish_reason')}
                status = 200
            except BudgetExhausted:
                status, result = 429, {'error': 'hard_token_budget_exhausted'}
            except urllib.error.HTTPError as e:
                status, result = 502, {'error': 'upstream_http', 'status': e.code}
            except Exception as e:
                status, result = 502, {'error': type(e).__name__}
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())

    # sqlite connection access is serialized, but created/used on gateway threads.
    ledger.db.close()
    import sqlite3
    ledger.db = sqlite3.connect(str(work / 'ledger.sqlite'), timeout=30,
                               isolation_level=None, check_same_thread=False)
    ledger.db.execute('PRAGMA synchronous=FULL')
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Gateway)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    records = []
    def call(model, repeat):
        prefix = 'This is a synthetic network and cache probe. ' * 120
        body = {'model': model, 'messages': [{'role':'user','content':prefix + '\nReply OK only.'}], 'max_tokens':256}
        request = urllib.request.Request(f'http://127.0.0.1:{server.server_port}/v1/chat/completions',
                                         data=json.dumps(body).encode(), headers={'Content-Type':'application/json'})
        try:
            with opener.open(request, timeout=130) as response:
                return dict(model_id=model, repeat=repeat, success=True, **json.load(response))
        except urllib.error.HTTPError as e:
            try:
                error = json.load(e)
            except (ValueError, UnicodeError):
                error = {'error': 'non_json_http_error', 'status': e.code}
            return dict(model_id=model, repeat=repeat, success=False, **error)
    try:
        for family, candidates in selected.items():
            for model in candidates:
                records.append(dict(family=family, **call(model, 0)))
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    records.extend(dict(family=family, **r) for r in pool.map(lambda i: call(model, i), (1, 2)))
        out = Path('results/round1/stage1a_smoke')
        out.mkdir(parents=True, exist_ok=True)
        report = {'status': 'probe_only_not_stage1a_acceptance', 'available_models': ids,
                  'selected_candidates': selected, 'requests': records,
                  'ledger': ledger.export(), 'budget': 49000000}
        (out / 'bailian_probe.json').write_text(json.dumps(report, indent=2))
        print(json.dumps({'models_listed':len(ids),'requests':len(records),
                          'successes':sum(r['success'] for r in records)}))
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
