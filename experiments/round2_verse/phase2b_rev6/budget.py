"""One durable, transactional budget across stages, roles, models and probes.

    Every request reserves before transport. Concurrent substage and global
    limits are checked in the same SQLite transaction. Unknown requests keep
    their entire reservation; no API or restart can release/reset it.
"""
from __future__ import annotations
import json
import sqlite3
import threading
import time
import uuid
import hashlib
from .gate_policy import SUBCAPS
from .model_policy import is_executor_id


class BudgetStop(RuntimeError):
    pass


class OptionalModelStop(BudgetStop):
    """A model-local fuse; it never stops either primary model."""
    pass


def migrate_rev4_copy(path, authorization):
    """One authorized migration of a checksum-verified NEW copy, never the old DB."""
    from pathlib import Path
    path=Path(path)
    if 'phase2b_rev6' not in str(path) and not str(path).startswith('/output/'):
        raise PermissionError('Migration must target the new Rev5 worker copy')
    if authorization != '1e3a4c72ae1777cc173b2d62d4a3221a9aecff991fdb2589a3632e0e9bffbac8':
        raise PermissionError('Explicit Rev5 authorization required')
    db=sqlite3.connect(str(path),isolation_level=None)
    try:
        db.execute('BEGIN IMMEDIATE')
        prior={'limit':20000000,'subcaps':{'2B-0':0,'2B-1':2500000,'2B-2':5500000,'2B-3':12000000},'simulation_only':False}
        stored,stopped=db.execute('SELECT policy,stopped FROM settings WHERE id=1').fetchone()
        if json.loads(stored)!=prior or stopped: raise PermissionError('Unexpected historical policy')
        rows=db.execute('SELECT * FROM events ORDER BY rowid').fetchall()
        if len(rows)!=284 or sum(r[5] for r in rows)!=671727 or any(r[6]!='settled' for r in rows): raise PermissionError('Historical ledger must match 284/671727, all settled')
        digest=hashlib.sha256(json.dumps(rows,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()
        policy={'limit':20000000,'subcaps':dict(SUBCAPS),'simulation_only':False,'optional_model_cap':600000}
        db.execute('UPDATE settings SET policy=? WHERE id=1',(json.dumps(policy,sort_keys=True),))
        assert db.execute('SELECT * FROM events ORDER BY rowid').fetchall()==rows
        db.execute('COMMIT')
        return {'historical_event_rows_sha256':digest,'prior_calls':284,'prior_confirmed_tokens':671727,'historical_rows_byte_values_unchanged':True,'budget_reset':False,'authorization_sha256':authorization,'policy_before':prior,'policy_after':policy}
    finally:
        if db.in_transaction:db.execute('ROLLBACK')
        db.close()


class Phase2BBudget:
    def __init__(self, path, *, simulation_only=False, fixture_limit=None):
        if type(simulation_only) is not bool or fixture_limit is not None and (not simulation_only or type(fixture_limit) is not int or fixture_limit < 1):
            raise ValueError('Custom limits require a synthetic-only ledger')
        self.simulation_only = simulation_only
        self.limit = fixture_limit if fixture_limit is not None else 20000000
        self.subcaps = {'2B-0': self.limit} if fixture_limit is not None else dict(SUBCAPS)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(path), timeout=30, isolation_level=None, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), policy TEXT NOT NULL, stopped INTEGER NOT NULL DEFAULT 0)')
        self.db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, stage TEXT NOT NULL, role TEXT NOT NULL, model TEXT NOT NULL, bound INTEGER NOT NULL, used INTEGER, state TEXT NOT NULL, metadata TEXT NOT NULL)')
        policy_data={'limit': self.limit, 'subcaps': self.subcaps, 'simulation_only': simulation_only}
        if not simulation_only:policy_data['optional_model_cap']=600000
        policy = json.dumps(policy_data, sort_keys=True)
        self.db.execute('INSERT OR IGNORE INTO settings(id,policy) VALUES (1,?)', (policy,))
        if self.db.execute('SELECT policy FROM settings WHERE id=1').fetchone()[0] != policy:
            raise BudgetStop('Persisted budget cannot be changed or reclassified')

    def reserve(self, stage, role, model, upper_bound, metadata):
        if stage not in self.subcaps or role not in ('executor', 'optimizer', 'outer_meta', 'provider_probe') or not isinstance(model, str) or not model or type(upper_bound) is not int or upper_bound <= 0:
            raise ValueError('A bound stage, role, model and conservative positive upper bound are required')
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                if self.db.execute('SELECT stopped FROM settings WHERE id=1').fetchone()[0]:
                    raise BudgetStop('Run is durably stopped')
                if self.db.execute('SELECT 1 FROM events WHERE model=? AND state="unknown" LIMIT 1', (model,)).fetchone():
                    raise BudgetStop('Model has an unknown request; reservation retained')
                expression = 'COALESCE(SUM(CASE WHEN state="settled" THEN used ELSE bound END),0)'
                total = self.db.execute('SELECT ' + expression + ' FROM events').fetchone()[0]
                subtotal = self.db.execute('SELECT ' + expression + ' FROM events WHERE stage=?', (stage,)).fetchone()[0]
                if not self.simulation_only and stage=='2B-1' and model not in ('qwen4-max','qwen3.6-plus-2026-04-02') and not is_executor_id(model):
                    model_total=self.db.execute('SELECT '+expression+' FROM events WHERE stage=? AND model=?',(stage,model)).fetchone()[0]
                    if model_total+upper_bound>600000:raise OptionalModelStop('Optional model 600K fuse; only this model quarantined')
                if total + upper_bound > self.limit or subtotal + upper_bound > self.subcaps[stage]:
                    raise BudgetStop('Global or substage hard fuse; provider must not run')
                rid = uuid.uuid4().hex
                record = {**metadata, 'simulation_only': self.simulation_only, 'reserved_unix': time.time()}
                self.db.execute('INSERT INTO events VALUES (?,?,?,?,?,NULL,"pending",?)', (rid, stage, role, model, upper_bound, json.dumps(record)))
                self.db.execute('COMMIT')
                return rid
            except BaseException:
                self.db.execute('ROLLBACK')
                raise

    def settle(self, rid, usage):
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                row = self.db.execute('SELECT bound,state,metadata FROM events WHERE id=?', (rid,)).fetchone()
                if row is None or row[1] != 'pending':
                    raise BudgetStop('Missing or already-final request identity')
                values = [usage.get(key) for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')]
                if any(type(x) is not int or x < 0 for x in values) or values[2] != values[0] + values[1]:
                    raise BudgetStop('Invalid measured usage; reservation retained')
                record = json.loads(row[2]);record.update(usage=usage, settled_unix=time.time())
                if values[2] > row[0]:
                    record['bound_violation'] = True
                    self.db.execute('UPDATE settings SET stopped=1 WHERE id=1')
                    self.db.execute('UPDATE events SET state="bound_violation",used=?,metadata=? WHERE id=?', (values[2], json.dumps(record), rid))
                    self.db.execute('COMMIT')
                    raise BudgetStop('Observed usage exceeded the bound; full actual usage retained, run stopped')
                self.db.execute('UPDATE events SET state="settled",used=?,metadata=? WHERE id=?', (values[2], json.dumps(record), rid))
                self.db.execute('COMMIT')
            except BaseException:
                if self.db.in_transaction:
                    self.db.execute('ROLLBACK')
                raise

    def unknown(self, rid, reason_type):
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                row = self.db.execute('SELECT metadata,state FROM events WHERE id=?', (rid,)).fetchone()
                if row is None or row[1] != 'pending':
                    raise BudgetStop('Cannot overwrite a terminal ledger event')
                record = json.loads(row[0]);record.update(error_type=reason_type, unknown_unix=time.time())
                self.db.execute('UPDATE events SET state="unknown",metadata=? WHERE id=?', (json.dumps(record), rid))
                self.db.execute('COMMIT')
            except BaseException:
                self.db.execute('ROLLBACK')
                raise

    def export(self):
        with self.lock:
            rows = [dict(request_id=x[0], stage=x[1], role=x[2], model=x[3], reserved=x[4], used=x[5], state=x[6], **json.loads(x[7])) for x in self.db.execute('SELECT * FROM events ORDER BY rowid')]
            # A violated bound is reported honestly rather than hidden by its reservation.
            charge = sum(x['used'] if x['state'] in ('settled', 'bound_violation') else x['reserved'] for x in rows)
            return {'simulation_only': self.simulation_only, 'hard_limit': self.limit, 'confirmed_plus_retained_reservations': charge,
                    'confirmed_tokens': sum(x['used'] or 0 for x in rows), 'unknown_requests': sum(x['state'] in ('pending', 'unknown') for x in rows),
                    'stopped': bool(self.db.execute('SELECT stopped FROM settings WHERE id=1').fetchone()[0]), 'events': rows}
