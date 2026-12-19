"""Nebula Linux entry for Seed 42 frozen swap."""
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


def put(url, data, mime, *, immutable=False):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    headers={'Content-Type':mime}
    if immutable:headers['x-oss-forbid-overwrite']='true'
    request=urllib.request.Request(url,data,headers,method='PUT')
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
    assert cfg['model_calls_allowed'] is True and cfg['hard_token_budget'] == 25000000
    operation = cfg['operation']
    sys.path.insert(0, str(root / 'patched'))
    if sys.version_info < (3, 11):
        import tomli
        sys.modules['tomllib'] = tomli
    state = {'status': 'running', 'phase': operation, 'operation': operation, 'model_api_calls': 0,
             'api_tokens': 0, 'model_key_read': False, 'started_unix': time.time()}
    done = threading.Event()
    lock = threading.Lock()

    def heartbeat():
        with lock:
            if (output/"provider/usage.json").is_file():state.update(read(output/"provider/usage.json"))
            payload = json.dumps({**state, 'heartbeat_unix': time.time()}).encode()
        for attempt in range(3):
            try:
                put(cfg['status_put'],payload,'application/json')
                return
            except OSError:
                if attempt==2:raise
                time.sleep(2)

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
        assert operation=='phase2c_2_cell2_imo_swap'
        os.umask(0o022)
        output.chmod(0o755)
        engine_setup()
        from engine import run
        run(root,output,cfg,progress)
        code = 0
    except BaseException as error:
        # Archive individual diagnostics privately. Never include a private URL,
        # task text, test output, or task identifier in the public status.
        import traceback
        write(output/'failure.json',[dict(file=Path(f.filename).name,line=f.lineno,function=f.name) for f in traceback.extract_tb(error.__traceback__)])
        state.update(error_type=type(error).__name__,frames=read(output/'failure.json'))
        print(json.dumps(dict(step=state.get('step'),error=state['error_type'],frames=state['frames'])),file=sys.stderr,flush=True)
        try:heartbeat()
        except Exception:pass
    finally:
        done.set()
        thread.join()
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
        # Preserve the primary outcome even if packaging or the final upload fails.
        state.update(archive='pending')
        try:
            heartbeat()
        except OSError:
            pass
        try:
            payload, artifact = pack(output)
            put(cfg['results_put'], payload, 'application/octet-stream',immutable=True)
        except Exception as failure:
            state.update(archive='failed',archive_error=type(failure).__name__,archive_http=getattr(failure,'code',None))
            try:heartbeat()
            except Exception:pass
            raise
        state.update(archive='uploaded')
        state.update(terminal=True, artifact=artifact)
        heartbeat()
    return code


if __name__ == '__main__':
    raise SystemExit(main())
