"""Frozen source selection and resumable six-round Phase 2C-1 control flow."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import tempfile

SEEDS = (42, 43, 44)
ROUNDS = 6
WALL_SECONDS = {'optimizer': 14400, 'outer_meta': 3600, 'validation_aggregate': 10800}


def freeze_source_split(rows):
    eligible = [row for row in rows if row['domain'] == 'swe'
                and row['status'] == 'qualified_single_container_offline']
    domains = {'train': set(), 'val': set()}
    for row in eligible:
        pool = domains[row['role']]
        if row['instance_id'] in pool or [v['verdict'] for v in row['official_grader_result']['controls']] != [0, 1, 1]:
            raise ValueError('Invalid source qualification record')
        pool.add(row['instance_id'])
    train, val = domains['train'], domains['val']
    if (len(train), len(val)) != (73, 37) or train & val:
        raise ValueError('Expected disjoint qualified Phase 2A source pools with 73 and 37 tasks')

    def rank(ids, label):
        return sorted(ids, key=lambda identifier: (sha256(f'{label}:{identifier}'.encode()).digest(), identifier))

    selections = {}
    for seed in SEEDS:
        ids = rank(train, f'phase2c1:train:{seed}')[:5]
        selections[str(seed)] = ids
        train -= set(ids)
    validation = rank(val, 'phase2c1:validation')[:17]
    return {'seeds': selections, 'validation': validation[:5], 'final_validation': validation[5:]}


def digest_tree(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise PermissionError('Invalid checkpoint directory')
    manifest = {}
    for node in sorted(root.rglob('*')):
        if node.name == '.git' or node.is_symlink() or not (node.is_file() or node.is_dir()):
            raise PermissionError('Unexpected checkpoint node')
        relative = node.relative_to(root).as_posix()
        manifest[relative] = [node.stat().st_mode & 0o777,
                              sha256(node.read_bytes()).hexdigest() if node.is_file() else None]
    return sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def stage_role_trees(stage, number, h, g):
    """Fresh direct children for rootless bind mounts. Never mount checkpoints."""
    project = Path(tempfile.mkdtemp(dir=stage, prefix=f'r{number}-'))
    # The rootless engine traverses this directory as another UID.
    project.chmod(0o711)
    for source, name in ((h, 'h'), (g, 'g')):
        before = digest_tree(source)
        target = shutil.copytree(source, project / name, symlinks=True)
        if digest_tree(target) != before:
            raise PermissionError('Role staging changed candidate')
    return project


def transfer_candidate(source, target):
    """Move one sealed actor output back to the still uncommitted transaction."""
    expected = digest_tree(source)
    if target.is_symlink() or not target.is_dir() or target.name != source.name:
        raise PermissionError('Invalid candidate transfer')
    shutil.rmtree(target)
    source.rename(target)
    if digest_tree(target) != expected:
        raise PermissionError('Candidate changed during transfer')


def evaluate_cases(items, evaluate, *, backend, rock_capacity):
    """Share a bound across callers using the backend's host session semaphore."""
    if backend == 'nebula_podman_oss':
        return [evaluate(item) for item in items]
    if backend != 'rock_sandbox' or rock_capacity < 1:
        raise ValueError('Invalid SWE backend or ROCK capacity')
    with ThreadPoolExecutor(max_workers=rock_capacity) as pool:
        return list(pool.map(evaluate, items))


def run_seed(root, *, seed, split, h0, g0, baseline_score, runtime, audits, after_commit):
    """Advance committed checkpoints only. Runtime owns the isolated role calls."""
    root = Path(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    train = tuple(split['seeds'][str(seed)])
    validation = tuple(split['validation'])
    final_validation = set(split['final_validation'])
    if len(set(train)) != 5 or len(set(validation)) != 5 or len(final_validation) != 12:
        raise ValueError('Invalid frozen split')
    if set(train) & set(validation) or (set(train) | set(validation)) & final_validation:
        raise PermissionError('Source splits overlap')

    def scalar(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError('Validation score must be finite and between zero and one')
        return value

    h = Path(h0)
    g = Path(g0)
    score = scalar(baseline_score)
    lineage = {'seed': seed, 'split_sha256': sha256(json.dumps(split, sort_keys=True).encode()).hexdigest(),
               'h0_sha256': digest_tree(h), 'g0_sha256': digest_tree(g), 'baseline_score': score}
    completed = []
    for round_number in range(1, ROUNDS + 1):
        checkpoint = root / f'round-{round_number}'
        restored = checkpoint.exists()
        if restored:
            if checkpoint.is_symlink() or (checkpoint / 'receipt.json').is_symlink():
                raise PermissionError('Invalid checkpoint path')
            record = json.loads((checkpoint / 'receipt.json').read_bytes())
            candidate = scalar(record['candidate_score'])
            if (record['admitted'] is not (candidate > score)
                    or scalar(record['validation_score']) != max(score, candidate)
                    or (not record['admitted'] and record['h_sha256'] != record['h_previous'])):
                raise PermissionError('Invalid checkpoint decision')
            if (record['round'] != round_number or record['lineage'] != lineage
                    or record['prior_score'] != score or record['h_previous'] != digest_tree(h)
                    or record['g_previous'] != digest_tree(g) or record['h_sha256'] != digest_tree(checkpoint / 'h')
                    or record['g_sha256'] != digest_tree(checkpoint / 'g') or record['security_issues']):
                raise PermissionError('Checkpoint ancestry or integrity failed')
        else:
            with tempfile.TemporaryDirectory(dir=root, prefix='.candidate-') as pending:
                work = Path(pending) / 'checkpoint'
                work.mkdir(mode=0o700)
                h_next = work / 'h'
                g_next = work / 'g'
                h_previous = digest_tree(h)
                g_previous = digest_tree(g)
                shutil.copytree(h, h_next, symlinks=True)
                shutil.copytree(g, g_next, symlinks=True)
                round_record = runtime.inner(h_next, g_next, train, validation, round_number,
                                             timeout=WALL_SECONDS['optimizer'])
                candidate_score = scalar(runtime.validate(h_next, validation, timeout=WALL_SECONDS['validation_aggregate']))
                admitted = candidate_score > score
                if not admitted:
                    shutil.rmtree(h_next)
                    shutil.copytree(h, h_next, symlinks=True)
                outer_record = runtime.outer(g_next, round_number, candidate_score,
                                             timeout=WALL_SECONDS['outer_meta'])
                hard, contamination = audits
                issues = hard(g_next)
                if issues:
                    raise PermissionError('Outer update failed the hard security audit')
                telemetry = contamination(g_next)
                if h_previous != digest_tree(h) or g_previous != digest_tree(g):
                    raise PermissionError('Runtime modified committed state')
                record = {
                    'round': round_number, 'lineage': lineage, 'prior_score': score,
                    'candidate_score': candidate_score, 'admitted': admitted,
                    'validation_score': candidate_score if admitted else score,
                    'h_previous': h_previous, 'g_previous': g_previous,
                    'h_sha256': digest_tree(h_next), 'g_sha256': digest_tree(g_next),
                    'security_issues': issues, 'contamination': telemetry,
                    'optimizer': round_record, 'outer_meta': outer_record,
                }
                (work / 'receipt.json').write_text(json.dumps(record, sort_keys=True) + '\n')
                work.rename(checkpoint)
        h, g = checkpoint / 'h', checkpoint / 'g'
        score = scalar(record['validation_score'])
        after_commit(checkpoint, record, restored)
        completed.append(record)
    return completed
