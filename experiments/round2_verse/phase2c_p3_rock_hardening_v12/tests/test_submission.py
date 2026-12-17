"""Local controller gates. No live platform or credential access."""
from unittest.mock import patch

import pytest

from experiments.round2_verse.phase2c_p3_rock_hardening_v12 import control, history, policy


def test_no_retry_after_entry(tmp_path):
    run = tmp_path / history.RUNS[0].name
    run.mkdir()
    history.write(run / 'plan.json', {'prefix': control.PREFIX_RUN})
    for marker in ('latest-status.json', 'handoff.intent', 'credential_handoff.json'):
        (run / marker).touch()
        with pytest.raises(AssertionError):
            control.verify_preentry(run)
        (run / marker).unlink()


def test_only_one_retry():
    assert len(history.RUNS) == policy.AUTH['max_preentry_submissions'] == 2
    with patch.object(control, 'RUN', history.RUNS[-1]), pytest.raises(AssertionError):
        control.qualify()


def test_reject_mixed_bootstrap():
    info = {'task_submit': {'submit_job_config': {'max_failover_times': 0}},
            'containers': [{'role': 'scheduler', 'exitCode': 1}, {'role': 'worker', 'exitCode': 143}]}
    with patch.object(control, 'task', return_value='worker.py'), pytest.raises(AssertionError):
        control.bootstrap_failure(info, '1' * 32)


def test_proxy_free_controller():
    assert not {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY'}.intersection(
        k.upper() for k in control.control.ENV)
