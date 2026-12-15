"""Submit and poll only approved Phase 2C-0 CPU runs."""
import argparse
from pathlib import Path

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev8_relaunch import control
from .common import NAME, PUBLIC, WORK, read, sha


def scoped_plan(run):
    assert run.parent == WORK.resolve()
    plan = read(run / 'plan.json')
    assert plan['bucket'] == BUCKET and plan['prefix'] == PREFIX + f'round2_verse/{NAME}/{run.name}/'
    assert not plan['model_calls_authorized']
    return plan


def submit(run):
    plan = scoped_plan(run)
    cfg = read(run / 'bundle/private-offline.json')
    stamps = read(PUBLIC / 'historical_integrity.json')
    assert stamps['archive_receipts_sha256'] == sha(WORK / 'archive_receipts.json')
    assert stamps['status'] == 'passed' and stamps['full_cli_checks'] == 33
    assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0
    assert not (run / 'bundle/private-probes.json').exists()
    control.passed_gates = lambda path, audited: path == run and audited['model_calls_authorized'] is False
    control.submit(run, {**plan, 'expected_gate_hashes': {}})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('submit', 'poll'))
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    if args.action == 'poll':
        control.poll(run, scoped_plan(run), show=True)
    else:
        submit(run)


if __name__ == '__main__':
    main()
