"""Validate the accepted Git tree, immutable OSS inventory and all P0 and paid deliveries."""
import io
import subprocess
import tarfile
import json
from hashlib import sha256
from infra.oss import BUCKET, PREFIX
from ..phase2c_probes import history as old
from ..phase2c_0.common import read, write, sha, ROOT, REV12_WORK
from .policy import BASELINE, DELIVERY, PAID_DELIVERY, NAME, FROZEN, AUTH, verify, V1_NAME, V1_DELIVERY, V2_NAME, V2_DELIVERY, V3_NAME, V3_DELIVERY

WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
RUN = WORK / 'p3-hardening-v4'
P0 = old.PUBLIC / 'p0_acceptance.json'
AUTH_PATH = PUBLIC / 'authorization.json'
PRIOR_DIR = PUBLIC.parent / 'phase2c_probes_paid'
OWN = f'oss://{BUCKET}/{PREFIX}round2_verse/{NAME}/'
MEMOS = {
    'PROJECT_HANDOFF.md': '06265610d1052408c1c1d06adf257fb1aafebd59224d59f7bc2cf7d1c0ef8882',
    'long_text_9cfcfb0c-a0da-4941-85b5-f71e3315a3f1.txt': '919b7686e1250a4e6b0af2dfa936b28b964c7f8dd94c7288d64d265f118beae2',
}


def check_scope(git):
    scoped = ('experiments/round2_verse/' + NAME + '/', 'results/round2_verse/' + NAME + '/')
    untracked = set(git('ls-files', '-z', '--others', '--exclude-standard').decode().split('\0'))
    for name, digest in MEMOS.items():
        memo = ROOT / name
        if name in untracked and memo.is_file() and not memo.is_symlink() and sha(memo) == digest:
            untracked.remove(name)
        else:
            raise PermissionError('Missing or modified untracked memo')
    paths = untracked
    for flags in ((), ('--cached',)):
        changed = git('diff', *flags, '--name-only', '--no-renames', '-z', BASELINE)
        paths.update(changed.decode().split('\0'))
    for path in paths:
        if path and path != 'LOG.md' and not path.startswith(scoped):
            raise PermissionError('Outside stage scope: ' + path)


def check(final=False):
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT)

    assert git('rev-parse', 'HEAD').decode().strip() == BASELINE
    check_scope(git)
    log = ROOT / 'LOG.md'
    original = git('show', BASELINE + ':LOG.md')
    assert not log.is_symlink() and log.read_bytes().startswith(original)
    assert git('show', ':LOG.md').startswith(original)
    assert not git('diff', '--summary', BASELINE, '--', 'LOG.md')
    names = git('ls-tree', '-r', '-z', '--name-only', BASELINE).decode().split('\0')
    inventory = {n: sha(ROOT / n) for n in names if n and n != 'LOG.md'}
    if not final:
        assert not (RUN / 'submit.intent.json').exists()
        WORK.mkdir(mode=0o700, parents=True, exist_ok=True)
        PUBLIC.mkdir(parents=True, exist_ok=True)
        if not AUTH_PATH.exists():
            write(AUTH_PATH, AUTH)
    verify(P0, AUTH_PATH)
    current = old.prior.listing()
    if not final:
        assert not any(k.startswith(OWN) for k in current)
    current = {k:v for k,v in current.items() if not k.startswith(OWN)}
    anchor = WORK/'baseline.private.json'
    data = dict(git=inventory, oss=current)
    if not anchor.exists() and not final:
        write(anchor,data)
    assert read(anchor) == json.loads(json.dumps(data))
    checked = []
    for folder in ('p0_initial','p0_repair','p0_revalidation',''):
        row = read(old.PUBLIC/folder/'delivery_archive.json')
        assert row['object_suffix'].startswith('round2_verse/phase2c_probes/')
        record = {**row, 'kind':NAME,'layout':'delivery','key':PREFIX+row['object_suffix']}
        digest, raw = old.history_layered.full_read(record,True)
        assert digest == row['sha256'] and old.history_layered.members(raw,record) == row['members']
        checked.append(dict(sha256=digest,members=row['members']))
        if folder=='p0_initial':
            with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                prior = json.load(t.extractfile('private/historical_oss_metadata.private.json'))
            assert all(current[k]==v for k,v in prior.items())
    assert checked[-1]['sha256']==DELIVERY
    paid = read(PRIOR_DIR / 'delivery_archive.json')
    assert paid['object_suffix'] == 'round2_verse/phase2c_probes_paid/delivery/evidence.tar.gz'
    proof = dict(paid, kind=NAME, layout='delivery', key=PREFIX + paid['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == PAID_DELIVERY and old.history_layered.members(raw, proof) == 330
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        before = json.load(t.extractfile('audit/baseline.private.json'))['oss']
    paid_prefix = OWN.replace(NAME, 'phase2c_probes_paid')
    v1 = read(PUBLIC.parent / V1_NAME / 'delivery_archive.json')
    proof = dict(v1, kind=NAME, layout='delivery', key=PREFIX + v1['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V1_DELIVERY and old.history_layered.members(raw, proof) == 329
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v1 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
    v1_prefix = OWN.replace(NAME, V1_NAME)
    v2 = read(PUBLIC.parent / V2_NAME / 'delivery_archive.json')
    proof = dict(v2, kind=NAME, layout='delivery', key=PREFIX + v2['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V2_DELIVERY and old.history_layered.members(raw, proof) == 330
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v2 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        prior_auth = json.load(t.extractfile('light_results/authorization.json'))
        assert prior_auth['gate_cases'] == AUTH['gate_cases']
        assert prior_auth['micro_validation3_case_ids'] == AUTH['micro_validation3_case_ids']
        assert prior_auth['authorizations'] == AUTH['authorizations']
    v2_prefix = OWN.replace(NAME, V2_NAME)
    v3 = read(PUBLIC.parent / V3_NAME / 'delivery_archive.json')
    proof = dict(v3, kind=NAME, layout='delivery', key=PREFIX + v3['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V3_DELIVERY and old.history_layered.members(raw, proof) == 331
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v3 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        prior_auth = json.load(t.extractfile('light_results/authorization.json'))
        for field in ('gate_cases', 'micro_validation3_case_ids', 'authorizations', 'rock_spec', 'head_policy'):
            assert prior_auth[field] == AUTH[field]
    v3_prefix = OWN.replace(NAME, V3_NAME)
    assert pre_v3 == {k: v for k, v in current.items() if not k.startswith(v3_prefix)}
    assert pre_v2 == {k: v for k, v in pre_v3.items() if not k.startswith(v2_prefix)}
    assert pre_v1 == {k: v for k, v in pre_v2.items() if not k.startswith(v1_prefix)}
    assert before == {k: v for k, v in pre_v1.items() if not k.startswith(paid_prefix)}
    for path,digest in FROZEN.items():
        if path.startswith('phase2b_rev8_resume/'):
            assert sha(ROOT / 'experiments/round2_verse' / path) == digest
        assert sha(REV12_WORK/'verse-rev12-zero-v1/bundle'/path)==digest
        if final:
            assert sha(RUN/'bundle'/path)==digest
    report = dict(baseline_commit=BASELINE, status='passed', sealed_files=len(inventory),
                  original_log_preserved=True, git_sha256=sha256(json.dumps(inventory,sort_keys=True).encode()).hexdigest(),
                  oss_objects=len(current), historical_metadata_sha256=old.history_layered.canonical(current),
                  p0_archives_cli_member_verified=checked,
                  v3_archive_cli_member_verified=dict(sha256=V3_DELIVERY, members=331),
                  v2_archive_cli_member_verified=dict(sha256=V2_DELIVERY, members=330),
                  v1_archive_cli_member_verified=dict(sha256=V1_DELIVERY, members=329),
                  paid_archive_cli_member_verified=dict(sha256=PAID_DELIVERY, members=330), frozen_sha256=FROZEN, after_execution=final)
    write(PUBLIC/'historical_integrity.json',report)
    print(len(inventory),len(current),len(checked),flush=True)


if __name__ == '__main__':
    import sys
    check('--final' in sys.argv)
