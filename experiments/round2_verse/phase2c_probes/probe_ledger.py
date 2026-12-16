"""Independent SQLite ledger with the authorized P1–P3 ceilings."""

import json
from pathlib import Path
import sqlite3
import threading
import time
import uuid

from phase2b_rev8_resume.budget import BudgetStop, Phase2BBudget

TOTAL = 5_000_000
STAGE_LIMITS = {'2C-P0': 0, '2C-P1': 1_000_000, '2C-P2': 1_000_000, '2C-P3': 3_000_000}
MODEL_LIMITS = {
    '2C-P1': {'MiniMax-M2.5': 400_000, 'glm-5': 400_000, 'deepseek-v4-pro': 400_000},
    '2C-P2': {'glm-5': 500_000, 'deepseek-v4-pro': 500_000},
    '2C-P3': {'MiniMax-M2.5': 3_000_000},
}
ROLES = {'2C-P1': {'optimizer', 'outer_meta'}, '2C-P2': {'executor'}, '2C-P3': {'executor'}}


class ProbeLedger(Phase2BBudget):
    """Keep the reviewed usage settlement and unknown-reservation handling."""

    def __init__(self, path):
        path = Path(path)
        if path.is_symlink() or path.name != 'phase2c-probes.sqlite':
            raise ValueError('A dedicated Phase 2C probe ledger is required')
        self.simulation_only = False
        self.limit, self.subcaps = TOTAL, STAGE_LIMITS
        self.lock = threading.RLock()
        settings = json.dumps({'namespace': 'phase2c_probes', 'limit': TOTAL,
                               'stages': STAGE_LIMITS, 'models': MODEL_LIMITS}, sort_keys=True)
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
            ''')
            db.execute('INSERT OR IGNORE INTO settings(id, policy) VALUES (1, ?)', (settings,))
            if db.execute('SELECT policy FROM settings WHERE id=1').fetchone() != (settings,):
                raise BudgetStop('The stored Phase 2C ledger policy differs')
        except BaseException:
            db.close()
            raise

    def reserve(self, stage, role, model, upper_bound, metadata):
        if (stage not in MODEL_LIMITS or role not in ROLES[stage] or model not in MODEL_LIMITS[stage]
                or type(upper_bound) is not int or upper_bound < 1):
            raise BudgetStop('Undeclared probe or missing request bound')
        charged = 'CASE state WHEN "settled" THEN used WHEN "bound_violation" THEN used ELSE bound END'
        with self.lock:
            db = self.db
            db.execute('BEGIN IMMEDIATE')
            try:
                if db.execute('SELECT stopped FROM settings WHERE id=1').fetchone()[0]:
                    raise BudgetStop('Ledger was stopped')
                if db.execute('SELECT 1 FROM events WHERE state="pending" LIMIT 1').fetchone():
                    raise BudgetStop('A previous in-flight request needs resolution')
                if db.execute('SELECT 1 FROM events WHERE stage=? AND model=? AND state="unknown" LIMIT 1',
                              (stage, model)).fetchone():
                    raise BudgetStop('Unknown usage quarantined this model for this probe')
                for predicate, args, cap in (
                    ('1', (), TOTAL), ('stage=?', (stage,), STAGE_LIMITS[stage]),
                    ('stage=? AND model=?', (stage, model), MODEL_LIMITS[stage][model]),
                ):
                    used = db.execute(f'SELECT COALESCE(SUM({charged}), 0) FROM events WHERE {predicate}',
                                      args).fetchone()[0]
                    if upper_bound + used > cap:
                        raise BudgetStop('Request exceeds the remaining hard budget')
                request = uuid.uuid4().hex
                event = {**metadata, 'reserved_unix': time.time(), 'simulation_only': False}
                db.execute('INSERT INTO events VALUES (?, ?, ?, ?, ?, NULL, "pending", ?)',
                           (request, stage, role, model, upper_bound, json.dumps(event)))
                db.execute('COMMIT')
                return request
            except BaseException:
                db.execute('ROLLBACK')
                raise
