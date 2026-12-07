"""Materialize pristine solver/runtime bytes without upstream .git or data."""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
SHA = '59a68f672dfb92c74aeb7e61535d776fb36e172d'


def main():
    upstream = ROOT / 'external/HyperAgents'
    names = subprocess.check_output(['git', '-C', str(upstream), 'ls-tree', '-r', '--name-only', SHA], text=True).splitlines()
    selected = [n for n in names if n == 'task_agent.py' or
                (n.endswith('.py') and n.startswith(('agent/', 'utils/')))]
    target = ROOT / 'work/s0_pristine'
    records = {}
    for name in selected:
        data = subprocess.check_output(['git', '-C', str(upstream), 'show', f'{SHA}:{name}'])
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            assert dest.read_bytes() == data, 'Existing S0 mutated: ' + name
        else:
            dest.write_bytes(data)
        records[name] = hashlib.sha256(data).hexdigest()
    manifest = {'upstream_commit': SHA, 'files_sha256': records,
                'status': 'pristine_source_only_runtime_image_not_yet_verified',
                'scope': 'TaskAgent plus all upstream agent/ and utils/ Python sources'}
    (ROOT / 'results/round1/stage1a_smoke/s0_source_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print('Pristine source files:', len(records))


if __name__ == '__main__':
    main()
