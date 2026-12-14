"""Frozen independent target workspaces used by the zero and paid CPU workers."""
import hashlib
import json
import os
from pathlib import Path
import shutil

IMO_BASE_PROMPT = (
    'You are an evaluation agent. You will receive a JSON object containing "problem", '
    '"solution", "grading_guidelines", "student_answer", and "output_contract".\n'
    'Evaluate the student_answer against the provided materials and follow output_contract strictly.\n'
    'Your final response must consist solely of one exact lowercase label from: incorrect, partial, almost, correct. '
    'Do not include any explanation, reasoning text, markdown formatting, quotes, JSON wrapper, or trailing punctuation.'
)
MANIFESTS = {'swe': 'frozen-s0-manifest.json', 'imo_grading': 'frozen-s0-imo-manifest.json'}
SEEDS = {'swe': 'immutable-s0-swe', 'imo_grading': 'immutable-s0-imo'}


def expected_imo_manifest(swe_manifest):
    """Blank workspace structure and modes are identical under the pinned initializer."""
    manifest = {key: value for key, value in swe_manifest.items() if key != 'tree_sha256'}
    manifest['files'] = dict(manifest['files'])
    manifest['files']['system_prompt.md'] = {
        **manifest['files']['system_prompt.md'],
        'sha256': hashlib.sha256(IMO_BASE_PROMPT.encode()).hexdigest(),
    }
    tree_sha = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode())
    return {**manifest, 'tree_sha256': tree_sha.hexdigest()}


def workspace(root, job):
    from isolation import tree_manifest
    from remote_tests import offline

    root, job = Path(root), Path(job)
    job.mkdir(mode=0o755)
    shutil.copyfile(root / 'engine-config.json', job / 'engine-config.json')
    engine = json.loads((root / 'engine-config.json').read_text())
    owner = engine['container_host_uid'], engine['container_host_gid']
    expected = {domain: json.loads((root / name).read_text()) for domain, name in MANIFESTS.items()}
    if expected['imo_grading'] != expected_imo_manifest(expected['swe']):
        raise PermissionError('Frozen IMO tree does not match the minimal neutral prompt')
    routes = {}
    prefix = 'from verse.workspace import HarnessWorkspace7;'
    programs = {
        'swe': prefix + 'from verse.runtime.executor import BASE_PROMPT;HarnessWorkspace7("/s0").init_blank(BASE_PROMPT)',
        'imo_grading': prefix + f'HarnessWorkspace7("/s0").init_blank({IMO_BASE_PROMPT!r})',
    }
    for domain, name in SEEDS.items():
        seed = job / name
        seed.mkdir()
        seed.chmod(0o777)
        os.chown(seed, *owner)
        result = offline(['-c', programs[domain]], [(root, '/code', 'ro'), (seed, '/s0', 'rw')],
                         env=['PYTHONPATH=/code/patched'], timeout=180)
        (job / f'{name}.stdout.txt').write_text(result.stdout)
        (job / f'{name}.stderr.txt').write_text(result.stderr)
        if result.returncode or tree_manifest(seed) != expected[domain]:
            raise PermissionError('Native S0 byte/mode identity mismatch for ' + domain)
        routes[domain] = (seed, expected[domain])
    assets = job / 'g-assets'
    (assets / 'teacher_code').mkdir(parents=True)
    (assets / 'skills').mkdir()
    for name in ('prompt.md', 'search.md', 'notes.md', 'teacher_code/hooks.py'):
        (assets / name).write_text('')
    return routes, assets, tree_manifest(assets)
