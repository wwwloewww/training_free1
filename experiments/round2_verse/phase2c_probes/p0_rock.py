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
        barrier = threading.Barrier(3)
        sessions = [ROCKContainerSession(api, row['image'], row['base_commit'], slots,
                                        auto_clear=4200, command_timeout=100) for row in inputs]
        progress(step='starting_three_rock_sandboxes')

        def verify(index):
            session = sessions[index]
            try:
                session.start()
                barrier.wait(570)
                snapshot = [api.status(item.sid) for item in sessions]
                assert all(item['state'] == 'running' and item['isAlive'] is True for item in snapshot)
                message = f'phase2c-qualified-{index}'
                value = session.execute(f"printf '%s' {message} > .phase2c_probe && cat .phase2c_probe")
                assert value == message and message in session.get_patch()
                barrier.wait(220)
                return snapshot[index]['auto_clear_seconds'], session.receipts
            except BaseException:
                barrier.abort()
                raise

        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = list(pool.map(verify, range(3)))
        status.update(three_simultaneously_alive=True, verified_auto_clear_seconds=[row[0] for row in rows],
                      log_verification=[row[1] for row in rows])
    except Exception as error:
        status['diagnostic'] = str(error) if type(error) is RuntimeError and str(error).startswith('ROCK ') else type(error).__name__
    finally:
        if sessions:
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
