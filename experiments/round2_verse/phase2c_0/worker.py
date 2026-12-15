"""Nebula Linux entry for strictly offline evidence generation."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import urllib.request

from evidence import pack


def read(path):
    return json.loads(Path(path).read_bytes())


def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def get(spec):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(spec['get'], timeout=180) as response:
        data = response.read(spec['bytes'] + 1)
    if len(data) != spec['bytes'] or hashlib.sha256(data).hexdigest() != spec['sha256']:
        raise ValueError('Trusted input bytes or SHA changed')
    return data


def put(url, data, mime):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(url, data, {'Content-Type': mime}, method='PUT')
    with opener.open(request, timeout=180) as reply:
        if reply.status not in (200, 201):
            raise RuntimeError('Scoped evidence upload did not succeed')


def main():
    assert sys.platform == 'linux' and os.geteuid() == 0
    assert not any(name in os.environ for name in ('DASHSCOPE_API_KEY', 'OPENAI_API_KEY',
                                                   'ANTHROPIC_API_KEY', 'AWS_SECRET_ACCESS_KEY'))
    root = Path.cwd()
    output = root / 'output'
    output.mkdir()
    cfg = read(root / 'private-offline.json')
    assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0
    operation = cfg['operation']
    sys.path.insert(0, str(root / 'patched'))
    if sys.version_info < (3, 11):
        import tomli
        sys.modules['tomllib'] = tomli
    state = {'status': 'running', 'phase': '2C-0', 'operation': operation, 'model_api_calls': 0,
             'api_tokens': 0, 'model_key_read': False, 'started_unix': time.time()}
    done = threading.Event()
    lock = threading.Lock()

    def heartbeat():
        with lock:
            payload = json.dumps({**state, 'heartbeat_unix': time.time()}).encode()
        put(cfg['status_put'], payload, 'application/json')

    def progress(**fields):
        with lock:
            state.update(fields)
        heartbeat()

    def pulse():
        while not done.wait(30):
            try:
                heartbeat()
            except OSError:
                pass

    def engine_setup():
        progress(step='setup_rootless')
        with (output / 'rootless-setup.log').open('w') as log:
            subprocess.run([sys.executable, 'setup_rootless.py'], check=True, timeout=1500, stdout=log, stderr=log)

    code = 1
    thread = threading.Thread(target=pulse, daemon=True)
    thread.start()
    try:
        heartbeat()
        manifest = read(root / 'source-manifest.json')
        for name, digest in manifest['files'].items():
            source = root / name
            if hashlib.sha256(source.read_bytes()).hexdigest() != digest:
                raise PermissionError('Worker source manifest mismatch')
        (output / 'reviewed-source-manifest.json').write_bytes((root / 'source-manifest.json').read_bytes())
        if operation == 'id110_sources':
            from source_lookup import resolve
            resolve(root, output, cfg)
        elif operation == 'forensics_and_tests':
            engine_setup()
            from forensics import run
            run(root, output, cfg, progress)
        elif operation == 'id110_compatibility':
            engine_setup()
            from compatibility import run
            run(root, output, cfg, progress)
        elif operation == 'oss_cli_readback_probe':
            from readback import probe
            probe(root, output, cfg)
        else:
            raise PermissionError('Unapproved Phase 2C-0 operation')
        code = 0
    except BaseException as error:
        # Archive individual diagnostics privately. Never include a private URL,
        # task text, test output, or task identifier in the public status.
        import traceback
        (output / 'failure.private.log').write_text(traceback.format_exc())
        state.update(error_type=type(error).__name__)
    finally:
        done.set()
        thread.join(timeout=15)
        if (root / 'engine-namespace.json').exists():
            from engine_ns import stop
            try:
                stop(root)
                state['engine_namespace_stopped'] = True
            except BaseException as error:
                code = 1
                state['cleanup_error_type'] = type(error).__name__
        state.update(status='completed' if code == 0 else 'failed', exit_code=code, finished_unix=time.time())
        write(output / 'worker_summary.json', state)
        payload, artifact = pack(output)
        put(cfg['results_put'], payload, 'application/octet-stream')
        state.update(terminal=True, artifact=artifact)
        heartbeat()
    return code


if __name__ == '__main__':
    raise SystemExit(main())
