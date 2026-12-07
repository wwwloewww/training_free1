"""Bounded rootless CPU container setup. Never starts evolution."""
import json
import os
from pathlib import Path
import shutil
import subprocess


def run(label, argv, timeout=60):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        data = {'label': label, 'exit_code': p.returncode,
                'stdout_tail': p.stdout[-2000:], 'stderr_tail': p.stderr[-1000:]}
    except (OSError, subprocess.TimeoutExpired) as e:
        data = {'label': label, 'error': type(e).__name__}
    print('STAGE1A_ROOTLESS ' + json.dumps(data), flush=True)
    return data


run('network_namespace', ['unshare', '--user', '--map-root-user', '--net', 'true'])
run('mount_namespace', ['unshare', '--user', '--map-root-user', '--mount', 'true'])
print('STAGE1A_ROOTLESS ' + json.dumps({'label': 'tools', 'uid': os.getuid(),
      'available': {name: bool(shutil.which(name)) for name in
      ('yum', 'dnf', 'apt-get', 'podman', 'buildah', 'newuidmap', 'curl')}}), flush=True)
if shutil.which('dnf'):
    run('install_podman', ['dnf', 'install', '-y', 'podman', 'buildah', 'fuse-overlayfs'], 180)
elif shutil.which('yum'):
    run('install_podman', ['yum', 'install', '-y', 'podman', 'buildah', 'fuse-overlayfs'], 180)
elif shutil.which('apt-get'):
    run('apt_update', ['apt-get', 'update'], 120)
    run('install_podman', ['apt-get', 'install', '-y', 'podman', 'buildah', 'fuse-overlayfs'], 180)
if shutil.which('podman'):
    run('podman_info', ['podman', '--storage-driver=vfs', 'info', '--format=json'], 30)
