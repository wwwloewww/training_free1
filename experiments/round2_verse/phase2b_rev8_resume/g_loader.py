"""Optimizer-only loader for the unchanged pinned Hooks runtime."""
from pathlib import Path
import hashlib
import importlib.util
import os
import sys
from isolation import audit_asset, tree_manifest

RUNTIME_SHA='922ade86ffed5b374531f28dff6d642b48e0371bdc2a122c1003c11f349ef96d'


def load(root, expected_tree_sha256):
    if os.environ.get('VERSE_ROLE') not in ('optimizer','outer_meta'):
        raise PermissionError('g is never loaded in an executor process')
    root=Path(root)
    if tree_manifest(root)['tree_sha256']!=expected_tree_sha256 or audit_asset(root):
        raise PermissionError('g identity or static gate failed before loading')
    path=Path('/code/verse/evolution/hooks_runtime.py')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=RUNTIME_SHA:raise PermissionError('Pinned g runtime source changed')
    name='_verse_phase2b_rev8_resume_optimizer_hooks_runtime'
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module;spec.loader.exec_module(module)
    hook=root/'teacher_code/hooks.py'
    if hook.exists() and hook.read_text().strip():return module.load_hooks(hook.read_text(),max_chars=65536)
    return module.BaseHooks()
