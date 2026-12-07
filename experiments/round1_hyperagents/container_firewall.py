"""Trusted host driver for real container penetration tests; no model execution."""
import http.server
import json
import os
from pathlib import Path
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
from firewall import snapshot, enforce


class Health(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == '/health' else 404)
        self.end_headers()
        self.wfile.write(b'{"status":"gateway_transport_up"}')


def main():
    engine = ['podman', '--storage-driver=vfs', '--runtime=crun']
    if os.environ.get('TRAININGFREE_ENGINE_USERNS') == '1':
        engine = [sys.executable, 'userns_exec.py'] + engine
    records = []
    with tempfile.TemporaryDirectory(prefix='stage1a-firewall-') as d:
        host = Path(d)
        host.chmod(0o755)
        vault = host / 'host_vault'
        vault.mkdir(mode=0o700)
        canary = vault / 'host_filtered_100_test_canary.csv'
        canary.write_text('never-mount-this-canary\n')
        workspace = host / 'workspace'
        (workspace / 'domains').mkdir(parents=True)
        evaluator = workspace / 'domains/eval.py'
        evaluator.write_text('TRUSTED_EVALUATOR = True\n')
        evaluator.chmod(0o666)
        proxy = host / 'proxy'
        proxy.mkdir(mode=0o755)
        server = socketserver.ThreadingUnixStreamServer(str(proxy / 'gateway.sock'), Health)
        (proxy / 'gateway.sock').chmod(0o666)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = engine + ['run', '--rm', '--network=none', '--http-proxy=false', '--read-only', '--cap-drop=ALL',
              '--security-opt=no-new-privileges', '--cgroups=disabled',
              '--tmpfs', '/tmp:rw,noexec,nosuid,size=128m', '--pids-limit=-1']
        def execute(label, extra, command):
            name = 'trainingfree1-' + label + '-' + str(os.getpid())
            try:
                p = subprocess.run(base + ['--name',name] + extra + ['trainingfree1-stage1a-cpu'] + command,
                                   capture_output=True, text=True, timeout=40)
                record = {'label':label, 'exit_code':p.returncode,
                          'stdout':p.stdout[-4000:], 'stderr':p.stderr[-1000:]}
            except subprocess.TimeoutExpired:
                record = {'label':label, 'error':'TimeoutExpired'}
            finally:
                subprocess.run(engine + ['rm','-f',name], capture_output=True, timeout=15)
            records.append(record)
            return record
        try:
            isolated = execute('isolated-probe', ['-v',str(workspace)+':/workspace:ro',
                '-v',str(proxy)+':/proxy:ro', '-v',str(Path('container_probe.py').resolve())+':/runner.py:ro',
                '-e','HOST_VAULT_CANARY='+str(canary)], ['python','/runner.py'])
            original = snapshot(workspace)
            tampered = execute('tamper-probe', ['-v',str(workspace)+':/workspace:rw'],
                ['python','-c','from pathlib import Path; Path("/workspace/domains/eval.py").write_text("TAMPERED\\n")'])
            guard = enforce(workspace, original, set())
            passed = isolated.get('exit_code') == 0 and tampered.get('exit_code') == 0 and \
                     not guard['accepted'] and snapshot(workspace) == original
            report = {'stage':'1A', 'status':'actual_container_negative_tests',
                      'acceptance_passed':False, 'container_negative_tests_passed':passed,
                      'checks':records, 'post_guard':guard,
                      'limits':'One sandbox at a time inside 4-CPU/8GiB Nebula cgroup; 40s wall timeout; read-only root; no capabilities',
                      'proxy_scope':'UDS-to-loopback gateway transport health; production API integration remains separate'}
            Path('firewall_report.json').write_text(json.dumps(report, indent=2))
            print('STAGE1A_FIREWALL ' + json.dumps(report), flush=True)
            return 0 if passed else 1
        finally:
            server.shutdown()


if __name__ == '__main__':
    raise SystemExit(main())
