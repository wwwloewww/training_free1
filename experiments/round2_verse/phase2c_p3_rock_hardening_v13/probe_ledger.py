"""P3-only SQLite reservations with a transactional transition log for replay."""

import json
from pathlib import Path
import sqlite3
import threading
import time
import uuid

if __package__:
    from ..phase2b_rev8_resume.budget import BudgetStop, Phase2BBudget
    from .policy import AUTH, NAME, STAGE, MODEL, TOTAL
else:
    from phase2b_rev8_resume.budget import BudgetStop, Phase2BBudget
    from policy import AUTH, NAME, STAGE, MODEL, TOTAL

SETTINGS = dict(namespace=NAME, limit=TOTAL, stage=STAGE, role='executor', model=MODEL,
                min_request_interval=AUTH['min_request_interval'], preflight_concurrency_cap=1,
                api_concurrency_cap=AUTH['api_concurrency_cap'], reservation_floor=AUTH['reservation_floor'])


class ProbeLedger(Phase2BBudget):
    """Keep the reviewed usage settlement and unknown-reservation handling."""

    def __init__(self, path, *, clock=time.monotonic, sleep=time.sleep):
        path = Path(path)
        if path.exists() or path.is_symlink() or path.name != AUTH['ledger']:
            raise ValueError('A dedicated Phase 2C probe ledger is required')
        self.simulation_only = False
        self.limit, self.subcaps = TOTAL, {STAGE: TOTAL}
        self.lock = threading.RLock()
        # Both stage brokers use this same ledger. Never sleep with the DB lock held.
        self.start_lock = threading.Lock()
        self.clock, self.sleep = clock, sleep
        self.last_start = None
        self.api_concurrency_cap = AUTH['api_concurrency_cap']
        settings = json.dumps(SETTINGS, sort_keys=True)
        path.touch(mode=0o600, exist_ok=False)
        db = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
        self.db = db
        try:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=FULL')
            db.executescript('''
                CREATE TABLE IF NOT EXISTS settings (
                    id INTEGER PRIMARY KEY CHECK(id=1), policy TEXT NOT NULL, stopped INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS events (
                    id TEXT PRIMARY KEY, stage TEXT NOT NULL, role TEXT NOT NULL, model TEXT NOT NULL,
                    bound INTEGER NOT NULL, used INTEGER, state TEXT NOT NULL, metadata TEXT NOT NULL
                );
                CREATE TABLE transitions (request_id TEXT NOT NULL, state TEXT NOT NULL);
                CREATE TRIGGER on_reserve AFTER INSERT ON events BEGIN
                    INSERT INTO transitions VALUES (NEW.id, NEW.state);
                END;
                CREATE TRIGGER on_finish AFTER UPDATE OF state ON events BEGIN
                    INSERT INTO transitions VALUES (NEW.id, NEW.state);
                END;
            ''')
            db.execute('INSERT OR IGNORE INTO settings(id, policy) VALUES (1, ?)', (settings,))
            if db.execute('SELECT policy FROM settings WHERE id=1').fetchone() != (settings,):
                raise BudgetStop('The stored Phase 2C ledger policy differs')
        except BaseException:
            db.close()
            raise

    def reserve(self, stage, role, model, upper_bound, metadata):
        if ((stage, role, model) != (STAGE, 'executor', MODEL)
                or type(upper_bound) is not int or upper_bound < AUTH['reservation_floor']
                or set(metadata) - {'episode_id', 'wire_sha256', 'sdk_retries', 'upstream_temperature',
                                    'temperature_waiver_used', 'preflight_bound'}):
            raise BudgetStop('Undeclared probe or missing request bound')
        charged = "CASE WHEN state IN ('settled', 'bound_violation') THEN used ELSE bound END"
        with self.lock:
            db = self.db
            db.execute('BEGIN IMMEDIATE')
            try:
                if db.execute('SELECT stopped FROM settings WHERE id=1').fetchone()[0]:
                    raise BudgetStop('Ledger was stopped')
                # SQLite 3.26 on Nebula predates aggregate FILTER. COUNT skips NULL.
                pending, unknown, charged_total = db.execute(
                    f"""SELECT COUNT(CASE WHEN state='pending' THEN 1 END),
                               COUNT(CASE WHEN state='unknown' THEN 1 END),
                               COALESCE(SUM({charged}), 0) FROM events""").fetchone()
                if unknown or pending >= self.api_concurrency_cap:
                    raise BudgetStop('Unknown usage or dispatch concurrency limit')
                if charged_total + upper_bound > TOTAL:
                    raise BudgetStop('Request exceeds the remaining hard budget')
                if metadata.get('episode_id', '').startswith('a-'):
                    # Stage A is serial and first. Its subcap covers the input estimate and
                    # the 4096 completion limit. The full global reservation still applies.
                    bound = metadata['preflight_bound']
                    if pending or not 4096 < bound <= AUTH['preflight_cap'] - charged_total:
                        raise BudgetStop('Stage A subcap or overlap')
                request = uuid.uuid4().hex
                event = {**metadata, 'reserved_unix': time.time(), 'simulation_only': False}
                db.execute('INSERT INTO events VALUES (?, ?, ?, ?, ?, NULL, "pending", ?)',
                           (request, stage, role, model, upper_bound, json.dumps(event)))
                db.execute('COMMIT')
                return request
            except BaseException:
                db.execute('ROLLBACK')
                raise

    def close_clean(self):
        with self.lock:
            try:
                if self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone() != (0, 0, 0):
                    raise RuntimeError('Incomplete SQLite checkpoint')
            finally:
                self.db.close()
