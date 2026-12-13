"""Storage-only delivery authority, independent from provider permission."""
from pathlib import Path
import hashlib
import json

def authorize_history(work):
    work=Path(work)
    root=work.parents[2]
    approval=json.loads((root/'results/round2_verse/phase2b_rev2/rev2_authorization.json').read_text())
    if approval['phase2b_stoploss_accepted_and_readonly'] is not True:
        raise PermissionError('Explicit Rev2 authority required')
    stop=work/'STOP_LOSS.json'
    if stop.exists():
        record=json.loads(stop.read_text())
        if record['new_experiment_or_test_run_authorized'] is not False or 'history_readonly_SHA_audit' not in record['allowed_remaining_actions']:
            raise PermissionError('History read-only delivery not authorized')
        return
    # Costly whole-history reads wait for all cheap architecture tests.
    for proof in work.glob('verse-phase2b-rev2-zero-architecture-*/cli_verified_receipt.json'):
        run=proof.parent
        receipt=json.loads(proof.read_text());status=json.loads((run/'latest-status.json').read_text())
        if receipt.get('oss_cli_full_readback_verified') is not True or receipt.get('all_member_sha256_verified') is not True:continue
        if status.get('exit_code')!=0 or status.get('new_units_and_fixture_passed') is not True:continue
        return
    raise PermissionError('All cheap zero-token architecture tests and their full CLI readback must precede history storage reads')
