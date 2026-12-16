"""Run the authorized zero-token ROCK production qualification on Nebula."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

from phase2b_rev8_resume.credential_envelope import keypair, open_envelope
from rock_api import NoRedirect, RockAPI
from rock_session import ROCKContainerSession


def read_envelope(cfg, progress):
    private, public = keypair()
    progress(step='awaiting_rock_credential', rock_public_key=public.decode(),
             rock_nonce=cfg['nonce'], rock_public_sha256=sha256(public).hexdigest())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    deadline = time.monotonic() + 250
    while time.monotonic() < deadline:
        try:
            with opener.open(cfg['envelope_get'], timeout=20) as response:
                value = json.loads(response.read(8192))
            key = open_envelope(value, private, public, cfg['run_id'], cfg['nonce'])
            progress(step='checking_direct_rock_api', rock_credential_received=True)
            return key
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise RuntimeError('ROCK encrypted handoff HTTP error') from None
        except urllib.error.URLError:
            raise RuntimeError('ROCK encrypted handoff transport error') from None
        time.sleep(4)
    raise TimeoutError('ROCK credential handoff deadline')


def run(root, output, cfg, progress):
    inputs = json.loads((root / 'private-rock-cases.json').read_bytes())
    slots = threading.BoundedSemaphore(3)
    sessions = []
    api = None
    status = {'selected_swe_backend': 'nebula_podman_oss', 'status': 'fallback',
              'model_key_read': False, 'model_calls': 0, 'model_tokens': 0,
              'nebula_direct_rock_api': False, 'three_simultaneously_alive': False,
              'remaining_active_instances': 0, 'requested_auto_clear_seconds': 4200,
              'runtime_digest_note': 'A pinned image reference and matching /testbed HEAD substitute when runtime Digest is unavailable.'}
    try:
        assert len(inputs) == 3 and len({row['image'] for row in inputs}) == 3
        api = RockAPI(read_envelope(cfg, progress), cfg['rock_user_id'])
        assert not api.list_active(cfg['run_id'])
        status['nebula_direct_rock_api'] = True
        sessions = [ROCKContainerSession(api, row['image'], row['base_commit'], slots,
                                        auto_clear=4200, command_timeout=100) for row in inputs]
        (output / 'rock_experiments.private.json').write_text(json.dumps([s.experiment for s in sessions]) + '\n')
        progress(step='starting_three_rock_sandboxes', rock_experiments=[s.experiment for s in sessions])
        details = [{'slot': i+1} for i in range(3)]
        status['sessions'] = details

        def check(index, phase):
            session = sessions[index]
            detail = details[index]
            try:
                if phase == 'startup':
                    session.start()
                elif phase == 'write':
                    session.step = 'check_ignore'
                    # Reproduce the old hidden-file check without changing the
                    # repository's .gitignore, index policy or patch extractor.
                    for path, field in (('.phase2c_probe', 'legacy_marker_ignored'),
                                        ('phase2c_probe.py', 'marker_ignored')):
                        flag = session.execute(f'git check-ignore --no-index -q -- {path}; printf "%d" $?')
                        if flag not in ('0', '1'):
                            raise RuntimeError('ROCK git check-ignore failed')
                        detail[field] = flag == '0'
                    if detail['marker_ignored']:
                        raise RuntimeError('ROCK probe path excluded by repository')
                    session.step = 'write'
                    message = f'phase2c-qualified-{index}'
                    value = session.execute(f"test ! -e phase2c_probe.py && test ! -e .phase2c_probe && "
                                            f"printf '%s' {message} > phase2c_probe.py && "
                                            "cp phase2c_probe.py .phase2c_probe && cat phase2c_probe.py")
                    if value != message:
                        raise RuntimeError('ROCK write integrity mismatch')
                else:
                    session.step = 'isolation_readback'
                    message = f'phase2c-qualified-{index}'
                    detail['file_matches'] = session.execute('cat phase2c_probe.py') == message
                    detail['legacy_file_matches'] = session.execute('cat .phase2c_probe') == message
                    if not detail['file_matches'] or not detail['legacy_file_matches']:
                        raise RuntimeError('ROCK independent file mismatch')
                    session.step = 'patch'
                    patch = session.get_patch()
                    lines = patch.splitlines()
                    detail['legacy_in_patch'] = '+++ b/.phase2c_probe' in lines
                    detail['marker_in_patch'] = '+++ b/phase2c_probe.py' in lines
                    if (not detail['marker_in_patch'] or '+' + message not in lines
                            or detail['legacy_in_patch'] == detail['legacy_marker_ignored']):
                        raise RuntimeError('ROCK patch content or ignore evidence mismatch')
                detail[phase] = True
            except Exception as error:
                detail[phase] = False
                detail['error_type'] = type(error).__name__
                if str(error).startswith('ROCK '):
                    detail['diagnostic'] = str(error)[:160]
                if session.command_failure:
                    detail['command_failure'] = session.command_failure
            finally:
                detail['step'] = session.step
                if session.started is not None:
                    detail['elapsed_seconds'] = round(time.monotonic()-session.started, 2)
                observed = api.observations.get(session.experiment)
                if observed:
                    detail.update({k: observed[k] for k in ('state', 'isAlive', 'auto_clear_seconds',
                                  'pull_status', 'pull_rate_limited', 'runtime_digest_exposed')})
                    detail['image_match'] = observed['image'] == session.image
                    detail['scope_match'] = (observed['namespace'] == api.PROJECT and
                                             observed['experimentId'] == session.experiment)
            return detail[phase]

        def snapshot():
            if len({s.sid for s in sessions}) != 3:
                raise RuntimeError('ROCK duplicate sandbox identity')
            states = [api.status(s.sid) for s in sessions]
            for session, item in zip(sessions, states):
                if not (item['sandboxId'] == session.sid and item['namespace'] == api.PROJECT
                        and item['experimentId'] == session.experiment and item['image'] == session.image
                        and item['state'] == 'running' and item['isAlive'] is True
                        and (item['auto_clear_seconds'] or 0) >= 3600):
                    raise RuntimeError('ROCK live snapshot failed')
            return [item['auto_clear_seconds'] for item in states]

        with ThreadPoolExecutor(max_workers=3) as pool:
            for phase in ('startup', 'write', 'readback'):
                results = list(pool.map(lambda i: check(i, phase), range(3)))
                progress(step='rock_' + phase, slot_checks=details)
                if not all(results):
                    raise RuntimeError('ROCK failed at ' + phase)
                if phase == 'startup':
                    status['initial_auto_clear_seconds'] = snapshot()
                    status['simultaneous_startup_verified'] = True
        status.update(verified_auto_clear_seconds=snapshot(), three_simultaneously_alive=True,
                      log_verification=[s.receipts for s in sessions])
    except Exception as error:
        status['diagnostic'] = str(error) if type(error) is RuntimeError and str(error).startswith('ROCK ') else type(error).__name__
    finally:
        if sessions:
            (output / 'rock_ids.private.json').write_text(json.dumps(api.created) + '\n')
            with ThreadPoolExecutor(max_workers=3) as pool:
                tasks = [pool.submit(session.close) for session in sessions]
                for task in tasks:
                    try:
                        task.result()
                    except Exception:
                        status['cleanup_retry_required'] = True
            remaining = 0
            for session in sessions:
                try:
                    active = api.list_active(session.experiment)
                    remaining += len(active)
                except Exception:
                    remaining = None
                    break
            status['remaining_active_instances'] = remaining
        if (status['three_simultaneously_alive'] and status['remaining_active_instances'] == 0
                and status.get('cleanup_retry_required') is not True):
            status.update(status='passed', selected_swe_backend='rock_sandbox')
        (output / 'rock_production_gate.json').write_text(json.dumps(status, indent=2) + '\n')
        (output / 'rock_experiments.private.json').write_text(json.dumps([session.experiment for session in sessions]) + '\n')
