"""Run P0 regression and six-round smoke in the reviewed Nebula runtime."""

import os
from pathlib import Path
import subprocess
import sys

from worker import read, write


def run(root, output, cfg, progress):
    from dry_run import run as smoke, unit_report
    from phase2b_rev8_resume.restore_imo_inputs import restore
    from remote_tests import check, offline

    progress(step='legacy_51_regression')
    env = {**os.environ, 'PYTHONPATH': str(root) + ':' + str(root / 'patched')}
    with (output / 'legacy_51.private.log').open('w') as log:
        subprocess.run([sys.executable, '-B', 'remote_tests.py'], check=True, timeout=3600,
                       stdout=log, stderr=log, env=env)

    progress(step='existing_99_regression')
    restore(cfg, read(root / 'imo_input_restore_plan.json'), output / 'imo-inputs')
    owner = read(root / 'engine-config.json')
    for item in (output / 'imo-inputs', *(output / 'imo-inputs').rglob('*')):
        os.chown(item, owner['container_host_uid'], owner['container_host_gid'])
        item.chmod(0o700 if item.is_dir() else 0o400)
    check('existing99', offline(['-m', 'phase2b_rev8_resume.unit_runner'],
                                [(root, '/code', 'ro'), (output, '/output', 'rw')],
                                env=['PYTHONPATH=/code:/code/patched'], timeout=1200))
    assert read(output / 'unit_tests.json')['tests_run'] == 51 and read(output / 'unit_tests.json')['passed']
    assert read(output / 'unit_tests_2b.new.json')['tests_run'] == 99
    assert read(output / 'unit_tests_2b.new.json')['passed']
    units = unit_report()
    assert units == 17
    result = smoke(root, output, progress)
    write(output / 'phase2c1_orchestrator_preflight.json',
          {**result, 'status': 'passed', 'historical_regression_passed': 162, 'new_local_contract_tests': units - 12})
