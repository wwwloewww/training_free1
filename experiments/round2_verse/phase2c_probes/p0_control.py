"""Build and dispatch the isolated P0 regression job."""

import argparse
import shutil

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev12.prepare_zero import FROZEN, copy_snapshot
from ..phase2b_rev8_relaunch import control
from ..phase2c_0.common import REV12_WORK, read, sha, sign_transfer, write
from ..phase2c_0.prefetch import direct_store
from .history import BASELINE, NAME, PUBLIC, WORK

WITHDRAWN = WORK / 'p0-regression-v1'
PREVIOUS = WORK / 'p0-regression-v2'
RUN = WORK / 'p0-regression-v3'
SOURCE = PUBLIC.parents[2] / 'experiments/round2_verse'
LOCAL = SOURCE / NAME


def prepare():
    assert read(WITHDRAWN / 'platform-check.json')['status'] == 'KILLED'
    assert not (WITHDRAWN / 'latest-status.json').exists()
    assert read(PUBLIC / 'historical_integrity.json')['status'] == 'passed'
    assert read(PUBLIC / 'oss_multipart_cleanup.json')['remaining_incomplete_uploads'] == 0
    bundle = RUN / 'bundle'
    bundle.mkdir(parents=True, mode=0o700)
    template = copy_snapshot(REV12_WORK / 'verse-rev12-zero-v1', bundle)
    setup = bundle / 'setup_rootless.py'
    source = setup.read_text()
    old = "'--isolation=chroot','--network=host','--pull=never'"
    assert source.count(old) == 1
    setup.write_text(source.replace(old, "'--isolation=oci','--network=none','--pull=never'"))
    for name, digest in FROZEN.items():
        assert sha(bundle / name) == digest
    for name in ('audit.py', 'audit_tests.py'):
        shutil.copyfile(SOURCE / 'phase2c_0' / name, bundle / name)
    base_worker = (SOURCE / 'phase2c_0' / 'worker.py').read_text()
    anchor = "        elif operation == 'forensics_and_tests':"
    assert base_worker.count(anchor) == 1
    base_worker = base_worker.replace(anchor, """        elif operation == 'phase2c_probes_regression':
            engine_setup()
            from p0_regression import run
            run(root, output, cfg, progress)
""" + anchor)
    (bundle / 'worker.py').write_text(base_worker.replace("'phase': '2C-0'", "'phase': '2C-P0'"))
    for name in ('orchestrator.py', 'dry_run.py', 'test_probes.py', 'rock_session.py', 'p0_regression.py'):
        shutil.copyfile(LOCAL / name, bundle / name)
    shutil.copyfile(WORK / 'source_split.private.json', bundle / 'private-source-split.json')
    store = direct_store()
    prefix = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
    for name in ('status.json', 'results.tar.gz', 'setup-report.json'):
        assert not store.object_exists(prefix + name)
    imo_key = read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']
    cfg = {'operation': 'phase2c_probes_regression', 'model_calls_allowed': False, 'hard_token_budget': 0,
           'prepared_inputs_get': store.sign_url('GET', imo_key, 86400),
           'status_put': store.sign_url('PUT', prefix + 'status.json', 86400, headers={'Content-Type': 'application/json'}),
           'results_put': store.sign_url('PUT', prefix + 'results.tar.gz', 86400,
                                        headers={'Content-Type': 'application/octet-stream'})}
    for name, value in (('private-offline.json', cfg), ('private-transfer.json', sign_transfer(store, prefix))):
        path = bundle / name
        path.touch(mode=0o600, exist_ok=False)
        write(path, value)
    manifest = {'baseline_commit': BASELINE, 'hard_token_budget': 0, 'files': {
        p.relative_to(bundle).as_posix(): sha(p) for p in sorted(bundle.rglob('*'))
        if p.is_file() and not p.name.startswith('private-')}}
    write(bundle / 'source-manifest.json', manifest)
    write(RUN / 'plan.json', {**{k: template[k] for k in ('project', 'queue', 'gpu', 'cpu', 'memory_mb')},
                             'run_id': RUN.name, 'stage': '2C-P0', 'bucket': BUCKET, 'prefix': prefix,
                             'status_key': prefix + 'status.json', 'results_key': prefix + 'results.tar.gz',
                             'model_calls_authorized': False, 'expected_gate_hashes': {},
                             'source_manifest': manifest})


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=('prepare', 'submit', 'poll', 'poll-previous'))
    action = p.parse_args().action
    if action == 'poll-previous':
        control.poll(PREVIOUS, read(PREVIOUS / 'plan.json'), show=True)
        return
    if action == 'prepare':
        prepare()
        return
    plan = read(RUN / 'plan.json')
    assert plan['prefix'] == PREFIX + f'round2_verse/{NAME}/{RUN.name}/' and not plan['model_calls_authorized']
    if action == 'poll':
        control.poll(RUN, plan, show=True)
    else:
        def guard(run, checked):
            assert run == RUN and checked == plan
            assert not read(run / 'bundle/private-offline.json')['model_calls_allowed']
            assert read(PUBLIC / 'historical_integrity.json')['status'] == 'passed'
            assert read(PUBLIC / 'oss_multipart_cleanup.json')['remaining_incomplete_uploads'] == 0
        assert read(PREVIOUS / 'platform-check.json')['status'] in control.TERMINAL
        prior_diagnostic = read(PUBLIC / 'p0_setup_diagnostic.json')
        assert prior_diagnostic['core_regressions_started'] is False
        control.passed_gates = guard
        control.submit(RUN, plan)


if __name__ == '__main__':
    main()
