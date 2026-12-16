"""One trusted Nebula worker for sequential P1, P2 and P3."""

import json
import os
from pathlib import Path
import subprocess
import sys

from phase2b_rev8_resume.restore_imo_inputs import restore
from envelopes import receive
from policy import verify
from probe_ledger import ProbeLedger
from provider import NATIVE_LIMITS, ProbeBroker
from rock_api import RockAPI


class WorkerContext:
    def __init__(self, root, output, cfg, approval, ledger, key, rock):
        self.root, self.output, self.cfg = root, output, cfg
        self.approval, self.ledger, self.key, self.rock = approval, ledger, key, rock
        self.swe_plan = json.loads((root / 'swe_source_plan.json').read_text())

    def broker(self, stage, model):
        return ProbeBroker(self.ledger, stage=stage, model=model, base_url=self.cfg['base_url'],
                           key=self.key, rawdir=self.output / 'provider-responses',
                           approval=self.approval)


def write(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n')


def run(root, output, cfg, progress):
    from model_probes import coach, imo
    from swe_probe import run as swe

    approval = verify(root/'p0_acceptance.json', root/'paid_authorization.json')
    assert cfg['hard_token_budget'] == approval['max_total_tokens'] and cfg['model_calls_allowed'] is True
    selected = approval['selected_swe_backend']
    assert cfg['swe_cases'] == json.loads((root/'swe_slice_plan.json').read_bytes())['micro_validation3_case_ids']
    assert len(cfg['swe_cases']) == len(set(cfg['swe_cases'])) == 3
    bounds = json.loads((root / 'native_request_bounds.json').read_text())
    assert {model: (v['input_ceiling'], v['extra_reasoning_reserve'], v['historical_floor'])
            for model, v in bounds['models'].items()} == NATIVE_LIMITS
    planned = json.loads((root / 'cell3b_spec.json').read_text())
    assert planned['models'] == ['MiniMax-M2.5', 'glm-5', 'deepseek-v4-pro']
    assert planned['max_concurrent_provider_requests'] == 1 and planned['maximum_model_calls'] == 24

    progress(step='setup_paid_rootless')
    with (output / 'setup.private.log').open('w') as log:
        subprocess.run([sys.executable, 'setup_rootless.py'], check=True, timeout=1500, stdout=log, stderr=log)
    # The archive contains only separately approved source validation input.
    restore({**cfg, 'model_calls_allowed': False, 'hard_token_budget': 0},
            json.loads((root / 'imo_input_restore_plan.json').read_text()), output / 'imo-inputs')
    engine = json.loads((root / 'engine-config.json').read_text())
    for path in (output / 'imo-inputs', *(output / 'imo-inputs').rglob('*')):
        os.chown(path, engine['container_host_uid'], engine['container_host_gid'])
        path.chmod(0o700 if path.is_dir() else 0o400)

    ledger = ProbeLedger(output / approval['ledger'])
    rock = None
    try:
        secrets = receive(cfg, progress)
        rock = RockAPI(secrets['rock'], cfg['rock_user_id'])
        ctx = WorkerContext(root, output, cfg, approval, ledger, secrets['bailian'], rock)
        del secrets

        def monitor(**fields):
            snap = ledger.export()
            progress(**fields, model_api_calls=len(snap['events']), api_tokens=snap['confirmed_tokens'],
                     unknown_requests=snap['unknown_requests'], charged_tokens=snap['confirmed_plus_retained_reservations'])
        ctx.progress = monitor
        progress(step='2C-P1')
        write(output / 'cell3b_coach_probes.json', coach(ctx, planned['models'], planned))
        if ledger.export()['stopped']:
            raise RuntimeError('Global stop after coach probes')
        progress(step='2C-P2')
        write(output / 'cell3a_imo_executor_probes.json', imo(ctx, ['glm-5', 'deepseek-v4-pro']))
        if ledger.export()['stopped']:
            raise RuntimeError('Global stop after IMO probes')
        progress(step='2C-P3')
        write(output / 'cell3a_swe_minimax_probe.json', swe(ctx, cfg['swe_cases'], selected))
    finally:
        evidence = ledger.export()
        progress(model_api_calls=len(evidence['events']), api_tokens=evidence['confirmed_tokens'],
                 charged_tokens=evidence['confirmed_plus_retained_reservations'])
        write(output / 'ledger_export.private.json', evidence)
        write(output / 'token_summary.json', {**{k: v for k, v in evidence.items() if k != 'events'},
              'calls': len(evidence['events']),
              'by_stage': {stage: sum(e['used'] if e['state'] in ('settled', 'bound_violation') else e['reserved']
                                     for e in evidence['events'] if e['stage'] == stage)
                           for stage in ('2C-P1', '2C-P2', '2C-P3')}})
        ledger.db.close()
        if rock:
            write(output/'sandbox.private.json', dict(created=rock.created, observations=rock.observations))
            counts = [len(rock.list_active(exp)) for exp in rock.created]
            write(output/'sandbox_shutdown.json', dict(experiments=len(counts), active_counts=counts))
            assert not any(counts)
        if evidence['stopped']:
            raise RuntimeError('Global budget stop')
