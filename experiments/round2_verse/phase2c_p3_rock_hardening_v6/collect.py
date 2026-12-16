"""Verify the single terminal job, reconcile every paid event and recheck sandbox cleanup."""
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import subprocess
import tarfile
from collections import Counter


if __package__:
    from ..phase2b_rev8_relaunch import control
    from ..phase2b_rev8_resume.history_layered import full_read, members
    from ..phase2c_0.prefetch import direct_store
    from .history import RUN, PUBLIC, read, write
    from .control import gate, PREFIX_RUN
    from .policy import AUTH, CLOSED, WAIVERS, STAGE, MODEL, TOTAL, NAME
    from .rock_api import valid_lifetime
    from .probe_ledger import SETTINGS
    from .provider import request_bound, collect_sse, validate_native
    from .hardening_worker import GATE, SOURCE, TELEMETRY, gate_passed, metrics, valid_grader_log
else:
    from policy import AUTH, CLOSED, WAIVERS, STAGE, MODEL, TOTAL, NAME
    from rock_api import valid_lifetime
    from probe_ledger import SETTINGS
    from provider import request_bound, collect_sse, validate_native
    from hardening_worker import GATE, SOURCE, TELEMETRY, gate_passed, metrics, valid_grader_log

REPORTS = (GATE, TELEMETRY, SOURCE)
EXPERIMENT = re.compile('phase2c-p3hv6-[0-9a-f]{32}')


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
        else:
            assert rid in pending and state == row['state']
            pending.remove(rid)
            if state != 'unknown':
                charged += row['used'] - row['reserved']
            stopped |= state in ('unknown', 'bound_violation')
        assert charged >= 0 and (charged <= TOTAL or stopped and state != 'pending')
    assert not pending and seen == list(lookup)
    return peak, charged


def audit_wire(row, get):
    rid = row['request_id']
    assert re.fullmatch('[0-9a-f]{32}', rid)
    assert (row['stage'], row['role'], row['model']) == (STAGE, 'executor', MODEL)
    assert row['simulation_only'] is False
    stem = 'provider-responses/' + rid
    event = json.loads(get(stem + '.json'))
    assert event['id'] == rid and event['episode_id'] == row['episode_id']
    assert event['role'] == 'executor' and event['automatic_retries'] == row['sdk_retries'] == 0
    req = event['request']
    validate_native(req)
    assert digest(json.dumps(req, ensure_ascii=True, separators=(',', ':')).encode()) == row['wire_sha256']
    assert row['reserved'] == request_bound(req) >= AUTH['reservation_floor']
    if 'sse_sha256' in event:
        raw = get(stem + '.sse')
        assert digest(raw) == event['sse_sha256']
    if row['state'] == 'unknown':
        assert row['used'] is None and event['error_type'] == row['error_type']
        return
    assert row['state'] in ('settled', 'bound_violation')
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
    assert (row['used'] > row['reserved']) == (row['state'] == 'bound_violation')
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
    mismatches = sum(bool(audit_wire(row, get)) for row in rows)
    peak, charged = replay(rows, transitions)
    states = Counter(r['state'] for r in rows)
    confirmed = sum(r['used'] or 0 for r in rows)
    assert len(rows) == len({r['request_id'] for r in rows})
    assert evidence['hard_limit'] == TOTAL and evidence['simulation_only'] is False
    assert confirmed == evidence['confirmed_tokens'] and charged == evidence['confirmed_plus_retained_reservations']
    assert states['unknown'] == evidence['unknown_requests']
    assert bool(states['bound_violation']) == evidence['stopped']
    usage = [r['usage'] for r in rows if r['state'] in ('settled', 'bound_violation')]
    prompt = sum(u['prompt_tokens'] for u in usage)
    cache = [(u.get('prompt_tokens_details') or {}).get('cached_tokens', u.get('prompt_cache_hit_tokens'))
             for u in usage]
    cached = sum(cache) if usage and all(type(x) is int and 0 <= x <= u['prompt_tokens']
                                        for x, u in zip(cache, usage)) else None
    return dict(prompt_tokens=prompt, cached_tokens=cached,
                cache_hit_rate=cached / prompt if cached is not None and prompt else None,
                calls=len(rows), confirmed_tokens=confirmed, retained_reservations=charged-confirmed,
                confirmed_plus_retained_reservations=charged, hard_limit=TOTAL,
                stopped=evidence['stopped'], unknown_requests=states['unknown'],
                bound_violations=states['bound_violation'], max_in_flight_reservations=peak,
                automatic_retries=0, sdk_retries=0, fallbacks=0, response_identity_mismatches=mismatches,
                provider_records_verified=len(rows), settled_sse_verified=states['settled'],
                sqlite_integrity_checked=True, ledger_sha256=digest(db_bytes))


def reconcile(gate_row, swe, evidence, get, cases=None):
    rows = swe['source_cases']
    events = evidence['events']
    assert gate_row['model_calls'] == gate_row['tokens'] == 0
    assert swe['calls'] == len(events) and swe['tokens'] == swe['confirmed_tokens'] == evidence['confirmed_tokens']
    assert swe['model'] == MODEL and swe['backend'] == 'rock_sandbox'
    if not gate_passed(gate_row):
        assert gate_row['status'] == 'failed'
        assert swe['status'] == 'not_run_gate12_failed' and not rows and not events
    else:
        slots = [s for w in gate_row['waves'] for s in w['slots']]
        assert sorted(s['slot'] for s in slots) == list(range(12))
        assert all(s['live'] and s['isolated'] and s['log_sha256_verified']
                   and s['preflight']['status'] == 'passed' for s in slots)
        assert [row['index'] for row in rows] == [0, 1, 2]
        assert swe['status'] in ('completed', 'incomplete')
        if swe['status'] == 'completed':
            assert all(r['scored'] for r in rows) and not evidence['unknown_requests']
    assert sum(row['calls'] for row in rows) == len(events)
    for row in rows:
        i = row['index']
        own = [e for e in events if e['episode_id'] == f's-{i}']
        assert row['calls'] == len(own)
        assert row['tokens'] == row['confirmed_tokens'] == sum(e['used'] or 0 for e in own)
        if row['scored']:
            assert 'grader_log_sha256' in row and own and type(row['passed']) is bool
        if 'grader_log_sha256' in row:
            log = get(f's-{i}/grader-{i}.private.log')
            assert digest(log) == row['grader_log_sha256']
            if row['scored']:
                from verse.runtime import swe_judge as judge
                record = json.loads(get(f's-{i}/private-records/{cases[i]}.json'))
                instance = judge._as_instance(record)
                assert instance and valid_grader_log(judge, instance, log.decode())
                assert bool(judge._resolved_from_log(instance, log.decode())) == row['passed']
            row['grader_log_sha256_verified'] = True
    for k, v in metrics(rows).items():
        assert swe[k] == v


def roster(swe, tokens, success):
    admitted = (success and swe['status'] == 'completed' and swe['pass_at_1'] is not None
                and not tokens['stopped'] and not tokens['unknown_requests'] and not swe.get('budget_stopped')
                and not tokens['response_identity_mismatches'])
    return dict(cell_3a_imo=WAIVERS['cell_3a_imo'], cell_3b_coach=WAIVERS['cell_3b_coach'],
                coach_backup=WAIVERS['coach_backup'], prior_human_review=WAIVERS['baseline'],
                cell_3a_swe=dict(model=MODEL, measured_status=swe['status'], pass_at_1=swe['pass_at_1'],
                                 conclusion='eligible_for_review' if admitted else 'not_admitted'),
                authorizations=CLOSED)


def main():
    from .deliver import public_value
    plan=read(RUN/'plan.json')
    gate(RUN,plan)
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
        assert not any(name.startswith('output/' + AUTH['ledger'] + '-') for name in names)
        evidence = item('ledger_export.private.json')
        tokens = audit_ledger(get(AUTH['ledger']), evidence, get)
        assert item('token_summary.json') == {**{k: v for k, v in evidence.items() if k != 'events'},
                                              'calls': tokens['calls']}
        assert summary['model_api_calls']==tokens['calls'] and summary['api_tokens']==tokens['confirmed_tokens']
        assert summary['bailian_credential_received'] and summary['rock_credential_received']
        gate_row, telemetry, swe = [item(name) for name in REPORTS]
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
        if gate_passed(gate_row):
            assert 12 <= gate_row['experiments'] <= 36 and len(experiments) >= gate_row['experiments']
            if swe['status'] == 'completed':
                assert sum(a['outcome'] == 'running' for a in telemetry['attempts']) == 18
        else:
            assert gate_row['experiments'] == len(experiments) and summary['exit_code'] == 1
        attempts = telemetry['attempts']
        waves = gate_row['waves']
        assert 1 <= len(waves) <= AUTH['rock_waves'] == 2
        assert gate_row['rock_capacity'] == 6
        for i, wave in enumerate(waves):
            assert wave['wave'] == i
            assert [p['slot'] for p in wave['slots']] == list(range(i * 6, i * 6 + 6))
            assert all({'step', 'error_type', 'auto_clear_seconds', 'final_auto_clear_seconds'} <= p.keys() for p in wave['slots'])
            if i:
                assert waves[i-1]['status'] == 'passed' and waves[i-1]['remaining_active_instances'] == 0
            assert wave['experiments'] == sum(a.get('wave', 2) <= i for a in attempts)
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
        for wave in waves:
            if wave['status'] == 'passed':
                for proof in wave['slots']:
                    slot = [a for a in attempts if a['stage'] == 'gate' and a['slot'] == proof['slot']]
                    assert slot and all(a['wave'] == wave['wave'] for a in slot)
                    assert slot[-1]['outcome'] == 'running' and slot[-1]['disk_observed'] == '20g'
                    assert valid_lifetime(slot[-1]['auto_clear_seconds'])
                    assert valid_lifetime(proof['auto_clear_seconds'])
                    assert valid_lifetime(proof['final_auto_clear_seconds'])
                    assert digest(sandbox['created'][slot[-1]['experiment']].encode()) == proof['sid_sha256']
        for a in attempts:
            if a['attempt'] > 1:
                prior, = [p for p in attempts if (p['stage'], p['slot'], p['attempt']) ==
                          (a['stage'], a['slot'], a['attempt'] - 1)]
                assert prior['reclaimed_verified_zero'] and prior['backoff_seconds'] == 10 * prior['attempt']
                assert prior['outcome'] in ('pending_timeout', 'terminal', 'transient')
        assert sorted(r['experiment'] for r in telemetry['attempts']) == sorted(experiments)
        assert shutdown['active_counts'] == [0] * len(experiments) and shutdown['remaining_active_instances'] == 0
        counts = rock_zero(experiments)
        success = platform == 'SUCCESS' and summary['exit_code'] == 0 and gate_passed(gate_row)
        reports = {GATE: gate_row, TELEMETRY: telemetry, SOURCE: swe, 'token_summary.json': tokens,
                   'cross_family_final_roster.json': roster(swe, tokens, success)}
        reports['cross_family_final_roster.json']['rock'] = dict(
            rock_capacity=AUTH['rock_gate_capacity'], disk=AUTH['rock_spec']['disk'], gate=gate_row['status'],
            conclusion='passed' if gate_passed(gate_row) else 'not_admitted')
    reports['final_process_shutdown.json'] = dict(task_id=read(RUN/'task.json')['task_id'],
          nebula_status=platform, terminal=True, active_nebula_jobs=0, worker_exit=summary['exit_code'], engine_namespace_stopped=True,
          verified_worker_sha256=digest(raw), project='my_project', rock_experiments=len(counts),
          active_counts=counts, remaining_rock_instances=sum(counts), remaining_encrypted_objects=0,
          both_received=True, authorizations=CLOSED)
    for report in reports.values():
        public_value(report)
    for name, report in reports.items():
        write(PUBLIC / name, report)
    print('Reconciled', tokens['calls'], tokens['confirmed_tokens'], len(counts))


if __name__ == '__main__':
    main()
