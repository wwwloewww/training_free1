"""Verify the single terminal job, reconcile every paid event and recheck sandbox cleanup."""
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import sys
import subprocess
import tarfile
from collections import Counter


if __package__:
    from .policy import PREFLIGHT
    from .preflight import telemetry as call_telemetry, fixture
    from .provider import temperature_constraint, input_ceiling
    from ..phase2b_rev8_relaunch import control
    from ..phase2b_rev8_resume.history_layered import full_read, members
    from ..phase2c_0.prefetch import direct_store
    from .history import RUN, PUBLIC, read, write
    from .control import audit_submission, PREFIX_RUN
    from .policy import AUTH, CLOSED, WAIVERS, STAGE, MODEL, TOTAL, NAME, V6_GATE
    from .rock_api import valid_lifetime
    from .probe_ledger import SETTINGS
    from .provider import request_bound, collect_sse, validate_native, validate_wire
    from .hardening_worker import GATE, SOURCE, TELEMETRY, gate_passed, metrics, valid_grader_log
else:
    from policy import PREFLIGHT
    from preflight import telemetry as call_telemetry, fixture
    from provider import temperature_constraint, input_ceiling
    from policy import AUTH, CLOSED, WAIVERS, STAGE, MODEL, TOTAL, NAME, V6_GATE
    from rock_api import valid_lifetime
    from probe_ledger import SETTINGS
    from provider import request_bound, collect_sse, validate_native, validate_wire
    from hardening_worker import GATE, SOURCE, TELEMETRY, gate_passed, metrics, valid_grader_log

REPORTS = (GATE, TELEMETRY, SOURCE)
EXPERIMENT = re.compile('phase2c-p3hv14-[0-9a-f]{32}')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def worker():
    platform = read(RUN/'platform-check.json')
    state = read(RUN/'latest-status.json')
    assert platform['status'] in control.TERMINAL and state['terminal']
    proof = {**state['artifact'], 'kind':NAME, 'layout':'output','key':PREFIX_RUN+'results.tar.gz'}
    _, raw = full_read(proof, True)
    assert members(raw,proof)==proof['members']
    write(RUN/'cli_verified_receipt.json',dict(**proof,full_cli_readback=True,all_member_sha256_verified=True))
    return raw


def rock_zero(created):
    assert all(EXPERIMENT.fullmatch(exp) for exp in created)
    if not created:
        return []
    key = subprocess.check_output(['/usr/bin/security','find-generic-password','-s','rock-my_project',
                                   '-a',os.environ['USER'],'-w'], text=True, timeout=20).strip()
    env = {**os.environ, 'NO_PROXY':'.alibaba-inc.com','no_proxy':'.alibaba-inc.com','ROCK_API_KEY':key}
    counts = []
    for experiment in created:
        result = subprocess.run(['rockcli','experiment',experiment,'sandboxes','--status','RUNNING,PENDING',
                                 '-o','json'], env=env, capture_output=True, timeout=60)
        assert result.returncode==0
        doc = json.loads(result.stdout)
        assert doc['namespace']=='my_project' and doc['experimentId']==experiment
        counts.append(doc['pagination']['total'])
    assert counts == [0] * len(created)
    return counts


def replay(rows, transitions):
    """Use SQLite trigger order so ties and clock corrections cannot mask overlap."""
    pending, seen = set(), []
    charged = peak = 0
    stopped = False
    lookup = {r['request_id']: r for r in rows}
    for rid, state in transitions:
        row = lookup[rid]
        if state == 'pending':
            assert not stopped and rid not in seen
            seen.append(rid)
            pending.add(rid)
            charged += row['reserved']
            peak = max(peak, len(pending))
            assert peak <= AUTH['api_concurrency_cap']
            if row.get('episode_id', '').startswith('a-'):
                assert len(pending) == 1
        else:
            assert rid in pending and state == row['state']
            pending.remove(rid)
            if state != 'unknown':
                charged += row['used'] - row['reserved']
            stopped |= state in ('unknown', 'bound_violation')
        assert charged >= 0 and (charged <= TOTAL or stopped and state != 'pending')
    assert not pending and seen == list(lookup)
    return peak, charged


def audit_wire(row, get, starts=None):
    rid = row['request_id']
    assert re.fullmatch('[0-9a-f]{32}', rid)
    assert (row['stage'], row['role'], row['model']) == (STAGE, 'executor', MODEL)
    assert row['simulation_only'] is False
    stem = 'provider-responses/' + rid
    event = json.loads(get(stem + '.json'))
    if starts is not None:
        start = event['start_monotonic']
        assert type(start) in (float, int) and math.isfinite(start)
        assert not starts or start - starts[-1] >= AUTH['min_request_interval']
        starts.append(start)
    assert event['id'] == rid and event['episode_id'] == row['episode_id']
    assert event['role'] == 'executor' and event['automatic_retries'] == row['sdk_retries'] == 0
    req = event['request']
    assert req['temperature'] == event['upstream_temperature'] == row['upstream_temperature']
    assert row['temperature_waiver_used'] == event['temperature_waiver_used'] == (req['temperature'] == 1)
    validate_native(dict(req, temperature=0), 16384 if req['max_tokens'] == 16384 and row['episode_id'] == 's-0' else 4096)
    validate_wire(req['messages'], req['tools'], req.get('tool_choice', 'auto'))
    assert digest(json.dumps(req, ensure_ascii=True, separators=(',', ':')).encode()) == row['wire_sha256']
    assert row['reserved'] == request_bound(req) >= AUTH['reservation_floor']
    if 'sse_sha256' in event:
        raw = get(stem + '.sse')
        assert digest(raw) == event['sse_sha256']
    if row['state'] == 'unknown':
        assert row['used'] is None and event['error_type'] == row['error_type']
        return
    assert row['state'] in ('settled', 'bound_violation')
    if event.get('outcome') == 'preflight_temp0_rejected_400':
        assert row['episode_id'] == 'a-check' and row['used'] == 0 and event['http_status'] == 400
        assert temperature_constraint(event['diagnostic']) and 'sse_sha256' not in event
        return False
    assert event['http_status'] == 200 and 'sse_sha256' in event
    response = event['response']
    parsed = collect_sse(io.BytesIO(raw))
    # First-byte timing is measured at transport time and cannot be replayed.
    latency = response['_transport']['first_chunk_ms']
    assert type(latency) is int and 0 <= latency <= 1000 * event['latency_seconds'] + 1
    parsed['_transport']['first_chunk_ms'] = latency
    assert parsed == response
    if response['model'] != MODEL:
        assert event.get('error_type') == 'PermissionError'
    usage = response['usage']
    assert row['usage'] == usage
    assert all(type(usage[k]) is int and usage[k] >= 0 for k in ('prompt_tokens', 'completion_tokens', 'total_tokens'))
    assert row['used'] == usage['total_tokens'] == usage['prompt_tokens'] + usage['completion_tokens']
    if row['state'] == 'settled':
        assert row['used'] <= row['reserved']
    else:
        assert row['used'] > row['reserved']
    return response['model'] != MODEL


def audit_ledger(db_bytes, evidence, get):
    # The worker closed/checkpointed SQLite. Open only an in-memory copy.
    db = sqlite3.connect(':memory:')
    try:
        assert db_bytes[:16]==b'SQLite format 3\x00'
        # sqlite3_deserialize cannot use a disk-backed WAL. Change only
        # the copy's two journal-format bytes after confirming a standalone DB.
        db.deserialize(db_bytes[:18]+b'\x01\x01'+db_bytes[20:])
        assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
        policy, stopped = db.execute('select policy,stopped from settings where id=1').fetchone()
        assert json.loads(policy) == SETTINGS
        assert bool(stopped)==evidence['stopped']
        rows = [dict(request_id=r[0],stage=r[1],role=r[2],model=r[3],reserved=r[4],used=r[5],
                     state=r[6],**json.loads(r[7])) for r in db.execute('select * from events order by rowid')]
        assert rows == evidence['events']
        transitions = db.execute('SELECT * FROM transitions ORDER BY rowid').fetchall()
    finally:
        db.close()
    starts = []
    mismatches = sum(bool(audit_wire(row, get, starts)) for row in rows)
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    peak, charged = replay(rows, transitions)
    states = Counter(r['state'] for r in rows)
    confirmed = sum(r['used'] or 0 for r in rows)
    assert len(rows) == len({r['request_id'] for r in rows})
    assert evidence['hard_limit'] == TOTAL and evidence['simulation_only'] is False
    assert confirmed == evidence['confirmed_tokens'] and charged == evidence['confirmed_plus_retained_reservations']
    assert states['unknown'] == evidence['unknown_requests']
    assert bool(states['bound_violation']) == evidence['stopped']
    usage = [r['usage'] for r in rows if r['state'] in ('settled', 'bound_violation') and r['used']]
    prompt = sum(u['prompt_tokens'] for u in usage)
    cache = [(u.get('prompt_tokens_details') or {}).get('cached_tokens', u.get('prompt_cache_hit_tokens'))
             for u in usage]
    cached = sum(cache) if usage and all(type(x) is int and 0 <= x <= u['prompt_tokens']
                                        for x, u in zip(cache, usage)) else None
    return dict(prompt_tokens=prompt, cached_tokens=cached,
                min_request_interval=AUTH['min_request_interval'], api_concurrency_cap=AUTH['api_concurrency_cap'],
                observed_min_interval=min(gaps, default=None), verified_intervals=len(gaps),
                cache_hit_rate=cached / prompt if cached is not None and prompt else None,
                calls=len(rows), confirmed_tokens=confirmed, retained_reservations=charged-confirmed,
                confirmed_plus_retained_reservations=charged, hard_limit=TOTAL,
                stopped=evidence['stopped'], unknown_requests=states['unknown'],
                bound_violations=states['bound_violation'], max_in_flight_reservations=peak,
                automatic_retries=0, sdk_retries=0, fallbacks=0, response_identity_mismatches=mismatches,
                provider_records_verified=len(rows), settled_sse_verified=sum(
                    r['state']=='settled' and r['used'] > 0 for r in rows),
                sqlite_integrity_checked=True, ledger_sha256=digest(db_bytes))


def verify_stages(preflight, swe, evidence, get, tokens):
    rows = evidence['events']
    a = [r for r in rows if r['episode_id'].startswith('a-')]
    assert a == rows[:len(a)] and len(a) == preflight['calls']
    assert preflight['tokens'] == sum(r['used'] or 0 for r in a)
    assert preflight['cap'] == AUTH['preflight_cap']
    assert preflight['api_concurrency_cap'] == AUTH['preflight_concurrency_cap'] == 1
    assert preflight['min_request_interval'] == AUTH['min_request_interval'] == 5.0
    raw = [json.loads(get('provider-responses/' + r['request_id'] + '.json')) for r in a]
    assert preflight['events'] == [call_telemetry(ev, r) for ev, r in zip(raw, a)]
    waived = bool(raw and raw[0].get('outcome') == 'preflight_temp0_rejected_400')
    assert preflight['temperature_waiver_used'] is waived
    assert preflight['upstream_temperature'] == swe['upstream_temperature'] == int(waived)
    assert all(r['upstream_temperature'] == int(waived and i > 0) for i, r in enumerate(rows))
    tokens.update(upstream_temperature=int(waived), temperature_waiver_used=waived,
                  rejected_400=int(waived), preflight_calls=len(a), preflight_tokens=preflight['tokens'])
    subtotal = 0
    for event, row in zip(raw, a):
        assert row['preflight_bound'] == input_ceiling(event['request']) + 4096 + 10
        assert subtotal + row['preflight_bound'] <= preflight['cap']
        subtotal += row['used'] or 0
    if preflight['status'] != 'passed':
        assert swe['status'] == 'not_started' and len(rows) == len(a)
        assert all(r['step'] == 'not_started' and not r['sessions'] for r in swe['source_cases'])
        return
    assert not preflight['unknown_requests'] and not preflight['bound_violations']
    assert preflight['tokens'] <= preflight['cap'] and len(preflight['dialogs']) == 2
    assert [r['episode_id'] for r in a] == ['a-check'] + ['a-waiver'] * waived + [
        'a-dialog-0', 'a-dialog-0', 'a-dialog-1', 'a-dialog-1']
    assert all(r['state'] == 'settled' and r['used'] <= r['preflight_bound'] for r in a)
    for ev in raw[int(waived):]:
        assert ev['response']['model'] == MODEL and ev['response']['choices'][0]['finish_reason'] in ('stop','tool_calls')
    for i, proof in enumerate(preflight['dialogs']):
        first, second = raw[1+int(waived)+2*i:3+int(waived)+2*i]
        msg = first['response']['choices'][0]['message']
        follow = second['request']['messages']
        assert msg['reasoning_content'] and msg['reasoning_content'] == follow[-2]['reasoning_content']
        bash, = msg['tool_calls']
        submit, = second['response']['choices'][0]['message']['tool_calls']
        command, data = fixture(i)
        assert bash['function']['name'] == 'bash' and json.loads(bash['function']['arguments']) == {'command':command}
        assert follow[-1]['tool_call_id'] == bash['id'] and proof['file_sha256'] == digest(data)
        assert submit['function']['name'] == 'submit' and json.loads(submit['function']['arguments']) == {}


def reconcile(gate_row, swe, evidence, get, cases=None):
    rows = swe['source_cases']
    events = [e for e in evidence['events'] if e['episode_id'].startswith('s-')]
    assert gate_row['model_calls'] == gate_row['tokens'] == 0
    assert swe['calls'] == len(events) and swe['tokens'] == swe['confirmed_tokens'] == sum(e['used'] or 0 for e in events)
    assert swe['model'] == MODEL and swe['backend'] == 'rock_sandbox'
    assert gate_passed(gate_row)
    supplement = swe.get('supplemental_only', False)
    assert [row['index'] for row in rows] == ([2, 0] if supplement else [0, 1, 2])
    if supplement:
        assert swe['official_denominator'] is None and not any(e['episode_id'] != 's-0' for e in evidence['events'])
        if events:
            assert rows[0]['scored'] and rows[0]['cleanup'] == 'verified'
        if rows[0]['scored']:
            assert rows[0]['patch_sha256'] == AUTH['replay_sha256']['patch_sha256']
            assert rows[0]['origin'] == 'v13_regrade_only' and not rows[0]['calls']
    assert swe['status'] in ('completed', 'incomplete', 'not_started')
    if swe['status'] == 'completed':
        assert all(r['scored'] for r in rows) and not evidence['unknown_requests'] and not swe['broker_failures']
    for row in rows:
        assert row['broker_failures'] == [f for f in swe['broker_failures'] if f['episode_id'] == f"s-{row['index']}"]
    assert sum(row['calls'] for row in rows) == len(events)
    for row in rows:
        i = row['index']
        own = [e for e in events if e['episode_id'] == f's-{i}']
        assert row['calls'] == len(own)
        assert row['tokens'] == row['confirmed_tokens'] == sum(e['used'] or 0 for e in own)
        if row['scored']:
            assert 'grader_log_sha256' in row and (own or (supplement and i == 2)) and type(row['passed']) is bool
        if 'grader_log_sha256' in row:
            log = get(f's-{i}/grader-{i}.private.log')
            assert digest(log) == row['grader_log_sha256']
            if row['scored']:
                from verse.runtime import swe_judge as judge
                record = json.loads(get(f's-{i}/private-records/{cases[i]}.json'))
                instance = judge._as_instance(record)
                if supplement:
                    receipt = get(f's-{i}/grader-{i}.receipt.json')
                    assert digest(receipt) == row['checkpoint_sha256']
                    if row.get('oss_checkpoint_sha256'):
                        payload = receipt + b'\n' + log
                        remote, data = full_read(dict(key=PREFIX_RUN + f'grader-{i}.private.json', bytes=len(payload),
                                                      sha256=row['oss_checkpoint_sha256']), True)
                        assert data == payload and remote == digest(payload)
                        row['oss_checkpoint_cli_verified'] = True
                    else:
                        assert swe['status'] != 'completed'
                    proof = json.loads(receipt)
                    assert proof['log_sha256'] == digest(log) and proof['passed'] is row['passed']
                    assert proof['index'] == i and proof['patch_sha256'] == row['patch_sha256']
                    assert proof['base_commit'] == instance['base_commit']
                    script = judge._build_eval_script(instance, instance['FAIL_TO_PASS'] + instance['PASS_TO_PASS'])
                    assert proof['script_sha256'] == digest(script.encode())
                    if i == 0:
                        actor = json.loads(get('s-0/actors/0001-executor/output/actor_result.json'))
                        assert digest(actor['patch'].encode()) == proof['patch_sha256']
                    else:
                        assert digest(get(f's-2/private-records/{cases[i]}.json')) == AUTH['replay_sha256']['record']
                    streams = proof['streams']
                    split = streams['stdout_bytes']
                    assert log[split:split+1] == b'\n' and digest(log[:split]) == streams['stdout_sha256']
                    assert digest(log[split+1:]) == streams['stderr_sha256']
                    assert len(log[split+1:]) == streams['stderr_bytes']
                assert instance and valid_grader_log(judge, instance, log.decode())
                assert bool(judge._resolved_from_log(instance, log.decode())) == row['passed']
                row['pytest_counts'] = judge._summary_counts(judge._between_sentinels(log.decode()))
                assert row['pytest_counts'] and all(type(n) is int and n >= 0 for n in row['pytest_counts'].values())
            row['grader_log_sha256_verified'] = True
    for k, v in metrics(rows).items():
        assert swe[k] == v


def roster(swe, tokens, success):
    admitted = (success and swe['status'] == 'completed' and swe['pass_at_1'] is not None
                and not tokens['stopped'] and not tokens['unknown_requests'] and not swe.get('budget_stopped')
                and not tokens['response_identity_mismatches'])
    return dict(cell_3a_imo=WAIVERS['cell_3a_imo'], cell_3b_coach=WAIVERS['cell_3b_coach'],
                coach_backup=WAIVERS['coach_backup'], prior_human_review=WAIVERS['baseline'],
                prior_cell_3a_swe=dict(model='MiniMax-M2.5', conclusion='not_admitted'),
                cell_3a_swe=dict(model=MODEL, measured_status=swe['status'], pass_at_1=swe['pass_at_1'],
                                 conclusion='eligible_for_review' if admitted else 'not_admitted'),
                authorizations=CLOSED)


def setup_failure(archive, state, platform, summary, raw):
    """Account for a terminal worker that never reached the credential exchange."""
    from .deliver import public_value
    from .policy import sealed_gate
    from .control import BUNDLE
    assert platform == 'FAILED' and summary['status'] == 'failed' and summary['exit_code'] == 1
    assert summary['step'] == 'setup_rootless' and summary['error_type'] == 'CalledProcessError'
    assert summary['model_key_read'] is False and summary['model_api_calls'] == summary['api_tokens'] == 0
    assert all(state[k] == v for k,v in summary.items())
    assert not any((RUN / name).exists() for name in ('handoff.intent', 'credential_handoff.json'))
    assert not any(name.startswith('output/s-') for name in archive.getnames())
    assert set(archive.getnames()) == {'output/' + n for n in (
        'failure.private.log', 'reviewed-source-manifest.json', 'rootless_setup_evidence.json',
        'setup.private.log', 'setup_progress.json', 'worker_summary.json', 'EPHEMERAL_OMISSIONS.json',
        'ARCHIVE_SHA256.json')}
    setup = json.load(archive.extractfile('output/rootless_setup_evidence.json'))
    assert setup['passed'] is False and setup['model_api_calls'] == 0
    failed = setup['records'][-1]
    assert failed['exit_code'] != 0
    stderr = failed['stderr_tail']
    conf = BUNDLE / 'containers-stage1a.conf'
    assert conf.stat().st_mode & 0o777 == 0o644
    receipt = BUNDLE / 'prior' / GATE
    gate_row = sealed_gate(receipt)
    assert gate_passed(gate_row)
    rows = [dict(index=i, scored=False, normally_completed=None, passed=None, step='not_started',
                 calls=0, tokens=0, elapsed_seconds=None, sessions=[], pytest_counts=None,
                 grader_log_sha256=None) for i in range(3)]
    swe = dict(model=MODEL, backend='rock_sandbox', status='not_started', official_denominator=3,
               calls=0, confirmed_tokens=0, tokens=0, source_cases=rows, wall_seconds=None, **metrics(rows))
    tokens = dict(calls=0, confirmed_tokens=0, confirmed_plus_retained_reservations=0,
                  retained_reservations=0, hard_limit=TOTAL, prompt_tokens=0, cached_tokens=0,
                  cache_hit_rate=None, unknown_requests=0, bound_violations=0, sdk_retries=0,
                  automatic_retries=0, fallbacks=0, stopped=False, ledger_created=False,
                  settled_sse_verified=0, max_in_flight_reservations=0, provider_records_verified=0)
    decision = roster(swe, tokens, False)
    decision['rock'] = dict(gate_source='sealed_v6', gate_sha256=V6_GATE, gate='passed',
                            disk='20g', rock_capacity=6, conclusion='passed')
    final = dict(task_id=read(RUN/'task.json')['task_id'], nebula_status=platform, terminal=True,
                 active_nebula_jobs=0, worker_exit=1, failed_step='setup_rootless', engine_namespace_stopped=True,
                 verified_worker_sha256=digest(raw), project='my_project', rock_experiments=0,
                 active_counts=[], remaining_rock_instances=0, remaining_encrypted_objects=0,
                 both_received=False, authorizations=CLOSED)
    failure = dict(worker_entry=True, setup_command=failed['label'], setup_exit=failed['exit_code'],
                   error=summary['error_type'], submitted_config_mode='0644',
                   config_sha256=digest(conf.read_bytes()), stderr_sha256=digest(stderr.encode()),
                   worker_seconds=round(summary['finished_unix'] - summary['started_unix'], 3),
                   step2_attempts=0, credential_handoffs=0, rock_attempts=0, model_calls=0, tokens=0)
    reports = {SOURCE:swe, TELEMETRY:dict(attempts=[], total_attempts=0), 'token_summary.json':tokens,
               'cross_family_final_roster.json':decision, 'final_process_shutdown.json':final,
               PREFLIGHT:dict(status='not_started', calls=0, tokens=0, dialogs=[], upstream_temperature=None,
                              temperature_waiver_used=False, failure='setup_rootless'),
               'setup_failure.json':failure}
    public_value(reports)
    (PUBLIC/GATE).write_bytes(receipt.read_bytes())
    for name, data in reports.items():
        write(PUBLIC/name, data)
    print('Verified worker setup failure before credential exchange. No Step 2 observations.')


def main():
    from .deliver import public_value
    plan=read(RUN/'plan.json')
    audit_submission()
    platform,state=control.poll(RUN,plan,show=False)
    assert platform in control.TERMINAL and state and state['terminal']
    print(platform,state['status'],state.get('error_type'),flush=True)
    store=direct_store()
    assert all(not store.object_exists(key) for key in plan['envelope_keys'].values())
    raw=worker()
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        names=set(t.getnames())
        def get(name):
            return t.extractfile('output/'+name).read()
        def item(name):
            return json.loads(get(name))
        assert get('reviewed-source-manifest.json')==(RUN/'bundle/source-manifest.json').read_bytes()
        summary=item('worker_summary.json')
        print('worker',summary['exit_code'],summary.get('step'),summary.get('model_api_calls'),flush=True)
        assert summary.get('engine_namespace_stopped')
        if summary.get('step') == 'setup_rootless' and summary.get('exit_code') == 1:
            return setup_failure(t, state, platform, summary, raw)
        assert not any(name.startswith('output/' + AUTH['ledger'] + '-') for name in names)
        setup = item('rootless_setup_evidence.json')
        assert setup['passed'] and setup['engine_config_mode'] == '0644'
        assert setup['engine_user']['rootless_security_flag'] is True
        for label in ('engine_config_readable', 'nonroot_engine_info'):
            check, = [r for r in setup['records'] if r['label'] == label]
            assert check['exit_code'] == 0
        evidence = item('ledger_export.private.json')
        tokens = audit_ledger(get(AUTH['ledger']), evidence, get)
        assert item('token_summary.json') == {**{k: v for k, v in evidence.items() if k != 'events'},
                                              'calls': tokens['calls']}
        assert summary['model_api_calls']==tokens['calls'] and summary['api_tokens']==tokens['confirmed_tokens']
        assert summary['bailian_credential_received'] and summary['rock_credential_received']
        gate_row, telemetry, swe = [item(name) for name in REPORTS]
        preflight = item(PREFLIGHT)
        assert swe['supplemental_only'] and digest(get(PREFLIGHT)) == AUTH['replay_sha256']['preflight']
        assert 'output/s-1' not in names and not any(n.startswith(('output/s-1/', 'output/s-2/actors/')) for n in names)
        assert tokens['confirmed_plus_retained_reservations'] + 362137 <= 3000000
        for e in evidence['events']:
            request = item('provider-responses/' + e['request_id'] + '.json')['request']
            assert e['episode_id'] == 's-0' and request['max_tokens'] == 16384 and request['temperature'] == 0
        tokens.update(preflight_calls=0, preflight_tokens=0, sealed_preflight='v13',
                      upstream_temperature=0, temperature_waiver_used=False, rejected_400=0,
                      cumulative_confirmed_tokens=362137+tokens['confirmed_tokens'])
        if preflight['status'] != 'passed':
            assert telemetry['total_attempts'] == 0 and not telemetry['attempts'] and summary['exit_code'] != 0
        sys.path.insert(0, str(RUN / 'bundle/patched'))
        try:
            reconcile(gate_row, swe, evidence, get, read(RUN / 'bundle/private-offline.json')['swe_cases'])
        finally:
            sys.path.pop(0)
        sandbox = item('sandbox.private.json')
        shutdown = item('sandbox_shutdown.json')
        experiments = sandbox['all_experiments']
        assert len(experiments) == len(set(experiments)) == shutdown['experiments'] == telemetry['total_attempts']
        assert set(sandbox['created']) <= set(sandbox['observations']) <= set(experiments)
        assert all(r['reclaimed_verified_zero'] is True for r in telemetry['attempts']
                   if r['outcome'] in ('pending_timeout', 'terminal', 'transient')) or summary['exit_code'] == 1
        assert digest(get(GATE)) == V6_GATE and gate_passed(gate_row)
        attempts = telemetry['attempts']
        expected = {('grader', 2), ('solver', 0), ('grader', 0)}
        assert all((a['stage'], a['slot']) in expected for a in attempts)
        running = [a for a in attempts if a['outcome'] == 'running']
        for row in swe['source_cases']:
            for session in row['sessions']:
                a, = [item for item in running if item['slot'] == row['index'] and item['stage'] == session['stage']]
                assert session['head_verified'] and session['isolation_verified'] and session['disk'] == '20g'
                assert session['scrub_git'] is (a['stage'] == 'solver')
                assert digest(sandbox['created'][a['experiment']].encode()) == session['sid_sha256']
            if row['scored']:
                assert [s['stage'] for s in row['sessions']] == (['grader'] if row['index'] == 2 else ['solver', 'grader'])
        if swe['status'] == 'completed':
            assert len(running) == 3 and {(a['stage'], a['slot']) for a in running} == expected
        for a in running:
            assert a['disk_observed'] == '20g' and valid_lifetime(a['auto_clear_seconds'])
        assert all(1 <= a['attempt'] <= AUTH['rock_max_start_attempts'] for a in attempts)
        for a in attempts:
            observation = sandbox['observations'].get(a['experiment'], {})
            assert a['auto_clear_seconds'] == observation.get('auto_clear_seconds')
            assert a['disk_observed'] == observation.get('disk_observed')
            assert a['lifetime_repolls'] == observation.get('lifetime_repolls', 0)
            if a['submitted_monotonic'] is not None:
                assert a['disk_requested'] == observation['disk_requested'] == '20g'
        times = sorted(a['submitted_monotonic'] for a in attempts if a['submitted_monotonic'] is not None)
        assert all(b-a >= AUTH['min_start_interval'] for a, b in zip(times, times[1:]))
        assert len(set(sandbox['created'].values())) == len(sandbox['created'])
        for a in attempts:
            if a['attempt'] > 1:
                prior, = [p for p in attempts if (p['stage'], p['slot'], p['attempt']) ==
                          (a['stage'], a['slot'], a['attempt'] - 1)]
                assert prior['reclaimed_verified_zero'] and prior['backoff_seconds'] == 10 * prior['attempt']
                assert prior['outcome'] in ('pending_timeout', 'terminal', 'transient')
        assert sorted(r['experiment'] for r in telemetry['attempts']) == sorted(experiments)
        assert shutdown['active_counts'] == [0] * len(experiments) and shutdown['remaining_active_instances'] == 0
        counts = rock_zero(experiments)
        if swe['status'] == 'completed':
            assert tokens['bound_violations'] == tokens['unknown_requests'] == 0
            assert tokens['settled_sse_verified'] + tokens['rejected_400'] == tokens['calls']
        success = platform == 'SUCCESS' and summary['exit_code'] == 0 and gate_passed(gate_row)
        reports = {GATE: gate_row, TELEMETRY: telemetry, SOURCE: swe, PREFLIGHT:preflight, 'token_summary.json': tokens,
                   'cross_family_final_roster.json': roster(swe, tokens, success)}
        reports['cross_family_final_roster.json']['rock'] = dict(
            gate_source='sealed_v6', gate_sha256=V6_GATE, rock_capacity=AUTH['rock_gate_capacity'], disk=AUTH['rock_spec']['disk'], gate=gate_row['status'],
            conclusion='passed' if gate_passed(gate_row) else 'not_admitted')
    reports['final_process_shutdown.json'] = dict(task_id=read(RUN/'task.json')['task_id'],
          nebula_status=platform, terminal=True, active_nebula_jobs=0, worker_exit=summary['exit_code'], engine_namespace_stopped=True,
          verified_worker_sha256=digest(raw), project='my_project', rock_experiments=len(counts),
          active_counts=counts, remaining_rock_instances=sum(counts), remaining_encrypted_objects=0,
          engine_config_mode=setup['engine_config_mode'], engine_config_readable=True,
          both_received=True, authorizations=CLOSED)
    for report in reports.values():
        public_value(report)
    for name, report in reports.items():
        if name == GATE:
            (PUBLIC / name).write_bytes((RUN / 'bundle/prior' / GATE).read_bytes())
        else:
            write(PUBLIC / name, report)
    print('Reconciled', tokens['calls'], tokens['confirmed_tokens'], len(counts))


if __name__ == '__main__':
    main()
