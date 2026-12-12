"""CPU/API-only entry contract. Phase 2A never launches an evolution or provider.

The original upstream driver cannot establish the required process/container
separation. Direct invocation is unsupported and is denied by the source patch.
Future execution requires a separately approved orchestrator, not an env toggle.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys


def validate(config):
    if config['stage1c_authorized'] is not False or config['verse_remote_api_authorized'] is not False:
        raise ValueError('Phase2A authorization must remain false')
    if config['model_calls_allowed'] is not False or config['hard_token_budget_now'] != 0:
        raise ValueError('Phase2A is zero API and zero Token')
    if config['gpu'] != 0 or config['cpu'] != 12 or config['weights'] != [] or config['retries'] != 0:
        raise ValueError('CPU/API-only frozen settings violated')
    if config['chroot_enabled'] or config['runtime'] != 'rootless-podman+crun':
        raise ValueError('Unsafe backend')
    profile=config['container_profile']
    if profile['engine_uid']!=20001 or profile['engine_rootless_security_flag_required'] is not True or profile['runtime']!='crun' or profile['network']!='none' or profile['cap_drop']!='ALL' or profile['no_new_privileges'] is not True:
        raise ValueError('Frozen rootless role sandbox profile violated')
    if any(profile[key]!='private' for key in ['pid_namespace','ipc_namespace','uts_namespace']):
        raise ValueError('Role namespaces must be private')
    shared = config['shared_future_template']
    for arm in config['arms'].values():
        if arm['shared_template'] != shared:
            raise ValueError('Unequal permissions, history, probe, round or budget envelope')
    return True


def main():
    if sys.platform != 'linux':
        raise SystemExit('Nebula Linux only; Mac execution forbidden')
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--validate-only',action='store_true');a=p.parse_args()
    validate(json.loads(a.config.read_text()))
    if not a.validate_only:
        raise SystemExit('NO_EVOLUTION_LAUNCH_IN_PHASE2A: independent human review required')
    print(json.dumps({'configuration_validated':True,'model_api_calls':0,'tokens':0,'evolution_started':False}))

if __name__=='__main__':main()
