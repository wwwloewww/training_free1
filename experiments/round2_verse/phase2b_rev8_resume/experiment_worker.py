"""Trusted Nebula calibrated workloads; prior ledger carried without reset; keys only in RAM."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from .status_state import WorkerState
from .budget import BudgetStop
from .epoch_budget import EpochBudget
from .scheduler import DispatchSmoother
from .broker import Phase2BBroker
from .gate_policy import authorize_provider
from .credential_envelope import keypair, open_envelope
from .rpc import start_role_server
from .model_policy import load_solver_lock

def main():
    if sys.platform != 'linux' or os.geteuid() != 0:
        raise RuntimeError('Trusted Nebula CPU host only')
    root = Path.cwd()
    out = root / 'output'
    out.mkdir()
    out.chmod(511)
    private = json.loads((root / 'private-probes.json').read_text())
    manifest = json.loads((root / 'source-manifest.json').read_text())
    stage = private['stage']
    assert stage in ('2B-2', '2B-3') and private['mode'] == 'phase2b_rev8_resume_metered_experiment' and (private['model_calls_allowed'] is True)
    sys.path.insert(0, str(root / 'patched'))
    if sys.version_info < (3, 11):
        import tomli
        sys.modules['tomllib'] = tomli
    for name, sha in manifest['files'].items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != sha:
            raise PermissionError('Execution source changed')
    approval = {'config_path': root / 'phase2b_rev8_resume/config.json', 'gate_files': {k: root / 'gates' / (k + '.json') for k in private['expected_gate_hashes']}, 'expected_gate_hashes': private['expected_gate_hashes']}
    config = authorize_provider(approval['config_path'], stage, approval['gate_files'], approval['expected_gate_hashes'])
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    status_lock = threading.RLock()
    done = threading.Event()
    state = WorkerState(status_lock, {'mode': private['mode'], 'phase': stage, 'status': 'preparing', 'model_api_calls': 0, 'api_tokens': 0, 'model_credentials_received': False, 'started_unix': time.time()})
    budget = None
    ledger_export = None
    exit_code = 1

    def put(url, data, ctype):
        with opener.open(urllib.request.Request(url, data=data, method='PUT', headers={'Content-Type': ctype}), timeout=180) as response:
            if response.status not in (200, 201):
                raise RuntimeError('Evidence PUT failed')

    def status():
        with status_lock:
            value = {**state, 'heartbeat_unix': time.time()}
        if budget is not None:
            e = budget.export()
            value.update(model_api_calls=len(e['events']), api_tokens=e['confirmed_tokens'], charged_tokens=e['confirmed_plus_retained_reservations'], unknown_requests=e['unknown_requests'], revision_unknown_requests=e['revision_unknown_requests'], historical_unknown_requests=e['historical_unknown_requests'], rev8_model_api_calls=len(e['events']) - 1235, rev8_api_tokens=e['confirmed_tokens'] - 5840709)
        put(private['status_put'], json.dumps(value).encode(), 'application/json')

    def heartbeat():
        while not done.wait(15):
            try:
                status()
            except Exception:
                pass
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        snapshot = out / 'reviewed-source-snapshot'
        snapshot.mkdir()
        for name in manifest['files']:
            p = snapshot / name
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, p)
        shutil.copyfile(root / 'source-manifest.json', snapshot / 'source-manifest.json')
        with status_lock:
            state.update(status='building_offline_environment')
        status()
        import subprocess
        with (out / 'setup.log').open('w') as log:
            cp = subprocess.run([sys.executable, 'setup_rootless.py'], stdout=log, stderr=log, timeout=1500)
        if cp.returncode:
            raise RuntimeError('Offline probe environment failed')
        from .restore_imo_inputs import restore
        restore({'model_calls_allowed': False, 'hard_token_budget': 0, 'prepared_inputs_get': private['prepared_inputs_get']}, json.loads((root / 'imo_input_restore_plan.json').read_text()), out / 'imo-inputs')
        engine = json.loads((root / 'engine-config.json').read_text())
        for path in [out / 'imo-inputs', *(out / 'imo-inputs').rglob('*')]:
            os.chown(path, engine['container_host_uid'], engine['container_host_gid'])
            path.chmod(448 if path.is_dir() else 256)
        private_key, public_key = keypair()
        with status_lock:
            state.update(status='awaiting_encrypted_credential', ephemeral_public_key=public_key.decode(), public_key_sha256=hashlib.sha256(public_key).hexdigest(), credential_nonce=private['credential_nonce'])
        status()
        deadline = time.monotonic() + 1200
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError('Credential handoff expired; no provider call')
            try:
                with opener.open(private['envelope_receipt_get'], timeout=30) as response:
                    ack = json.load(response)
                with opener.open(private['envelope_get'], timeout=30) as response:
                    raw = response.read()
                if hashlib.sha256(raw).hexdigest() != ack['sha256'] or ack['CLI_full_byte_readback_verified'] is not True:
                    raise PermissionError('Encrypted handoff was not independently CLI verified')
                key = open_envelope(json.loads(raw), private_key, public_key, private['run_id'], private['credential_nonce'])
                break
            except urllib.error.HTTPError as error:
                if error.code != 404:
                    raise
                time.sleep(5)
        del private_key
        with status_lock:
            state.update(status='credential_received', model_credentials_received=True)
        status()
        from .native_streaming import collect_sse
        from .codec_core import NoRedirect
        base_url = private['base_url'].rstrip('/')
        transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
        from .task_cache import restore_members
        spec = private['prior_ledger']
        member = spec['member']
        restored = restore_members(spec['archive_get'], spec, {member: {'sha256': spec['member_sha256'], 'bytes': spec['member_bytes']}})
        ledger_path = out / 'production-ledger.sqlite'
        ledger_path.write_bytes(restored[member])
        ledger_path.chmod(384)
        budget = EpochBudget(ledger_path)
        dispatch_smoother = DispatchSmoother(1.0)
        prior = budget.export()
        original_rows = budget.db.execute('SELECT * FROM events ORDER BY rowid').fetchall()
        with status_lock:
            state.update(prior_confirmed_tokens=prior['confirmed_tokens'], prior_model_calls=len(prior['events']), prior_ledger_SHA=spec['member_sha256'])
        (out / 'ledger_carry_receipt.json').write_text(json.dumps({'source_archive_sha256': spec['sha256'], 'source_archive_bytes': spec['bytes'], 'ledger_member_sha256': spec['member_sha256'], 'prior_confirmed_tokens': prior['confirmed_tokens'], 'prior_calls': len(prior['events']), 'prior_unknown_requests': prior['unknown_requests'], 'budget_reset': False}, indent=2) + '\n')
        solver_lock = load_solver_lock(approval)
        expected_response_models = {'qwen4-max': 'qwen4-max', solver_lock['model']: solver_lock['response_model_id']}
        with status_lock:
            state.update(locked_executor=solver_lock['model'], locked_response_model_id=solver_lock['response_model_id'])
        rawdir = out / 'provider-responses'
        rawdir.mkdir()

        def provider_factory(checked):
            if checked != config:
                raise PermissionError('Provider policy changed')

            def provider(body):
                tag = uuid.uuid4().hex
                started = time.monotonic()
                record = {'model': body['model'], 'request': body, 'automatic_retries': 0, 'fallbacks': 0, 'episode_id': getattr(budget.context, 'episode_id', None)}
                try:
                    data = {**body, 'stream': True, 'stream_options': {'include_usage': True}}
                    request = urllib.request.Request(base_url + '/chat/completions', data=json.dumps(data).encode(), method='POST', headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'Connection': 'close'})
                    dispatch_smoother.before_dispatch(body['model'])
                    with transport.open(request, timeout=600) as response:
                        result = collect_sse(response, max_seconds=3600, started=started)
                    record['response'] = result
                    if result.get('model') != expected_response_models.get(body['model']):
                        record['model_identity_mismatch'] = True
                    return result
                except BaseException as error:
                    record.update(error_type=type(error).__name__, HTTP_status=getattr(error, 'code', None), stream_transport=getattr(error, 'transport', None))
                    if isinstance(error, urllib.error.HTTPError):
                        record['request_id'] = error.headers.get('x-request-id') or error.headers.get('x-dashscope-request-id')
                        try:
                            payload = json.loads(error.read())
                            record['provider_error_code'] = payload.get('code') or payload.get('error', {}).get('code')
                        except Exception:
                            pass
                    raise
                finally:
                    record['latency_seconds'] = time.monotonic() - started
                    text = json.dumps(record, ensure_ascii=False).replace(key, '[redacted credential]')
                    (rawdir / (tag + '.json')).write_text(text + '\n')
            return provider
        base = Phase2BBroker(budget, stage, config, provider_factory=provider_factory, approval=approval)

        class TrackedBroker:

            def __init__(self):
                self.condition = threading.Condition()
                self.active = 0
                self.stopped = False
                self.episode_tags = {}
                self.maximum_active = 0

            def __getattr__(self, name):
                return getattr(base, name)

            def tag_capability(self, capability, episode_id):
                with self.condition:
                    self.episode_tags[capability] = episode_id

            def halt_new_requests(self):
                with self.condition:
                    self.stopped = True
                budget.close_admission()

            def dispatch(self, capability, body):
                with self.condition:
                    if self.stopped:
                        raise BudgetStop('No calls after stopped worker')
                    self.active += 1
                    self.maximum_active = max(self.maximum_active, self.active)
                    with status_lock:
                        state['maximum_active_requests'] = self.maximum_active
                previous = getattr(budget.context, 'episode_id', None)
                budget.context.episode_id = self.episode_tags.get(capability)
                try:
                    result = base.dispatch(capability, body)
                    if result.get('model') != expected_response_models[base.bindings[base.role_for(capability)]]:
                        raise RuntimeError('Exact primary provider model identity mismatch')
                    return result
                finally:
                    budget.context.episode_id = previous
                    with self.condition:
                        self.active -= 1
                        self.condition.notify_all()

            def stop_and_drain(self):
                with self.condition:
                    self.stopped = True
                    budget.close_admission()
                    if not self.condition.wait_for(lambda: self.active == 0, timeout=4500):
                        raise RuntimeError('In-flight provider accounting did not drain')
        tracked = TrackedBroker()
        try:
            from .stage_program import workload
            outcome = workload(root, private, tracked, budget, state, status)
            with status_lock:
                state.update(stage_program_passed=outcome['status'] == 'passed')
            exit_code = 0
        finally:
            tracked.stop_and_drain()
            (out / 'rejections.json').write_text(json.dumps(base.rejections, indent=2) + '\n')
    except BaseException as error:
        with status_lock:
            state.update(status='failed', error_type=type(error).__name__, error_message=str(error)[:220], stop_loss=True, no_automatic_rerun=True)
    finally:
        done.set()
        thread.join(timeout=20)
        if budget is not None:
            assert budget.db.execute('SELECT * FROM events ORDER BY rowid LIMIT ?', (len(original_rows),)).fetchall() == original_rows
            (out / 'historical_ledger_rows_unchanged.json').write_text(json.dumps({'prior_rows': len(original_rows), 'historical_rows_unchanged': True, 'historical_rows_sha256': hashlib.sha256(json.dumps(original_rows, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()}) + '\n')
            ledger_export = budget.export()
            (out / 'ledger_export.json').write_text(json.dumps(ledger_export, indent=2) + '\n')
            with status_lock:
                state.update(model_api_calls=len(ledger_export['events']), api_tokens=ledger_export['confirmed_tokens'], charged_tokens=ledger_export['confirmed_plus_retained_reservations'], unknown_requests=ledger_export['unknown_requests'])
            (out / 'client_dispatches.json').write_text(json.dumps(dispatch_smoother.receipts, indent=2) + '\n')
            budget.close()
            budget = None
        if (root / 'engine-namespace.json').exists():
            from engine_ns import stop
            stop(root)
        with status_lock:
            state.update(exit_code=exit_code, finished_unix=time.time(), status='completed' if exit_code == 0 else 'failed')
        (out / 'worker_summary.json').write_text(json.dumps(state, indent=2) + '\n')
        from evidence import pack
        payload, artifact = pack(out)
        put(private['results_put'], payload, 'application/octet-stream')
        del payload
        with status_lock:
            state.update(artifact=artifact, terminal=True)
        status()
    return exit_code
if __name__ == '__main__':
    raise SystemExit(main())
