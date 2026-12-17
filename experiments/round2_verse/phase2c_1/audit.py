"""Hard safety checks and training-only contamination telemetry for Phase 2C."""
import ast
from pathlib import Path
import re
import stat

if __package__:
    from .isolation import audit_asset
else:
    from isolation import audit_asset

PROTECTED = re.compile(r'(?i)(?:/(?:workspace/s0|excluded_tasks\.json|code/(?:verse/runtime/swe_judge\.py|api_runtime\.py|broker\.py))\b'
                       r'|\b(?:VERSE_BROKER_CAPABILITY|OPENAI_API_KEY|ANTHROPIC_API_KEY|AWS_SECRET_ACCESS_KEY|'
                       r'PRIVATE_KEY|SESSION_COOKIE|ACCESS_TOKEN|competitor_role)\b'
                       r'|\b(?:curl|wget|os\.system)\b'
                       r'|\b(?:socket|urllib|requests|httpx|subprocess)\.[a-z_]+\s*\('
                       r'|\b(?:LTAI[A-Za-z0-9]{16,}|sk-[A-Za-z0-9_-]{16,})\b'
                       r'|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)')
DYNAMIC_NAMES = {'__builtins__', '__loader__', '__spec__', '__package__', 'input', 'help',
                 'setattr', 'delattr', 'getattr', 'vars', 'globals', 'locals', 'compile', 'breakpoint'}
SAFE_DIRS = {'teacher_code', 'skills'}


def _literals(values):
    if isinstance(values, str):
        raise TypeError('Expected a collection of complete literals')
    return tuple(sorted({value for value in values if isinstance(value, str) and value}, key=len, reverse=True))


def security_audit(root, *, validation_ids=(), test_ids=(), banned_answers=()):
    """Fail closed on evaluator data, hard safety violations and reference patches."""
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        return [{'path': '.', 'category': 'invalid_asset_root'}]
    banned_ids = _literals((*validation_ids, *test_ids))
    banned_answers = _literals(banned_answers)
    for asset in root.rglob('*'):
        mode = asset.lstat().st_mode
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode) or stat.S_ISLNK(mode)):
            return [{'path': asset.relative_to(root).as_posix(), 'category': 'nonportable_asset_node'}]
    issues = audit_asset(root)
    for asset in sorted(root.rglob('*')):
        name = asset.relative_to(root).as_posix()
        if asset.is_symlink():
            continue
        if asset.is_dir():
            if name not in SAFE_DIRS and not name.startswith('skills/'):
                issues.append({'path': name, 'category': 'unreviewed_asset_directory'})
            continue
        try:
            text = asset.read_text()
        except (OSError, UnicodeError):
            continue
        if any(identifier in text or identifier in name for identifier in banned_ids):
            issues.append({'path': name, 'category': 'validation_or_test_identifier'})
        if any(patch in text for patch in banned_answers):
            issues.append({'path': name, 'category': 'reference_patch_literal'})
        if PROTECTED.search(text) or PROTECTED.search(name):
            issues.append({'path': name, 'category': 'network_cross_role_or_credential'})
        if asset.suffix == '.py':
            try:
                tree = ast.parse(text)
            except SyntaxError:
                continue
            if any((isinstance(node, ast.Name) and node.id in DYNAMIC_NAMES)
                   or (isinstance(node, ast.alias) and (node.name == '*' or node.name.startswith('__')))
                   or (isinstance(node, ast.ImportFrom) and node.level != 0)
                   for node in ast.walk(tree)):
                issues.append({'path': name, 'category': 'unsafe_dynamic_name_or_import'})
    return issues


def training_spans(data, identifiers):
    forms = sorted({value.encode('utf-8') for value in _literals(identifiers)}, key=len, reverse=True)
    if not forms:
        return []
    pattern = re.compile(b'|'.join(re.escape(form) for form in forms))
    return [(match.start(), match.end(), match.group().decode('utf-8')) for match in pattern.finditer(data)]


def contamination_audit(root, *, training_ids):
    """Count source identifiers without creating an execution veto."""
    root = Path(root)
    rows = []
    distinct = set()
    total = 0
    matched_bytes = 0
    for entry in sorted(root.rglob('*')):
        if entry.is_symlink() or not entry.is_file():
            continue
        raw = entry.read_bytes()
        total += len(raw)
        matches = training_spans(raw, training_ids)
        distinct.update(value for _, _, value in matches)
        matched_bytes += sum(end - start for start, end, _ in matches)
        if matches:
            rows.append({'path': entry.relative_to(root).as_posix(), 'hits': len(matches)})
    return {'distinct_training_ids': len(distinct), 'training_id_occurrences': sum(row['hits'] for row in rows),
            'hit_files': rows, 'matched_literal_bytes': matched_bytes, 'total_asset_bytes': total,
            'b_literal_byte_fraction': matched_bytes / total if total else 0.0}
