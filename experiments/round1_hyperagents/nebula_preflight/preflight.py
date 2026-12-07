"""Bounded CPU-only capability check; no credentials or dataset access."""
import json
import os
import platform
import shutil
import subprocess


def check(argv):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        return {"exit_code": p.returncode, "stdout": p.stdout[:1500],
                "stderr": p.stderr[:500]}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"unavailable": type(e).__name__}


report = {"stage": "1A-preflight-only", "python": platform.python_version(),
          "cpu_count": os.cpu_count(), "gpu_requested": 0,
          "tools": {x: bool(shutil.which(x)) for x in
                    ("docker", "podman", "unshare", "iptables", "git")},
          "docker": check(["docker", "info", "--format", "{{.ServerVersion}}"]),
          "user_namespace": check(["unshare", "--user", "--map-root-user", "true"])}
print("STAGE1A_CPU_PREFLIGHT " + json.dumps(report), flush=True)
