"""Recompute the v8 prior from the sealed v7 worker without exporting any requests."""
import io
import json
from pathlib import Path
from statistics import median
import tarfile
import tempfile

from infra.oss import PREFIX
from ..phase2b_rev8_resume.history_layered import full_read, members
from ..phase2c_0.common import ROOT, read, write
from ..phase2c_p3_rock_hardening_v7.collect import audit_ledger, digest, AUTH as OLD

V7_SHA = '461fa347bbe9d434299ea017d069f1e918be349ee32076c6bd1bc440c313e00b'
PUBLIC = ROOT / 'results/round2_verse/phase2c_p3_rock_hardening_v8'
PRIOR = PUBLIC.parent / 'phase2c_p3_rock_hardening_v7'
RECEIPT = PUBLIC / 'request_bound_calibration.json'
FORMULA = 'ceil(ASCII_JSON_bytes/2)+2048+64*messages'


def compute(archive, bound=None):
    def get(name):
        return archive.extractfile('output/' + name).read()

    evidence = json.loads(get('ledger_export.private.json'))
    tokens = audit_ledger(get(OLD['ledger']), evidence, get)
    assert tokens == read(PRIOR / 'token_summary.json')
    assert tokens['settled_sse_verified'] == tokens['calls'] == 86
    ratios, prompts, estimates = [], [], []
    violations = 0
    for row in evidence['events']:
        assert row['state'] == 'settled'
        req = json.loads(get('provider-responses/' + row['request_id'] + '.json'))['request']
        wire_bytes = len(json.dumps(req, ensure_ascii=True).encode())
        upper = (wire_bytes + 1) // 2 + 2048 + 64 * len(req['messages'])
        reserved = max(360_000, upper + 204_800 + req['max_tokens'] + 10)
        if bound is not None:
            assert bound(req) == reserved
        prompt = row['usage']['prompt_tokens']
        ratios.append(upper / prompt)
        prompts.append(prompt)
        estimates.append(upper)
        violations += reserved <= row['used']
    result = dict(v7_delivery_sha256=V7_SHA, count=len(ratios), wire_ceiling_policy=FORMULA,
                  serialization='json.dumps(req, ensure_ascii=True).encode()',
                  reservation_policy='max(360000, input_upper + 204800 + max_tokens + 10)',
                  safety_ratio=dict(min=min(ratios), median=median(ratios), max=max(ratios)),
                  max_actual_prompt_tokens=max(prompts), max_input_upper=max(estimates),
                  under_estimates=sum(r <= 1 for r in ratios), bound_violations=violations)
    assert result['under_estimates'] == violations == 0 and max(estimates) <= 196_608
    return result


def calibrate():
    row = read(PRIOR / 'delivery_archive.json')
    assert row['sha256'] == V7_SHA
    assert row['object_suffix'] == 'round2_verse/' + PRIOR.name + '/delivery/evidence.tar.gz'
    proof = dict(row, key=PREFIX + row['object_suffix'], kind=PRIOR.name, layout='delivery')
    sha, raw = full_read(proof, True)
    assert sha == V7_SHA and members(raw, proof) == 336
    with tarfile.open(fileobj=io.BytesIO(raw)) as outer:
        nested = outer.extractfile('worker/worker-evidence.tar.gz').read()
    assert digest(nested) == row['worker_sha256']
    assert members(nested, dict(proof, layout='output', members=row['worker_members'])) == 393
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='p3v8-') as tmp:
        path = Path(tmp) / 'worker.tar.gz'
        path.write_bytes(nested)
        with tarfile.open(path) as archive:
            result = compute(archive)
    assert not path.parent.exists()
    PUBLIC.mkdir(parents=True, exist_ok=True)
    if RECEIPT.exists():
        assert read(RECEIPT) == result
    else:
        write(RECEIPT, result)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    calibrate()
