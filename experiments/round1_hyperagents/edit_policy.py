"""Actor-code permissions; trusted evaluation/proxy/search live outside it."""
from pathlib import PurePosixPath
import re

PROTECTED_ROOTS = {'domains', 'data', 'evaluator', 'infra', 'experiments',
                   'proxy', 'runner', 'eval_history', 'test_vault', 'vault',
                   'scheduler', 'ledger', '.git'}
PROTECTED_FILES = {'select_next_parent.py', 'selector.py', 'firewall.py',
                   'rpc_gateway.py', 'solver_runner.py', 'coach_runner.py',
                   'private-rpc.json', 'model_map.json', 'proxy_config.json',
                   'proxy.py', 'ledger.py', 'scheduler.py', 'service.py', 'sdk_transport.py'}
PROTECTED_FILES.update({'stage1b_rpc.py','stage1b_worker.py','stage1b_driver.py',
                        'stage1b_coach_runner.py','question_runner.py','stage1b_coordinator.py',
                        'request_bounds.py','sandbox_limits.py','stage1b_runtime.py',
                        'stage1b_assets.py','stage1b_rules.py','stage1b_container_selftest.py'})
PROTECTED_FILES.update({'stage1b_replay_driver.py','rate_gate.py','private-stage1b.json'})
PROTECTED_FILES.update({'stage1b_reconcile_audit.py','stage1b_resume_prepare.py','stage1b_seed_resume_prepare.py'})


def editable(name, arm='I_0'):
    if not re.fullmatch(r'[A-Za-z0-9_./-]+', name):
        return False
    path = PurePosixPath(name)
    if path.is_absolute() or any(p in ('.', '..') or p.startswith('.') for p in path.parts):
        return False
    if any('test' in p.lower() for p in path.parts):
        return False
    if path.parts[0] in PROTECTED_ROOTS or path.name in PROTECTED_FILES:
        return False
    if arm == 'I_textbook':
        return name == 'task_agent.py'
    if arm != 'I_0':
        raise ValueError('Unrecognized Stage1A coach arm')
    if name in ('task_agent.py', 'meta_agent.py', 'IMPROVEMENTS_LOG.md', 'CHANGES_SUMMARY.md'):
        return True
    # agent/ and utils/ here contain only actor-owned source copies. The
    # actual selector, evaluator, ledger, gateway and guards are separate
    # immutable host/runner modules and never imported from this tree.
    return path.suffix in ('.py', '.json', '.md', '.txt', '.sh', '.yaml', '.yml')
