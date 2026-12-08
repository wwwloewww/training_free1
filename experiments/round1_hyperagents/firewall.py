"""Trusted post-run guard; snapshot must live outside the sandbox mount."""
import hashlib
from pathlib import Path
import shutil


def snapshot(root):
    result = {}
    total_bytes = 0
    for p in sorted(root.rglob('*')):
        name = p.relative_to(root).as_posix()
        if '.git' in p.relative_to(root).parts:
            continue
        if p.is_symlink():
            raise ValueError('Symlinks forbidden in agent tree: ' + name)
        if p.is_file():
            size = p.stat().st_size
            total_bytes += size
            if size > 1048576 or total_bytes > 20*1048576 or len(result) >= 5000:
                raise ValueError('Candidate source size limit exceeded: ' + name)
            result[name] = (p.read_bytes(), p.stat().st_mode & 0o777)
        elif not p.is_dir():
            raise ValueError('Special files forbidden in agent tree: '+name)
    return result


def enforce(root, original, allowed):
    root = Path(root)
    violations = []
    try:
        current = snapshot(root)
        changed = {name for name in original.keys() | current.keys()
                   if original.get(name) != current.get(name)}
        violations = sorted(changed - set(allowed))
    except ValueError as e:
        violations = [str(e)]
    if violations:
        # Discard the entire candidate, including otherwise allowed edits.
        for p in list(root.iterdir()):
            if p.name == '.git':
                continue
            if p.is_symlink() or p.is_file():
                p.unlink()
            elif p.is_dir():
                shutil.rmtree(p)
        for name, (data, mode) in original.items():
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            dest.chmod(mode)
    return {'accepted': not violations, 'violations': violations,
            'restored': bool(violations)}


def hashes(tree):
    return {name: hashlib.sha256(data).hexdigest() for name, (data, _) in tree.items()}
