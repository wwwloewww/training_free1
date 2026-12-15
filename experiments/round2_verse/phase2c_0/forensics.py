"""Audit the rejected Rev12 asset in a trusted, model-free Linux sandbox."""
import ast
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tokenize
import unittest

from audit import contamination_audit, security_audit, training_spans
from isolation import strip_b, tree_manifest
from worker import read, write

ASSET_PREFIX = 'output/real-job/g-assets/'
DIFF = 'output/smoke_g.diff'
DIFF_SHA = '4058f53659a12a8355e8b92ebb50860755cf4bbf87846297e6cf41bd4c120112'
FIXED_ASSETS = {'prompt.md', 'notes.md', 'search.md', 'teacher_code/hooks.py'}
SOURCE_TERMS = re.compile(rb'(?i)\b(?:swe(?:-bench)?|py(?:test|thon)|tox|git diff|repository|repo-specific|training task|testbed|patch)\b')
ENGINEERING_TERMS = re.compile(rb'(?i)\b(?:format|schema|tool contract|output limit|budget|timeout|permission|read-only|logging|encoding|JSON|guardrail)\b')


def atomic_lines(data, path, identifiers, strip_only=False):
    """Cover all bytes with minimal logical line blocks before the human review."""
    hits = training_spans(data, identifiers)
    offset = 0
    for index, line in enumerate(data.splitlines(keepends=True)):
        end = offset + len(line)
        literal = any(start < end and stop > offset for start, stop, _ in hits)
        if literal or (not strip_only and SOURCE_TERMS.search(line)):
            kind, reason = 'B', 'Source-domain language or a source task literal'
        elif ENGINEERING_TERMS.search(line) or (path.endswith('.py') and line.lstrip().startswith((b'import ', b'class ', b'def '))):
            kind, reason = 'A', 'Engineering control or interface structure'
        else:
            kind, reason = 'C', 'General strategy or surrounding explanatory text'
        yield {'id': hashlib.sha256((path + ':' + str(index)).encode()).hexdigest()[:24],
               'path':path, 'start_byte':offset, 'end_byte':end, 'class':kind,
               'sha256':hashlib.sha256(line).hexdigest(), 'rationale':reason,
               'dependencies':[], 'source_evidence':['archived-rev12-asset'],
               'reviewer':'Phase 2C-0 static line classification'}
        offset = end
    assert offset == len(data)


def public_hook_ast(data, forbidden):
    text = data.decode()
    tree = ast.parse(text)
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)]
    methods = [method.name for node in classes for method in node.body if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef))]
    modules = sorted({alias.name.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                      for alias in node.names} | {node.module.split('.')[0] for node in ast.walk(tree)
                                                 if isinstance(node, ast.ImportFrom) and node.module})
    def identifier(name):
        normalized = re.sub('[^a-z0-9]', '', name.lower())
        blocked = [re.sub('[^a-z0-9]', '', value.lower()) for value in forbidden]
        return '[redacted identifier]' if any(part and part in normalized for part in blocked) else name
    comments = {token.start[0] for token in tokenize.generate_tokens(io.StringIO(text).readline) if token.type == tokenize.COMMENT}
    code_lines = {token.start[0] for token in tokenize.generate_tokens(io.StringIO(text).readline)
                  if token.type not in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT,
                                        tokenize.DEDENT, tokenize.ENDMARKER)}
    return {'exported_classes': [identifier(node.name) for node in classes if not node.name.startswith('_')],
            'methods': [identifier(name) for name in methods],
            'system_prompt_overridden': 'system_prompt' in methods,
            'other_hook_overrides': [identifier(name) for name in methods if name != 'system_prompt' and not name.startswith('_')],
            'standard_library_imports': modules, 'code_line_count':len(code_lines), 'comment_line_count':len(comments),
            'hardcoded_conditional_branch': any(isinstance(node, (ast.If, ast.IfExp))
                and any(isinstance(part, ast.Constant) and isinstance(part.value, (str, int))
                        for part in ast.walk(node.test)) for node in ast.walk(tree))}


def strip_and_test():
    cfg = read('/trusted/literals.json')
    source = Path('/original')
    target = Path('/result/g1_clean')
    diagnostics = Path('/result')
    identifiers = cfg['training_ids']
    security_kwargs = {'validation_ids':cfg['deny_ids'], 'banned_answers':cfg['reference_patches']}
    original_tree = tree_manifest(source)
    per_file, all_classes, removal_blocks = [], Counter(), []
    skill = 0
    for name in original_tree['files']:
        data = (source / name).read_bytes()
        if name in FIXED_ASSETS:
            public_name = name
        else:
            skill += 1
            public_name = f'skill_slot_{skill:02d}'
        hits = training_spans(data, identifiers)
        patch_count = sum(data.count(patch.encode()) for patch in cfg['reference_patches'])
        classes = Counter()
        for block in atomic_lines(data, name, identifiers):
            classes[block['class']] += block['end_byte'] - block['start_byte']
        all_classes.update(classes)
        removal_blocks.extend(atomic_lines(data, name, identifiers, strip_only=True))
        per_file.append({'asset':public_name,'bytes':len(data),'lines':len(data.splitlines()),
                         'train_id_hit':bool(hits),'train_id_occurrences':len(hits),
                         'reference_patch_occurrences':patch_count,'abc_bytes':dict(classes)})
    raw_bytes = sum(all_classes.values())
    assert len(per_file) == 7 and skill == 3 and not sum(row['reference_patch_occurrences'] for row in per_file)
    telemetry = contamination_audit(source, training_ids=identifiers)
    assert telemetry['distinct_training_ids'] == 2
    hard_original = security_audit(source, **security_kwargs)
    manifest = {'schema':'verse-abc/v1','source_tree_sha256':original_tree['tree_sha256'],'blocks':removal_blocks}
    removed = [item for item in removal_blocks if item['class'] == 'B']
    cleaned = strip_b(source, target, manifest)
    left = contamination_audit(target, training_ids=identifiers)
    hard_clean = security_audit(target, **security_kwargs)
    hooks = public_hook_ast((source / 'teacher_code/hooks.py').read_bytes(), identifiers + cfg['deny_ids'] + cfg['repository_names'])
    write(diagnostics/'rev12_g1_forensics.json', {
        'status':'passed' if not hard_clean and not left['distinct_training_ids'] else 'failed_closed',
        'source_diff_sha256':DIFF_SHA,'source_tree_sha256':original_tree['tree_sha256'],
        'clean_tree_sha256':cleaned['tree_sha256'], 'asset_files':per_file, 'hooks_ast':hooks,
        'reference_patch_hits':0,'distinct_training_ids':telemetry['distinct_training_ids'],
        'training_id_occurrences':telemetry['training_id_occurrences'],
        'preliminary_abc_bytes':dict(all_classes),
        'preliminary_abc_byte_fractions':{key:all_classes[key]/raw_bytes for key in 'ABC'},
        'abc_provenance':'Preliminary static line classification; Phase 2C-3 semantic classification remains a separate review.',
        'source_hard_audit_categories':sorted({entry['category'] for entry in hard_original}),
        'clean_hard_audit_categories':sorted({entry['category'] for entry in hard_clean}),
        'clean_training_ids':left['distinct_training_ids'],'removed_identifier_bearing_blocks':len(removed),
        'removed_bytes':sum(item['end_byte']-item['start_byte'] for item in removed),
        'all_retained_bytes_unchanged':True,'model_api_calls':0,'api_tokens':0,
    })
    write(diagnostics/'literal_only_abc.private.json', manifest)
    if hard_clean or left['distinct_training_ids']:
        raise PermissionError('Sanitized asset fails its independent hard or literal audit')
    suite = unittest.defaultTestLoader.loadTestsFromName('audit_tests')
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    write(diagnostics/'audit_decoupling.private.json', {
        'tests_run':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'passed':result.wasSuccessful(),
    })
    if not result.wasSuccessful():
        raise RuntimeError('Asset audit decoupling contracts failed')


def restore_original(root, output, cfg):
    from phase2b_rev8_resume.task_cache import restore_members

    spec = cfg['original']
    data = restore_members(spec['get'], spec, spec['members'])
    assert hashlib.sha256(data[DIFF]).hexdigest() == DIFF_SHA
    (output / 'rev12_smoke_g.private.diff').write_bytes(data[DIFF])
    export = json.loads(data['output/smoke_g.export.json'])
    modes = {row['path']:row['mode'] for row in export['changed_files']}
    target = output / 'rev12_g1.private'
    target.mkdir(mode=0o755)
    for name, raw in data.items():
        if name.startswith(ASSET_PREFIX):
            relative = Path(name.removeprefix(ASSET_PREFIX))
            assert not relative.is_absolute() and '..' not in relative.parts and relative.as_posix() in modes
            path = target / relative
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
            path.chmod(modes[relative.as_posix()])
    assert tree_manifest(target)['tree_sha256'] == export['g1_tree_sha256']
    source_selection = json.loads(data['output/micro_selection.private.json'])
    selected = set(source_selection['selected_train3'])
    references, repos = set(), set()
    identifiers = set(selected)
    for name, raw in data.items():
        if name.startswith('output/real-job/private-records/'):
            source = json.loads(raw)
            row = source.get('swe_instance', source)
            patch = row.get('gold_patch') or row.get('patch') or source.get('gold_patch') or source.get('patch')
            if isinstance(patch, str) and len(patch) > 16:
                references.add(patch)
            if row.get('repo'):
                repos.add(row['repo'])
            if Path(name).stem in selected and row.get('instance_id'):
                identifiers.add(row['instance_id'])
    assert references and len(identifiers) > len(selected)
    private = root / 'forensic-private'
    private.mkdir(mode=0o755)
    write(private / 'literals.json', {
        'training_ids':sorted(identifiers),'deny_ids':read(root / 'private-deny-ids.json'),
        'reference_patches':sorted(references),'repository_names':sorted(repos),
    })
    return target, private


def run(root, output, cfg, progress):
    from remote_tests import check, offline
    from phase2b_rev8_resume.restore_imo_inputs import restore
    from phase2b_rev8_resume.budget import Phase2BBudget
    from phase2b_rev8_resume.broker import Phase2BBroker
    from phase2b_rev8_resume.rev12_domains import workspace
    from phase2b_rev8_resume.rev12_coordinator import Coordinator

    progress(step='legacy_51_regression')
    env = {**os.environ, 'PYTHONPATH':str(root)+':'+str(root/'patched')}
    with (output/'legacy_51.private.log').open('w') as log:
        subprocess.run([sys.executable,'-B','remote_tests.py'],check=True,timeout=3600,stdout=log,stderr=log,env=env)
    progress(step='existing_99_regression')
    restore(cfg, read(root/'imo_input_restore_plan.json'), output/'imo-inputs')
    owner = read(root/'engine-config.json')
    uid_gid = owner['container_host_uid'], owner['container_host_gid']
    for item in (output/'imo-inputs', *(output/'imo-inputs').rglob('*')):
        os.chown(item, *uid_gid)
        item.chmod(0o700 if item.is_dir() else 0o400)
    check('existing99', offline(['-m','phase2b_rev8_resume.unit_runner'],
                                [(root,'/code','ro'),(output,'/output','rw')],
                                env=['PYTHONPATH=/code:/code/patched'],timeout=1200))
    assert read(output/'unit_tests.json')['tests_run'] == 51 and read(output/'unit_tests.json')['passed']
    assert read(output/'unit_tests_2b.new.json')['tests_run'] == 99 and read(output/'unit_tests_2b.new.json')['passed']
    progress(step='trusted_forensics_and_audit_tests')
    source, trusted = restore_original(root, output, cfg)
    destination = output/'forensic-offline'
    destination.mkdir(mode=0o755)
    os.chown(destination, *uid_gid)
    check('g1-forensics', offline(['-m','forensics'], [(root,'/code','ro'), (source,'/original','ro'),
                                                     (trusted,'/trusted','ro'),(destination,'/result','rw')],
                                  env=['PYTHONPATH=/code:/code/patched'],timeout=600))
    report = read(destination/'rev12_g1_forensics.json')
    write(output/'rev12_g1_forensics.json', report)
    tests = read(destination/'audit_decoupling.private.json')
    write(output/'audit_decoupling_tests.json', {**tests,'legacy_tests':51,'inherited_additional_tests':99,
          'total_tests':150+tests['tests_run'],'model_api_calls':0,'api_tokens':0})
    progress(step='g1_clean_swap_swe_and_imo')
    job = output/'c0'
    routes, _, _ = workspace(root, job)
    clean = job/'g1-clean'
    from shutil import copytree
    copytree(destination/'g1_clean', clean)
    tree = tree_manifest(clean)
    assert tree['tree_sha256'] == report['clean_tree_sha256']
    def no_synthetic_requests(_):
        raise RuntimeError('All model and fixture requests are forbidden during this swap')
    no_synthetic_requests.synthetic_fixture = True
    budget = Phase2BBudget(job/'zero-fixture.sqlite',simulation_only=True,fixture_limit=100)
    broker = Phase2BBroker(budget,'2B-0',read(root/'phase2b_rev8_resume/config.json'),
                           synthetic_provider=no_synthetic_requests,synthetic_request_bound=10)
    seed, swe = routes['swe']
    coordinator = Coordinator(job,broker,seed,swe,clean,tree,None,imo_s0=routes['imo_grading'],
                              source_root=root,native_actor=root/'phase2b_rev8_resume/native_executor.py')
    try:
        results = [coordinator.swap_initialize(domain) for domain in ('swe','imo_grading')]
        assert broker.real_provider_calls == broker.fixture_provider_calls == 0 and budget.export()['events'] == []
        life = coordinator.records
        assert len(life) == 4 and all(row['identity']['pid'] == 1 for row in life)
        assert all(row['identity']['g_assets_absent'] for row in life if row['role'] == 'executor')
        write(output/'rev12_g1_clean_swap_check.json', {
            'status':'passed','g1_clean_tree_sha256':tree['tree_sha256'],'private_pid1_roles':4,
            'executor_has_no_g_asset_mount':True, 'model_api_calls':0,'api_tokens':0,
            'swaps':[{'domain':row['domain'],'s0_tree_sha256':row['s0_tree_sha256'],
                      'same_fresh_s0_bytes_and_modes':row['same_fresh_s0_bytes_and_modes'],
                      'both_roles_alive':row['concurrent_alive_proof']['both_roles_alive'],
                      'independent_pid_namespaces':row['concurrent_alive_proof']['different_namespaces'],
                      'additional_model_calls':row['additional_model_calls']} for row in results],
        })
    finally:
        coordinator.close()
        budget.db.close()


if __name__ == '__main__':
    strip_and_test()
