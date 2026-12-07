"""Run a trusted container-engine command in a delegated user/mount namespace.

This adds no capabilities in the parent namespace and requires the kernel to
approve the full UID/GID mapping. Never use this as an agent entry point.
"""
import ctypes
import os
from pathlib import Path
import sys


def unshare(flag):
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.unshare(flag) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def main():
    if len(sys.argv) < 2:
        raise SystemExit('A trusted engine command is required')
    ready_r, ready_w = os.pipe()
    go_r, go_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(ready_r)
        os.close(go_w)
        try:
            unshare(0x10000000)  # CLONE_NEWUSER
            os.write(ready_w, b'1')
            os.close(ready_w)
            if os.read(go_r, 1) != b'1':
                os._exit(1)
            os.close(go_r)
            unshare(0x00020000)  # CLONE_NEWNS
            os.execvp(sys.argv[1], sys.argv[1:])
        except BaseException as e:
            print('USERNS_COMMAND_FAILED ' + type(e).__name__ + ': ' + str(e), flush=True)
            os._exit(1)
    os.close(ready_w)
    os.close(go_r)
    try:
        if os.read(ready_r, 1) != b'1':
            raise RuntimeError('Child user namespace was not created')
        Path(f'/proc/{pid}/uid_map').write_text('0 0 65536\n')
        Path(f'/proc/{pid}/gid_map').write_text('0 0 65536\n')
        os.write(go_w, b'1')
    finally:
        os.close(ready_r)
        os.close(go_w)
    _, status = os.waitpid(pid, 0)
    raise SystemExit(os.waitstatus_to_exitcode(status))


if __name__ == '__main__':
    main()
