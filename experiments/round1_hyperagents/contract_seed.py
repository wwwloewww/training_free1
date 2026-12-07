"""Build the separately identified Rev2 seed; never overwrite official S0."""
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
CONTRACT_DIRECTORY = 'work/s0_contract_v2'
LABELS = {'paper_review': ['accept', 'reject'],
          'imo_grading': ['incorrect', 'partial', 'almost', 'correct']}
ANCHOR = '        new_msg_history = chat_with_agent(instruction, model=self.model, msg_history=[], logging=self.log)'
ADDITION = '''        output_values = {
            'paper_review': ('accept', 'reject'),
            'imo_grading': ('incorrect', 'partial', 'almost', 'correct'),
        }
        instruction += f'\\nThe JSON field "response" must be a string with one of these values: {output_values[domain]}.'
        instruction += '\\nEnclose the JSON object in <json> and </json> tags. Do not return an unwrapped JSON object.'
'''


def transform(source):
    assert source.count(ANCHOR) == 1
    return source.replace(ANCHOR, ADDITION + ANCHOR)


def main():
    original = ROOT / 'work/s0_pristine'
    official_manifest = json.loads((ROOT / 'results/round1/stage1a_smoke/s0_source_manifest.json').read_text())
    for name, digest in official_manifest['files_sha256'].items():
        assert hashlib.sha256((original / name).read_bytes()).hexdigest() == digest, name
    target = ROOT / CONTRACT_DIRECTORY
    expected = {name: (original / name).read_bytes() for name in official_manifest['files_sha256']}
    expected['task_agent.py'] = transform(expected['task_agent.py'].decode()).encode()
    if target.exists():
        assert {p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()} == set(expected)
        assert all((target / name).read_bytes() == data for name, data in expected.items())
    else:
        shutil.copytree(original, target)
        (target / 'task_agent.py').write_bytes(expected['task_agent.py'])
    files = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(expected.items())}
    result = {'seed': 'S0_contract', 'contract_revision': 'v2_explicit_official_wrapper',
              'official_seed': 'S0_official', 'revision': 'Stage1A-Rev2',
              'upstream_commit': official_manifest['upstream_commit'], 'files_sha256': files,
              'source_collection_sha256': hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
              'only_modified_file': 'task_agent.py', 'legal_values': LABELS,
              'output_field': 'response', 'evaluator_modified': False,
              'official_manifest_sha256': hashlib.sha256(json.dumps(official_manifest, sort_keys=True).encode()).hexdigest()}
    output = ROOT / 'results/round1/stage1a_rev2'
    output.mkdir(exist_ok=True)
    (output / 's0_contract_manifest.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'seed': result['seed'], 'source_collection_sha256': result['source_collection_sha256'],
                      'source_files': len(files), 'only_modified_file': 'task_agent.py'}))


if __name__ == '__main__':
    main()
