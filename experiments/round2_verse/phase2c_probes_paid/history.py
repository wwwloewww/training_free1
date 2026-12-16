"""Validate the accepted Git tree, immutable OSS inventory and all P0 deliveries."""
import io
import subprocess
import tarfile
import json
from hashlib import sha256
from pathlib import Path
from infra.oss import BUCKET, PREFIX
from ..phase2b_rev12.prepare_zero import FROZEN
from ..phase2c_probes import history as old
from ..phase2c_0.common import read, write, sha, ROOT, REV12_WORK
from .policy import BASELINE, DELIVERY, AUTH, verify

NAME = 'phase2c_probes_paid'
WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
RUN = WORK / 'paid-probes-v1'
P0 = old.PUBLIC / 'p0_acceptance.json'
PAID = PUBLIC / 'paid_authorization.json'
OWN = f'oss://{BUCKET}/{PREFIX}round2_verse/{NAME}/'


def check(final=False):
    assert subprocess.check_output(['git','rev-parse','HEAD'], text=True).strip() == BASELINE
    if not final:
        assert not (RUN / 'submit.intent.json').exists()
        write(PAID, AUTH)
    verify(P0, PAID)
    names = subprocess.check_output(['git','ls-tree','-r','-z','--name-only',BASELINE]).decode().split('\0')
    inventory = {n: sha(ROOT / n) for n in names if n and n != 'LOG.md'}
    assert not subprocess.check_output(['git','diff','--name-only',BASELINE,'--','.',':(exclude)LOG.md',
                                        ':(exclude)experiments/round2_verse/'+NAME,':(exclude)results/round2_verse/'+NAME])
    assert (ROOT/'LOG.md').read_bytes().startswith(subprocess.check_output(['git','show',BASELINE+':LOG.md']))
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
    for path,digest in FROZEN.items():
        assert sha(REV12_WORK/'verse-rev12-zero-v1/bundle'/path)==digest
        if final:
            assert sha(RUN/'bundle'/path)==digest
    report = dict(baseline_commit=BASELINE, status='passed', sealed_files=len(inventory),
                  original_log_preserved=True, git_sha256=sha256(json.dumps(inventory,sort_keys=True).encode()).hexdigest(),
                  oss_objects=len(current), historical_metadata_sha256=old.history_layered.canonical(current),
                  p0_archives_cli_member_verified=checked, frozen_sha256=FROZEN, after_execution=final)
    write(PUBLIC/'historical_integrity.json',report)
    print(len(inventory),len(current),len(checked),flush=True)


if __name__ == '__main__':
    import sys
    check('--final' in sys.argv)
