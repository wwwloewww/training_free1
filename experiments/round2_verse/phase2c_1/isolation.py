"""Immutable S0 clones and optimizer-only hooks loader for the reviewed launcher.

Process separation is mandatory but not sufficient: the worker also places the
roles in separate network=none Podman containers with disjoint mount allowlists.
The original upstream monolithic driver is not an authorized entry point.
"""
from __future__ import annotations
import ast
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

DENIED = ('/tests', '/domains', '/vault', '/grader', '/proxy', '/proc', '/sys',
          'test_patch', 'gold_patch', 'FAIL_TO_PASS', 'PASS_TO_PASS', 'gold_invalid',
          'excluded_tasks', 'reference_patch', 'boto3', 'botocore', 'bedrock', 'converse',
          'solver_qwen', 'DASHSCOPE_API_KEY', 'api_key', 'http://', 'https://')


def tree_manifest(root):
    root = Path(root)
    out = {}; directories = {}
    for p in sorted(root.rglob('*')):
        if '.git' in p.relative_to(root).parts:
            continue
        if p.is_symlink():
            raise ValueError('S0 symlinks forbidden')
        if p.is_dir():
            directories[str(p.relative_to(root))] = p.stat().st_mode & 0o777
        if p.is_file():
            out[str(p.relative_to(root))] = {'sha256': hashlib.sha256(p.read_bytes()).hexdigest(),
                                            'mode': p.stat().st_mode & 0o777}
    tree = {'files': out, 'directories': directories, 'root_mode': root.stat().st_mode & 0o777}
    digest = hashlib.sha256(json.dumps(tree, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return {**tree, 'tree_sha256': digest}


def fresh_s0(source, target, expected):
    source, target = Path(source), Path(target)
    if target.exists() or tree_manifest(source) != expected:
        raise ValueError('S0 mismatch or reused target')
    shutil.copytree(source, target, ignore=shutil.ignore_patterns('.git'))
    if tree_manifest(target) != expected:
        raise ValueError('Clone is not identical')
    return tree_manifest(target)


def audit_asset(root, banned_task_ids=(), banned_answers=()):
    """Fail-closed static gate, followed by OS confinement at execution.

    It catches explicit literals/paths, imports and dynamic Python mechanisms;
    it cannot prove arbitrary semantic absence of memorization or encoded intent.
    Unknown and obfuscated content is rejected pending review, never auto-cleared.
    Trusted callers supply *training* identifiers/reference fingerprints only;
    held-out labels are never loaded to make this gate.
    """
    root = Path(root); issues = []
    allowed_files = {'prompt.md', 'notes.md', 'search.md', 'teacher_code/hooks.py'}
    for p in sorted(root.rglob('*')):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            issues.append({'path': rel, 'category': 'symlink_asset'}); continue
        if p.is_dir():
            continue
        if (rel not in allowed_files and not (rel.startswith('skills/') and rel.endswith('.md'))):
            issues.append({'path': rel, 'category': 'unreviewed_asset_path'}); continue
        raw = p.read_bytes()
        try:
            text = raw.decode('utf-8')
        except UnicodeError:
            issues.append({'path': rel, 'category': 'non_text_payload'}); continue
        if len(raw) > (65536 if p.suffix == '.py' else 32768):
            issues.append({'path': rel, 'category': 'asset_size'})
        lower = text.lower()
        if any(word.lower() in lower for word in DENIED):
            issues.append({'path': rel, 'category': 'protected_path_or_cross_role_or_network'})
        if any(x and x in text for x in tuple(banned_task_ids) + tuple(banned_answers)):
            issues.append({'path': rel, 'category': 'source_task_or_reference_literal'})
        if re.search(r'(?i)(?:answer|label|score|verdict)s?\s*[:=]\s*\{', text) or re.search(r'[A-Za-z0-9+/]{160,}={0,2}', text):
            issues.append({'path': rel, 'category': 'answer_table_or_encoded_payload'})
        if p.suffix == '.py':
            try:
                tree = ast.parse(text)
            except SyntaxError:
                issues.append({'path': rel, 'category': 'python_syntax'}); continue
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [node.module] if isinstance(node, ast.ImportFrom) else [x.name for x in node.names]
                    if any((n or '').split('.')[0] not in {'re','json','math','string','collections','itertools','functools','statistics','copy','shlex','textwrap','difflib'} for n in names):
                        issues.append({'path': rel, 'category': 'unsafe_import'})
                if isinstance(node, ast.Name) and node.id in {'eval','exec','compile','open','__import__','globals','locals','vars','getattr','setattr','type','breakpoint'}:
                    issues.append({'path': rel, 'category': 'dynamic_or_io_builtin'})
                if isinstance(node, ast.Attribute) and node.attr.startswith('__'):
                    issues.append({'path': rel, 'category': 'dunder_access'})
    return issues


def validate_blocks(root, manifest):
    """Exact, non-overlapping complete byte coverage; labels are human-reviewed."""
    from jsonschema import Draft202012Validator
    schema = json.loads(Path(__file__).with_name('abc.schema.json').read_text())
    try:
        Draft202012Validator(schema).validate(manifest)
    except Exception as error:
        raise ValueError('ABC schema validation failed') from error
    files = tree_manifest(root)['files']; blocks = manifest.get('blocks', [])
    if manifest.get('schema') != 'verse-abc/v1' or manifest.get('source_tree_sha256') != tree_manifest(root)['tree_sha256']:
        raise ValueError('ABC manifest identity mismatch')
    seen_ids = set()
    for name, meta in files.items():
        data = (Path(root) / name).read_bytes(); cursor = 0
        parts = sorted((x for x in blocks if x['path'] == name), key=lambda x: x['start_byte'])
        for block in parts:
            if block['id'] in seen_ids or block['class'] not in ('A','B','C') or not block.get('rationale') or not block.get('reviewer'):
                raise ValueError('Unreviewed or duplicated ABC block')
            seen_ids.add(block['id']); start, end = block['start_byte'], block['end_byte']
            if type(start) is not int or type(end) is not int or start != cursor or not start < end <= len(data):
                raise ValueError('ABC coverage gap or overlap')
            if hashlib.sha256(data[start:end]).hexdigest() != block['sha256']:
                raise ValueError('ABC block hash mismatch')
            cursor = end
        if cursor != len(data):
            raise ValueError('Incomplete ABC coverage')
    if any(x['path'] not in files for x in blocks):
        raise ValueError('Unknown ABC file')
    if any(dep not in seen_ids for block in blocks for dep in block['dependencies']):
        raise ValueError('Unknown ABC dependency')
    return True


def strip_b(root, target, manifest):
    validate_blocks(root, manifest); target = Path(target)
    removed = {block['id'] for block in manifest['blocks'] if block['class'] == 'B'}
    if any(removed.intersection(block['dependencies']) for block in manifest['blocks'] if block['class'] in ('A', 'C')):
        raise ValueError('Retained A/C depends on removed B; reviewed dependency surgery required')
    if target.exists():
        raise ValueError('Clean target already exists')
    source_manifest = tree_manifest(root)
    target.mkdir(mode=source_manifest['root_mode'])
    for rel, mode in source_manifest['directories'].items():
        directory=target/rel; directory.mkdir(parents=True,exist_ok=True);directory.chmod(mode)
    target.chmod(source_manifest['root_mode'])
    for name in source_manifest['files']:
        data = (Path(root) / name).read_bytes()
        parts = sorted((x for x in manifest['blocks'] if x['path'] == name), key=lambda x: x['start_byte'])
        cleaned = b''.join(data[x['start_byte']:x['end_byte']] for x in parts if x['class'] in ('A','C'))
        p = target/name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(cleaned)
        p.chmod((Path(root)/name).stat().st_mode & 0o777)
        if p.suffix == '.py':
            ast.parse(cleaned)
    # Dependencies broken by deleting B require reviewed A/C-preserving repair;
    # syntax passing alone never authorizes execution.
    return tree_manifest(target)


def load_optimizer_hooks(asset, expected_hash):
    if __import__('os').environ.get('VERSE_ROLE') != 'optimizer':
        raise RuntimeError('Optimizer code loading forbidden outside optimizer process')
    if audit_asset(Path(asset).parent.parent):
        raise ValueError('Optimizer static audit failed')
    raw = Path(asset).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError('Optimizer SHA mismatch')
    # The upstream evolution package initializer eagerly registers evaluator,
    # probe and executor modules. Load the unchanged, self-contained hooks runtime
    # by its reviewed code path without importing that package initializer.
    import importlib.util
    here=Path(__file__).parent
    candidates=[here/'verse/evolution/hooks_runtime.py',here/'patched/verse/evolution/hooks_runtime.py',here.parent/'evolution/hooks_runtime.py']
    runtime=next((p for p in candidates if p.is_file()),None)
    if runtime is None:raise RuntimeError('Optimizer-only reviewed hooks runtime absent')
    name='_verse_optimizer_hooks_runtime'
    spec=importlib.util.spec_from_file_location(name,runtime)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module)
    return module.load_hooks(raw.decode(), max_chars=65536)


def audit_text(name, text, banned_task_ids=(), banned_answers=()):
    import tempfile
    rel = Path(name)
    if rel.is_absolute() or '..' in rel.parts or '.git' in rel.parts:
        return [{'path': name, 'category': 'path_escape'}]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(text)
        return audit_asset(Path(tmp), banned_task_ids, banned_answers)
