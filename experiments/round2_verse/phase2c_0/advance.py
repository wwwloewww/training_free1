"""Release ready compatibility shards and collect their verified zero-token evidence."""
import argparse
from collections import Counter
import json
import time

from .collect import collect
from .aggregate import aggregate
from .common import WORK, read
from .control import control, scoped_plan, submit
from .cutoff import CUTOFF
from .prepare_shards import prepare


def advance(flush=False):
    prepare(flush)
    runs = sorted(WORK.glob('verse-phase2c0-id110-s??-v1'))
    assignments = WORK/'id110_assignments.private.json'
    planned = read(assignments) if assignments.exists() else {}
    assert {run.name for run in runs} == set(planned)
    ready = 0
    failed = 0
    coverage = 0
    for run in runs:
        size = len(planned[run.name])
        if (run/'cli_verified_receipt.json').is_file():
            if read(run/'platform-check.json')['status'] == 'SUCCESS':
                ready += 1
                coverage += size
            else:
                failed += 1
            continue
        if (run/'task.json').is_file():
            platform, state = control.poll(run, scoped_plan(run), show=False)
            if platform in control.TERMINAL:
                if state and state.get('terminal'):
                    collect(run)
                if platform != 'SUCCESS':
                    failed += 1
                elif state and state.get('terminal'):
                    ready += 1
                    coverage += size
        elif not (run/'submit.intent.json').exists():
            submit(run)
        else:
            raise RuntimeError(f'{run.name} has an unconfirmed submission')
    images = Counter(read(path)['status'] for path in (WORK/'id110-image-receipts').glob('*.json')
                     if '.attempt-' not in path.name)
    return {'images':dict(images),'jobs_prepared':len(runs),'jobs_verified':ready,'jobs_failed':failed,
            'covered':coverage,'coverage_target':len(read(CUTOFF)['available']) if CUTOFF.exists() else 110}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--watch', action='store_true')
    parser.add_argument('--flush-ready', action='store_true')
    args = parser.parse_args()
    previous = None
    while True:
        status = advance(flush=args.flush_ready)
        args.flush_ready = False
        if status != previous:
            if CUTOFF.exists():
                aggregate()
            print(json.dumps(status),flush=True)
            previous = status
        if status['covered'] == status['coverage_target'] or not args.watch:
            return
        time.sleep(45)


if __name__ == '__main__':
    main()
