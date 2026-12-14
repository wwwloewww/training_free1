"""Rev10 initializes authorized ledger copies and reuses frozen admission."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import threading

from .budget import BudgetStop, Phase2BBudget
from .epoch_budget import EpochBudget, rows_sha
from .rev9_budget import (OLD_CAPS, PRIOR_CONFIRMED, PRIOR_LEDGER_SHA, PRIOR_SIZE, PRIOR_UNKNOWN,
                          SUBCAPS as REV9_CAPS, historical_rows, policy, validate_history)

LIMIT = 50_000_000
CAPS = {**REV9_CAPS, '2B-2': 14_500_000}
APPROVAL_ATTACHMENT = '331f49f1c83ab703150917c1490d2e78232dccbcd3a3f5da8067438c56687cea'
SOLVER = 'qwen3.7-plus-2026-05-26'


def prepare_ledger(path, stage, prior_sha256, accepted_calibration=None):
    path = Path(path)
    if sys.platform != 'linux' or path.is_symlink() or not path.is_file():
        raise PermissionError('Rev10 only opens a restored Linux ledger copy')
    if path.resolve().relative_to(Path.cwd().resolve()).parts[0] != 'output':
        raise PermissionError('Ledger copy belongs under this worker output')
    raw = (Path(__file__).parent / 'rev10_approval.json').read_bytes()
    approved = json.loads(raw)
    assert approved['approved_attachment_sha256'] == APPROVAL_ATTACHMENT
    assert approved['global_limit'] == LIMIT and approved['subcaps'] == CAPS
    assert approved['prior_ledger_member_sha256'] == PRIOR_LEDGER_SHA
    assert hashlib.sha256(path.read_bytes()).hexdigest() == prior_sha256
    desired = policy(LIMIT, CAPS)
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        try:
            db.execute('BEGIN IMMEDIATE')
            raw_policy, stopped = db.execute('SELECT policy,stopped FROM settings WHERE id=1').fetchone()
            before = historical_rows(db)
            historical, paid = before[:PRIOR_SIZE], before[PRIOR_SIZE:]
            assert not stopped and validate_history(historical)
            if stage == '2B-2':
                assert not paid and prior_sha256 == PRIOR_LEDGER_SHA
                assert json.loads(raw_policy) == policy(20_000_000, OLD_CAPS)
                db.execute('UPDATE settings SET policy=? WHERE id=1', (json.dumps(desired, sort_keys=True),))
            elif stage == '2B-3':
                assert json.loads(raw_policy) == desired
                assert accepted_calibration and accepted_calibration['status'] == 'passed'
                assert accepted_calibration['verified_ledger_member_sha256'] == prior_sha256
                assert accepted_calibration['all_ledger_rows_sha256'] == rows_sha(before)
                assert len(paid) == 10 and all(row[1:4] == ('2B-2', 'executor', SOLVER) and row[6] == 'settled' for row in paid)
                assert len({json.loads(row[7])['episode_id'] for row in paid}) == 10
            else:
                raise PermissionError('Unapproved Rev10 paid stage')
            after = historical_rows(db)
            assert after == before and db.execute('SELECT stopped FROM settings WHERE id=1').fetchone()[0] == stopped
            assert sum((row[5] or 0) if row[6] == 'settled' else row[4] for row in historical if row[1] == '2B-2') == 12_385_803
            db.execute('COMMIT')
            return {
                'prior_calls': len(historical), 'prior_confirmed_tokens': PRIOR_CONFIRMED,
                'historical_reserved_tokens': PRIOR_UNKNOWN, 'prior_ledger_member_sha256': prior_sha256,
                'before_rows_sha256': rows_sha(before), 'after_rows_sha256': rows_sha(after),
                'original_1721_row_sha256': rows_sha(historical), 'carried_rev10_2b2_rows': len(paid),
                'historical_rows_byte_exact': True, 'policy_before': json.loads(raw_policy),
                'rev9_approved_policy': policy(LIMIT, REV9_CAPS), 'policy_after': desired,
                'approval_sha256': hashlib.sha256(raw).hexdigest(), 'stopped_flag_unchanged': True,
                'historical_database_modified': False, 'initial_2b2_remaining_tokens': 2_114_197,
            }
        finally:
            if db.in_transaction:
                db.execute('ROLLBACK')


class Rev10Budget(Phase2BBudget):
    """Replace only schema initialization for the approved ledger policy."""

    def __init__(self, path, *, simulation_only=False):
        if sys.platform != 'linux' or type(simulation_only) is not bool:
            raise PermissionError('Trusted Linux budget initialization required')
        self.simulation_only = simulation_only
        self.limit, self.subcaps = LIMIT, dict(CAPS)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
        try:
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA synchronous=FULL')
            self.db.execute('CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), policy TEXT NOT NULL, stopped INTEGER NOT NULL DEFAULT 0)')
            self.db.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, stage TEXT NOT NULL, role TEXT NOT NULL, model TEXT NOT NULL, bound INTEGER NOT NULL, used INTEGER, state TEXT NOT NULL, metadata TEXT NOT NULL)')
            expected = json.dumps(policy(self.limit, self.subcaps, simulation_only), sort_keys=True)
            self.db.execute('INSERT OR IGNORE INTO settings(id,policy) VALUES (1,?)', (expected,))
            if self.db.execute('SELECT policy FROM settings WHERE id=1').fetchone()[0] != expected:
                raise BudgetStop('Persisted policy must match the approved Rev10 limits')
        except BaseException:
            self.db.close()
            raise


class Rev10Epoch(EpochBudget):
    def __init__(self, path, stage, prior_sha256, accepted_calibration=None):
        self.path = Path(path)
        self.stage = stage
        self.policy_migration = prepare_ledger(path, stage, prior_sha256, accepted_calibration)
        self.simulation_only = False
        self.historical_count = PRIOR_SIZE
        self.admission_closed = False
        self.waiting_requests = 0
        self.queue_timeout = 800.0
        self.lock = threading.RLock()
        self.condition = threading.Condition(self.lock)
        self.context = threading.local()
        self.active_path = self.path.with_name('active-epoch.sqlite')
        if self.active_path.exists():
            raise BudgetStop('Active epoch database already exists')
        self.total = Rev10Budget(self.path)
        self.db = self.total.db
        self.limit, self.subcaps = self.total.limit, self.total.subcaps
        try:
            existing = historical_rows(self.db)
            self.historical = existing[:PRIOR_SIZE]
            assert not self.total.export()['stopped'] and validate_history(self.historical)
            self.historical_sha256 = rows_sha(self.historical)
            self.original_ids = {row[0] for row in self.historical}
            self.active = Rev10Budget(self.active_path)
            with self.active.db:
                self.active.db.executemany('INSERT INTO events VALUES(?,?,?,?,?,?,?,?)', existing[PRIOR_SIZE:])
        except BaseException:
            if hasattr(self, 'active'):
                self.active.db.close()
            self.db.close()
            raise

    def reserve(self, stage, role, model, upper_bound, metadata):
        if stage != self.stage or (stage == '2B-2' and (role, model) != ('executor', SOLVER)):
            raise BudgetStop('Request outside the permitted Rev10 stage or model')
        return super().reserve(stage, role, model, upper_bound, {**metadata, 'budget_policy_revision': 'Rev10'})
