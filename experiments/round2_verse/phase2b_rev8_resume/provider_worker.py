"""Trusted Nebula synthetic probes, metered before transport; no key on disk."""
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
from .budget import BudgetStop
from .status_state import WorkerState
from .epoch_budget import EpochBudget
from .scheduler import DispatchSmoother
from .carry_policy import decide, hashes, qualification_zero_unknown
from .broker import Phase2BBroker
from .gate_policy import authorize_provider
from .credential_envelope import keypair, open_envelope
from .rpc import start_role_server
from .model_policy import ExecutorLadder, resolve_catalog, coach_reuse_decision, CORE_FILES, E1_ALIAS, E2_ALIAS, OPTIONALS, family

def main():
    raise PermissionError('Rev8 2B-1 is carry-only; fresh provider probes are not authorized')
    if sys.platform != 'linux' or os.geteuid() != 0:
        raise RuntimeError('Trusted Nebula CPU host only')
    root = Path.cwd()
    out = root / 'output'
    out.mkdir()
    out.chmod(511)
    private = json.loads((root / 'private-probes.json').read_text())
    manifest = json.loads((root / 'source-manifest.json').read_text())
    assert private['mode'] == 'phase2b_rev8_resume_provider_probes' and private['stage'] == '2B-1' and (private['model_calls_allowed'] is True)
    for name, sha in manifest['files'].items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != sha:
            raise PermissionError('Execution source changed')
    approval = {'config_path': root / 'phase2b_rev8_resume/config.json', 'gate_files': {'2B-0': root / 'gates/2B-0.json'}, 'expected_gate_hashes': private['expected_gate_hashes']}
    config = authorize_provider(approval['config_path'], '2B-1', approval['gate_files'], approval['expected_gate_hashes'])
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    status_lock = threading.RLock()
    done = threading.Event()
    state = WorkerState(status_lock, {'mode': private['mode'], 'phase': '2B-1', 'status': 'preparing', 'model_api_calls': 0, 'api_tokens': 0, 'model_credentials_received': False, 'started_unix': time.time()})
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
            value.update(model_api_calls=len(e['events']), api_tokens=e['confirmed_tokens'], charged_tokens=e['confirmed_plus_retained_reservations'], unknown_requests=e['unknown_requests'], revision_unknown_requests=e['revision_unknown_requests'], historical_unknown_requests=e['historical_unknown_requests'], rev7_model_api_calls=len(e['events']) - state.get('historical_model_calls', 0), rev7_api_tokens=e['confirmed_tokens'] - state.get('historical_confirmed_tokens', 0))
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
        carry = private['prior_ledger']
        member = carry['member']
        wanted = {carry['member']: {'sha256': carry['member_sha256'], 'bytes': carry['member_bytes']}, **carry['coach_members']}
        recovered = restore_members(carry['archive_get'], carry, wanted)
        ledger_path = out / 'production-ledger.sqlite'
        ledger_path.write_bytes(recovered[member])
        ledger_path.chmod(384)
        budget = EpochBudget(ledger_path)
        dispatch_smoother = DispatchSmoother(2.0)
        inherited = budget.export()
        prior_ids = {e['request_id'] for e in inherited['events']}
        assert len(prior_ids) == carry['expected_prior_calls'] == 885 and inherited['confirmed_tokens'] == carry['expected_prior_tokens'] == 1974025 and (inherited['unknown_requests'] == 1) and (inherited['confirmed_plus_retained_reservations'] == 2274025) and (inherited['stopped'] is False)
        original_rows = budget.db.execute('SELECT * FROM events ORDER BY rowid').fetchall()
        original_rows_sha = hashlib.sha256(json.dumps(original_rows, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()
        with status_lock:
            state.update(historical_model_calls=885, historical_confirmed_tokens=1974025, budget_reset=False)
        (out / 'ledger_carry_receipt.json').write_text(json.dumps({'source_archive_sha256': carry['sha256'], 'ledger_member_sha256': carry['member_sha256'], 'prior_calls': 885, 'prior_confirmed_tokens': 1974025, 'prior_unknown_requests': 1, 'prior_unknown_reservations': 300000, 'historical_event_rows_sha256': original_rows_sha, 'persisted_budget_policy_unchanged': True, 'budget_reset': False}, indent=2) + '\n')
        identity_pins = {}
        identity_lock = threading.RLock()

        def allowed_identity(requested, returned):
            if not isinstance(returned, str) or not returned:
                return False
            if requested == E1_ALIAS:
                return family('E1', returned)
            if requested == E2_ALIAS:
                return family('E2', returned)
            if requested == 'deepseek-v4-pro':
                return bool(__import__('re').fullmatch('deepseek-v4-pro(?:-\\d{4}-\\d{2}-\\d{2}|-\\d{4})?', returned))
            if requested == 'MiniMax-M2.5':
                return returned.lower() == 'minimax-m2.5'
            return returned == requested
        rawdir = out / 'provider-responses'
        rawdir.mkdir()

        def provider_factory(checked):
            if checked != config:
                raise PermissionError('Provider policy changed')

            def provider(body):
                tag = uuid.uuid4().hex
                started = time.monotonic()
                record = {'model': body['model'], 'request': body, 'automatic_retries': 0, 'fallbacks': 0}
                try:
                    data = {**body, 'stream': True, 'stream_options': {'include_usage': True}}
                    request = urllib.request.Request(base_url + '/chat/completions', data=json.dumps(data).encode(), method='POST', headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json', 'Connection': 'close'})
                    dispatch_smoother.before_dispatch(body['model'])
                    with transport.open(request, timeout=600) as response:
                        result = collect_sse(response, max_seconds=3600, started=started)
                    record['response'] = result
                    with identity_lock:
                        actual = result.get('model')
                        pin = identity_pins.get(body['model'])
                        if allowed_identity(body['model'], actual) and pin is None:
                            identity_pins[body['model']] = actual
                            pin = actual
                        record['model_identity_mismatch'] = not allowed_identity(body['model'], actual) or actual != pin
                        record['pinned_response_model_id'] = pin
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
        carried = json.loads((root / 'phase2b_rev8_resume/carried_probe_evidence.json').read_text())
        old_aggregate = json.loads(recovered['output/provider_probes.private.json'])
        assert old_aggregate == carried['aggregate']
        old_E1_summary = json.loads(recovered['output/model-1/result/probe_summary.json'])
        assert sum((d['passed'] for d in old_E1_summary['dialogs'])) == 20 and old_E1_summary['stress_dialog']['passed'] and all((b['passed'] for b in old_E1_summary['boundaries']))
        carry_decision = decide(hashes(root / 'phase2b_rev8_resume'), carried['archive_receipts'], old_aggregate)
        assert carry_decision == {k: v for k, v in json.loads((root / 'phase2b_rev8_resume/carry_over_decision.json').read_text()).items() if k in carry_decision}
        ids = []
        resolved = {'E1': 'qwen3.7-plus-2026-05-26', 'E2': 'qwen3.8-flash'}
        catalog_sha = old_aggregate['catalog_snapshot_sha256']
        (out / 'executor_catalog_resolution.json').write_text(json.dumps({'catalog_requests': 0, 'catalog_carried_from_Rev6': True, 'catalog_snapshot_sha256': catalog_sha, 'resolved': resolved, 'no_new_model_resolution_or_substitution': True}, indent=2) + '\n')
        evidence_raw = (root / 'phase2b_rev8_resume/official_probe_limits.json').read_bytes()
        bounds = json.loads(evidence_raw)['probe_bounds']
        evidence_sha = hashlib.sha256(evidence_raw).hexdigest()
        bounds = {m: {**v, 'official_limit_evidence_sha256': evidence_sha} for m, v in bounds.items()}
        from remote_tests import offline
        engine = json.loads((root / 'engine-config.json').read_text())
        code = out / 'probe-code'
        code.mkdir()
        for name in ['frontend_bridge.py', 'phase2b_rev8_resume/__init__.py', 'phase2b_rev8_resume/codec.py', 'phase2b_rev8_resume/codec_core.py', 'phase2b_rev8_resume/pid_isolation.py', 'phase2b_rev8_resume/probe_actor.py', 'phase2b_rev8_resume/scheduler.py']:
            p = code / name
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, p)
        results = []

        def run_model(model, role, mandatory, candidate):
            with status_lock:
                state.update(status='probing', model=model)
            status()
            folder = out / ('model-' + str(len(results)))
            folder.mkdir()
            inputs = folder / 'input'
            output = folder / 'result'
            sock = folder / 'broker'
            for p in (inputs, output, sock):
                p.mkdir()
                p.chmod(493)
            os.chown(output, engine['container_host_uid'], engine['container_host_gid'])
            bindings = {role: model}
            broker = Phase2BBroker(budget, '2B-1', config, provider_factory=provider_factory, approval=approval, bindings=bindings, probe_only=True, probe_bounds=bounds)

            class TrackedBroker:

                def __init__(self):
                    self.condition = threading.Condition()
                    self.active = 0
                    self.stopped = False

                def role_for(self, capability):
                    return broker.role_for(capability)

                def dispatch(self, capability, body):
                    with self.condition:
                        if self.stopped:
                            raise BudgetStop('No new calls after probe stop')
                        self.active += 1
                    try:
                        return broker.dispatch(capability, body)
                    finally:
                        with self.condition:
                            self.active -= 1
                            self.condition.notify_all()

                def stop_and_drain(self):
                    with self.condition:
                        self.stopped = True
                        if not self.condition.wait_for(lambda: self.active == 0, timeout=4500):
                            raise TimeoutError('In-flight request accounting did not drain')
            tracked = TrackedBroker()
            count = config['probe_suite']['primary_dialogs' if mandatory else 'candidate_dialogs']
            channels = {'boundary': {'max_requests': 3}}
            channels.update({'dialog-' + str(i): {'max_requests': 6} for i in range(count)})
            if mandatory:
                channels['stress'] = {'max_requests': 12}
            role_servers = []
            try:
                for channel, details in channels.items():
                    cap = broker.issue(role, details['max_requests'])
                    details['capability'] = cap
                    server, broker_thread = start_role_server(sock / (channel + '.sock'), tracked, cap, lambda *a: (_ for _ in ()).throw(PermissionError('No task tools in synthetic probes')))
                    role_servers.append((server, broker_thread, sock / (channel + '.sock')))
                probe = {'model': model, 'role': role, 'dialog_count': count, 'dialog_concurrency': 2 if model == 'qwen4-max' else 5 if mandatory else 1, 'stress_cooldown_seconds': 30.0 if model == 'qwen4-max' else 0.0, 'standard_turns': 6, 'stress_turns': 12 if mandatory else 0, 'host_pid_namespace': os.readlink('/proc/self/ns/pid'), 'channels': channels}
                (inputs / 'probe.json').write_text(json.dumps(probe))
                (folder / 'probe_plan.json').write_text(json.dumps({**probe, 'channels': {k: {'max_requests': v['max_requests']} for k, v in channels.items()}}, indent=2) + '\n')
                try:
                    cp = offline(['-m', 'phase2b_rev8_resume.probe_actor'], [(code, '/code', 'ro'), (inputs, '/input', 'ro'), (output, '/output', 'rw'), (sock, '/broker', 'ro')], env=['PYTHONPATH=/code', 'VERSE_ROLE=' + role, 'VERSE_BROKER_CAPABILITY=' + channels['boundary']['capability']], timeout=3 * 3600)
                except (TimeoutError, subprocess.TimeoutExpired) as error:
                    from types import SimpleNamespace
                    cp = SimpleNamespace(returncode=1, stdout='', stderr='Optional model bounded timeout; quarantined without retry: ' + type(error).__name__)
                (folder / 'stdout.log').write_text(cp.stdout)
                (folder / 'stderr.log').write_text(cp.stderr)
            finally:
                (inputs / 'probe.json').unlink(missing_ok=True)
                for server, broker_thread, path in role_servers:
                    server.shutdown()
                    server.server_close()
                    broker_thread.join()
                    path.unlink(missing_ok=True)
                tracked.stop_and_drain()
            summary = json.loads((output / 'probe_summary.json').read_text()) if (output / 'probe_summary.json').exists() else {'passed': False, 'reason': 'probe container failed before report', 'closed_loop_rate': None}
            events = [r for r in budget.export()['events'] if r['model'] == model and r['request_id'] not in prior_ids]
            unknown = sum((r['state'] in ('unknown', 'pending') for r in events))
            identity_fault = any((json.loads(p.read_text()).get('model_identity_mismatch') for p in rawdir.glob('*.json') if json.loads(p.read_text())['model'] == model))
            result = {'model': model, 'candidate': candidate, 'role': role, 'mandatory': mandatory, 'folder': folder.name, 'closed_loop_rate': summary.get('closed_loop_rate'), 'planned_dialogs': count, 'attempted_dialogs': summary.get('attempted_dialogs'), 'dialogs_completed': sum((d['passed'] for d in summary.get('dialogs', []))), 'all_standard_dialogs_reached_own_terminal_state': summary.get('all_standard_dialogs_reached_own_terminal_state'), 'censored_by_other_dialog': summary.get('standard_dialogs_censored_by_other_dialog'), 'uncensored_measurement_complete': summary.get('uncensored_measurement_complete'), 'budget_guard_blocked_requests': summary.get('budget_guard_blocked_requests'), 'single_step_decode_valid_rate': summary.get('single_step_decode_valid_rate'), 'long_stress_passed': summary.get('stress_dialog', {}).get('passed') if summary.get('stress_dialog') else None, 'unknown_requests': unknown, 'model_identity_mismatch': identity_fault, 'response_model_id': identity_pins.get(model), 'automatic_retries': summary.get('automatic_retries'), 'fallbacks': summary.get('fallbacks'), 'calls': len(events), 'confirmed_tokens': sum((e['used'] or 0 for e in events)), 'boundary_summary': summary.get('boundaries', []), 'formal_evolution': 'fail_closed_pending_human_review' if not mandatory else 'registered_Qwen_only', 'native_limit_evidence_sha256': evidence_sha}
            result['passed'] = bool(cp.returncode == 0 and summary['passed'] and ((summary.get('closed_loop_rate') or 0) >= 0.95) and (result['dialogs_completed'] >= (19 if mandatory else 10)) and (result['attempted_dialogs'] == count) and (result['all_standard_dialogs_reached_own_terminal_state'] is True) and (result['censored_by_other_dialog'] == 0) and (result['uncensored_measurement_complete'] is True) and (not mandatory or result['long_stress_passed'] is True) and (unknown == 0) and (not identity_fault) and (result['automatic_retries'] == result['fallbacks'] == 0))
            result['status'] = 'passed' if result['passed'] else 'failed'
            return result
        coach = run_model('qwen4-max', 'optimizer', True, 'coach')
        results.append(coach)
        old_solver = next((r for r in old_aggregate['models'] if r.get('candidate') == 'E1'))
        if carry_decision['E1_result_carried']:
            solver = {**old_solver, 'folder': None, 'status': 'carried_from_Rev6', 'calls': 0, 'confirmed_tokens': 0, 'source_calls': old_solver['calls'], 'source_confirmed_tokens': old_solver['confirmed_tokens'], 'result_carried': True}
            solver_lock = old_aggregate['solver_lock']
        else:
            solver = run_model('qwen3.7-plus-2026-05-26', 'executor', True, 'E1')
            ladder = ExecutorLadder(resolved)
            solver_lock = ladder.record('E1', solver)
        results.append(solver)
        results.append({'candidate': 'E2', 'model': 'qwen3.8-flash', 'mandatory': False, 'status': 'skipped_E1_locked' if solver_lock else 'not_authorized_Rev7_E1_only', 'passed': False, 'calls': 0, 'folder': None})
        diagnostics = []
        for declared in OPTIONALS:
            old_row = next((r for r in old_aggregate['models'] if r.get('candidate') == 'optional:' + declared))
            if carry_decision['optional_diagnostics_carried']:
                row = {**old_row, 'folder': None, 'status': 'carried_from_Rev6_diagnostic_failed' if not old_row['passed'] else 'carried_from_Rev6', 'calls': 0, 'confirmed_tokens': 0, 'source_calls': old_row['calls'], 'source_confirmed_tokens': old_row['confirmed_tokens'], 'result_carried': True}
            else:
                row = run_model(declared, 'executor', False, 'optional:' + declared)
            results.append(row)
            diagnostics.append(declared)
        qualified = bool(coach['passed'] and solver_lock and qualification_zero_unknown(coach, solver))
        value = {'models': results, 'primary_gate_passed': qualified, 'solver_lock': solver_lock, 'registered_order': ['E1', 'E2'], 'catalog_snapshot_sha256': catalog_sha, 'resolved_candidates': resolved, 'optional_diagnostics_completed': diagnostics, 'carry_over_decision': carry_decision, 'coach_carry_decision': {'coach_result_carried': False, 'coach_full_probe_required': True}, 'qualification_unknown_scope': 'Rev7 coach plus carried zero-unknown Rev6 E1; historical300K remains charged'}
        (out / 'provider_probes.private.json').write_text(json.dumps(value, indent=2) + '\n')
        (out / 'carry_over_receipt.json').write_text(json.dumps({**carry_decision, 'source_archive_sha256': carry['sha256'], 'source_aggregate_member_sha256': carry['coach_members']['output/provider_probes.private.json']['sha256'], 'prior_E1_raw_summary_verified': True, 'new_E1_or_optional_calls': sum((r['calls'] for r in results if r['candidate'] != 'coach'))}, indent=2) + '\n')
        if solver_lock:
            (out / 'solver_lock.json').write_text(json.dumps(solver_lock, indent=2) + '\n')
        with status_lock:
            state.update(primary_gate_passed=qualified, locked_executor=solver_lock['model'] if solver_lock else None)
        exit_code = 0 if qualified else 1
        if exit_code:
            with status_lock:
                state.update(stop_loss=True, no_automatic_rerun=True, error_type='CoachQualificationFailed', error_message='Rev7 coach mandatory qualification failed; historical300K retained; no Stage2/3')
    except BaseException as error:
        with status_lock:
            state.update(status='failed', error_type=type(error).__name__, error_message=str(error)[:220], stop_loss=True, no_automatic_rerun=True)
    finally:
        done.set()
        thread.join(timeout=20)
        if budget is not None:
            if 'original_rows' in locals():
                now = budget.db.execute('SELECT * FROM events ORDER BY rowid LIMIT 885').fetchall()
                assert now == original_rows, 'Historical event rows changed'
                (out / 'historical_ledger_rows_unchanged.json').write_text(json.dumps({'prior_rows': 885, 'prior_tokens': 1974025, 'historical_rows_sha256': original_rows_sha, 'historical_rows_unchanged': True}) + '\n')
            ledger_export = budget.export()
            (out / 'ledger_export.json').write_text(json.dumps(ledger_export, indent=2) + '\n')
            with status_lock:
                state.update(model_api_calls=len(ledger_export['events']), api_tokens=ledger_export['confirmed_tokens'], charged_tokens=ledger_export['confirmed_plus_retained_reservations'], unknown_requests=ledger_export['unknown_requests'], rev7_model_api_calls=len(ledger_export['events']) - state.get('historical_model_calls', 0), rev7_api_tokens=ledger_export['confirmed_tokens'] - state.get('historical_confirmed_tokens', 0))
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
