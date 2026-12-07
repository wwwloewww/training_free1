"""Bounded rootless CPU container setup. Never starts evolution."""
import json
import atexit
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import re
import tarfile
import sys
import urllib.request

records = []
if Path('containers-stage1a.conf').exists():
    os.environ['CONTAINERS_CONF'] = str(Path('containers-stage1a.conf').resolve())
transfer = json.loads(Path('private-transfer.json').read_text()) if Path('private-transfer.json').exists() else {}


def upload_report():
    if not transfer.get('report_put'):
        return
    report = {'stage':'1A', 'records':records}
    if Path('source-manifest.json').exists():
        report['source_manifest'] = json.loads(Path('source-manifest.json').read_text())
    if Path('Dockerfile.cpu').exists():
        report['active_dockerfile_sha256'] = hashlib.sha256(Path('Dockerfile.cpu').read_bytes()).hexdigest()
    if Path('firewall_report.json').exists():
        report['firewall_report'] = json.loads(Path('firewall_report.json').read_text())
    data = json.dumps(report).encode()
    Path('cpu-setup-report.json').write_bytes(data)
    try:
        request = urllib.request.Request(transfer['report_put'], data=data, method='PUT',
                                         headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(request, timeout=60) as response:
            print('STAGE1A_ROOTLESS ' + json.dumps({'label':'report_upload', 'http_status':response.status,
                  'sha256':hashlib.sha256(data).hexdigest()}), flush=True)
    except Exception as e:
        print('STAGE1A_ROOTLESS ' + json.dumps({'label':'report_upload','error':type(e).__name__}), flush=True)


atexit.register(upload_report)


def run(label, argv, timeout=60):
    try:
        env = dict(os.environ)
        # Platform conda PYTHONHOME breaks the distribution's dnf interpreter.
        if argv[0] in ('dnf', 'yum', 'apt-get'):
            env.pop('PYTHONHOME', None)
            env.pop('PYTHONPATH', None)
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
        if argv[0] == 'podman' and p.returncode and Path('userns_exec.py').exists() and \
                any(s in p.stderr.lower() for s in ('operation not permitted', 'permission denied')):
            first_error = p.stderr[-1000:]
            p = subprocess.run([sys.executable, 'userns_exec.py'] + argv,
                               capture_output=True, text=True, timeout=timeout, env=env)
        else:
            first_error = None
        data = {'label': label, 'exit_code': p.returncode,
                'stdout_tail': p.stdout[-2000:], 'stderr_tail': p.stderr[-1000:]}
        if first_error is not None:
            data.update(fallback='delegated_user_namespace', initial_error=first_error)
    except subprocess.TimeoutExpired as e:
        out, err = e.stdout or b'', e.stderr or b''
        data = {'label':label, 'error':type(e).__name__,
                'stdout_tail':out.decode(errors='replace')[-2000:] if isinstance(out,bytes) else out[-2000:],
                'stderr_tail':err.decode(errors='replace')[-1000:] if isinstance(err,bytes) else err[-1000:]}
    except OSError as e:
        data = {'label': label, 'error': type(e).__name__}
    records.append(data)
    print('STAGE1A_ROOTLESS ' + json.dumps(data), flush=True)
    return data


run('network_namespace', ['unshare', '--user', '--map-root-user', '--net', 'true'])
run('mount_namespace', ['unshare', '--user', '--map-root-user', '--mount', 'true'])
print('STAGE1A_ROOTLESS ' + json.dumps({'label': 'tools', 'uid': os.getuid(),
      'available': {name: bool(shutil.which(name)) for name in
      ('yum', 'dnf', 'apt-get', 'podman', 'buildah', 'newuidmap', 'curl')}}), flush=True)
if shutil.which('dnf'):
    run('install_podman', ['dnf', 'install', '-y', 'podman', 'buildah', 'crun', 'fuse-overlayfs'], 180)
elif shutil.which('yum'):
    run('install_podman', ['yum', 'install', '-y', 'podman', 'buildah', 'crun', 'fuse-overlayfs'], 180)
elif shutil.which('apt-get'):
    run('apt_update', ['apt-get', 'update'], 120)
    run('install_podman', ['apt-get', 'install', '-y', 'podman', 'buildah', 'crun', 'fuse-overlayfs'], 180)
if shutil.which('podman'):
    run('podman_info', ['podman', '--storage-driver=vfs', 'info', '--format=json'], 30)
    base_image = 'docker.io/library/python:3.12-slim'
    if transfer.get('base_get'):
        with urllib.request.urlopen(transfer['base_get'], timeout=60) as response:
            data = response.read()
        assert hashlib.sha256(data).hexdigest() == transfer['base_sha256']
        Path('cpu-base.oci.tar').write_bytes(data)
        loaded = run('load_cpu_base', ['podman', '--storage-driver=vfs', 'load', '-i', 'cpu-base.oci.tar'], 120)
        if loaded.get('exit_code') != 0:
            raise RuntimeError('Verified CPU base could not be loaded')
        base_image = transfer['config_digest']
    if transfer.get('dependencies_get'):
        with urllib.request.urlopen(transfer['dependencies_get'], timeout=60) as response:
            data = response.read()
        assert hashlib.sha256(data).hexdigest() == transfer['dependencies_sha256']
        Path('linux_site.tar.gz').write_bytes(data)
        with tarfile.open('linux_site.tar.gz') as archive:
            for member in archive.getmembers():
                dest = Path(member.name)
                assert not dest.is_absolute() and '..' not in dest.parts and dest.parts[0] == 'linux_site'
                assert member.isfile() or member.isdir(), 'Unsupported archive member'
            archive.extractall('.')
        git = Path(shutil.which('git'))
        Path('git-runtime/bin').mkdir(parents=True, exist_ok=True)
        Path('git-runtime/lib').mkdir(parents=True, exist_ok=True)
        shutil.copy2(git, 'git-runtime/bin/git')
        libs = subprocess.check_output(['ldd',str(git)],text=True)
        for library in re.findall(r'=> (/[^\s]+)', libs):
            name = Path(library).name
            if not name.startswith(('libc.so','libm.so','libpthread.so','libdl.so','librt.so','ld-linux')):
                shutil.copy2(library, Path('git-runtime/lib') / name)
        shutil.copyfile('Dockerfile.offline', 'Dockerfile.cpu')
    if Path('Dockerfile.cpu').exists():
        built = run('build_cpu_image', ['podman', '--storage-driver=vfs', 'build',
                    '--isolation=chroot', '--network=host', '--pull=never',
                    '--build-arg', 'CPU_BASE_IMAGE=' + base_image, '-t', 'trainingfree1-stage1a-cpu',
                    '-f', 'Dockerfile.cpu', '.'], 360)
        if built.get('exit_code') == 0:
            run('image_identity', ['podman','--storage-driver=vfs','image','inspect',
                '--format={{.Id}}','trainingfree1-stage1a-cpu'], 30)
            runtime = run('cpu_image_runtime', ['podman', '--storage-driver=vfs', '--runtime=crun', 'run',
                '--rm', '--network=none', '--read-only', '--cap-drop=ALL',
                '--security-opt=no-new-privileges', '--cgroups=disabled',
                'trainingfree1-stage1a-cpu', 'python', '-c',
                'import pandas,sklearn,litellm,subprocess; subprocess.run(["git","--version"],check=True); print("CPU_IMAGE_IMPORT_OK")'], 60)
            if runtime.get('exit_code') == 0 and Path('container_firewall.py').exists():
                if runtime.get('fallback') == 'delegated_user_namespace':
                    os.environ['TRAININGFREE_ENGINE_USERNS'] = '1'
                run('container_firewall', ['python', 'container_firewall.py'], 120)
