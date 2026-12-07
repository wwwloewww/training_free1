"""Package verified Linux wheels as an offline CPU build artifact."""
import hashlib
import json
from pathlib import Path
import tarfile


def main():
    source = Path('work/linux_site')
    for path in source.rglob('*.so'):
        header = path.read_bytes()[:20]
        assert header[:4] == b'\x7fELF' and header[18:20] == b'\x3e\x00', str(path)
    packages = {}
    for path in source.glob('*.dist-info/WHEEL'):
        assert not any(s in path.read_text() for s in ('macosx','win_amd64','win32')), str(path)
        metadata = (path.parent / 'METADATA').read_text()
        name = next(s[6:] for s in metadata.splitlines() if s.startswith('Name: '))
        version = next(s[9:] for s in metadata.splitlines() if s.startswith('Version: '))
        packages[name] = version
    assert packages and not any('cuda' in name.lower() or name.lower() == 'torch' for name in packages)
    for path in (source / 'bin').glob('*') if (source / 'bin').exists() else []:
        if path.is_file() and path.read_bytes().startswith(b'#!'):
            data = path.read_bytes().split(b'\n',1)
            path.write_bytes(b'#!/usr/local/bin/python3.12\n' + data[1])
    target = Path('work/cpu_base/linux_site.tar.gz')
    with tarfile.open(target, 'w:gz') as archive:
        archive.add(source, arcname='linux_site')
    report = {'platform':'linux/amd64', 'python':'3.12', 'packages':packages,
              'archive_bytes':target.stat().st_size, 'archive_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),
              'lock_sha256':hashlib.sha256(Path('experiments/round1_hyperagents/requirements-cpu.lock').read_bytes()).hexdigest()}
    Path('work/cpu_base/dependencies.json').write_text(json.dumps(report, indent=2))
    Path('results/round1/stage1a_smoke/cpu_dependencies.json').write_text(json.dumps(report, indent=2))
    print(json.dumps({'packages':len(packages), 'archive_bytes':report['archive_bytes'], 'sha256':report['archive_sha256']}))


if __name__ == '__main__':
    main()
