"""Use the scoped CPU launcher for Rev11 zero and paid stages."""
import argparse
from pathlib import Path

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev8_relaunch import control
from .common import NAME, PUBLIC, WORK, ZERO, read, sha


def bind():
    from .admission import authorize_provider

    control.NAME = NAME
    control.PUBLIC = PUBLIC
    control.WORK = WORK
    control.authorize_provider = authorize_provider
    return control


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('submit', 'poll', 'handoff', 'cleanup'))
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    assert run.parent == WORK.resolve()
    plan = read(run / 'plan.json')
    assert plan['prefix'] == PREFIX + f'round2_verse/{NAME}/{run.name}/'
    assert plan['status_key'] == plan['prefix'] + 'status.json' and plan['bucket'] == BUCKET
    if args.action == 'poll':
        control.poll(run, plan, show=True)
    elif run == ZERO:
        assert args.action == 'submit' and plan['stage'] == '2B-0' and not plan['model_calls_authorized']
        assert not (WORK / 'STOP_LOSS.json').exists()
        assert sha(WORK / 'archive_receipts.json') == read(PUBLIC / 'historical_integrity.json')['archive_receipts_sha256']
        cfg = read(run / 'bundle/private-offline.json')
        assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0
        assert not (run / 'bundle/private-probes.json').exists()
        control.passed_gates = lambda current, _: current == ZERO
        control.submit(run, {**plan, 'expected_gate_hashes': {}})
    else:
        assert plan['stage'] in ('2B-2', '2B-3')
        active = bind()
        {'submit': active.submit, 'handoff': active.handoff, 'cleanup': active.cleanup}[args.action](run, plan)


if __name__ == '__main__':
    main()
