"""Rev9 ledger initialization; reserve, settle and unknown remain frozen."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import threading

from .budget import BudgetStop, Phase2BBudget
from .epoch_budget import EpochBudget, rows_sha

LIMIT = 50_000_000
SUBCAPS = {'2B-0': 0, '2B-1': 4_000_000, '2B-2': 13_000_000, '2B-3': 35_000_000}
OLD_CAPS = {**SUBCAPS, '2B-3': 11_000_000}
PRIOR_SIZE = 1721
PRIOR_CONFIRMED = 14_585_042
PRIOR_UNKNOWN = 300_000
APPROVAL_ATTACHMENT = 'e2c21a06ef9f835b222a5a08cdda9f91b6f01180e0e16f4310748f74597018d9'
PRIOR_LEDGER_SHA = '79b838d9af645685d8f2b92536f180b39fefe92ddcad7f607efe99d71fd977f0'


def policy(limit, subcaps, simulation_only=False):
    result = {'limit': limit, 'subcaps': subcaps, 'simulation_only': simulation_only}
    if not simulation_only:
        result['optional_model_cap'] = 600000
    return result


def historical_rows(db):
    return db.execute('SELECT * FROM events ORDER BY rowid').fetchall()


def validate_history(rows):
    retained = [row for row in rows if row[6] in ('unknown', 'pending')]
    return (len(rows) == PRIOR_SIZE and sum(row[5] or 0 for row in rows) == PRIOR_CONFIRMED
            and len(retained) == 1 and retained[0][6] == 'unknown' and retained[0][4] == PRIOR_UNKNOWN
            and not any(row[6] == 'bound_violation' for row in rows))


def migrate(path):
    """Update the settings row on the verified new copy, never on the source."""
    if sys.platform != 'linux':
        raise RuntimeError('Only the trusted Nebula Linux worker migrates a ledger')
    path = Path(path)
    relative = path.resolve().relative_to(Path.cwd().resolve())
    if not relative.parts or relative.parts[0] != 'output' or path.is_symlink() or not path.is_file():
        raise PermissionError('Migration requires the verified new output ledger copy')
    approval_raw = (Path(__file__).parent / 'rev9_approval.json').read_bytes()
    approved = json.loads(approval_raw)
    assert approved['approved_attachment_sha256'] == APPROVAL_ATTACHMENT
    assert approved['global_limit'] == LIMIT and approved['subcaps'] == SUBCAPS
    original_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    assert approved['prior_ledger_member_sha256'] == original_sha == PRIOR_LEDGER_SHA
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.execute('BEGIN IMMEDIATE')
        raw_policy, stopped = db.execute('SELECT policy,stopped FROM settings WHERE id=1').fetchone()
        assert json.loads(raw_policy) == policy(20_000_000, OLD_CAPS) and not stopped
        before = historical_rows(db)
        assert validate_history(before)
        new = policy(LIMIT, SUBCAPS)
        db.execute('UPDATE settings SET policy=? WHERE id=1', (json.dumps(new, sort_keys=True),))
        after = historical_rows(db)
        assert before == after and db.execute('SELECT stopped FROM settings WHERE id=1').fetchone()[0] == stopped
        db.execute('COMMIT')
        db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        return {'prior_calls': len(before), 'prior_confirmed_tokens': PRIOR_CONFIRMED,
                'historical_reserved_tokens': PRIOR_UNKNOWN, 'prior_ledger_member_sha256': original_sha,
                'before_rows_sha256': rows_sha(before), 'after_rows_sha256': rows_sha(after),
                'historical_rows_byte_exact': True, 'policy_before': json.loads(raw_policy),
                'policy_after': new, 'approval_sha256': hashlib.sha256(approval_raw).hexdigest(),
                'stopped_flag_unchanged': True, 'historical_database_modified': False}
    finally:
        if db.in_transaction:
            db.execute('ROLLBACK')
        db.close()


class Rev9Budget(Phase2BBudget):
    """Initialize the same schema with the expressly approved budget policy."""
    def __init__(self, path, *, simulation_only=False):
        if sys.platform != 'linux' or type(simulation_only) is not bool:
            raise PermissionError('Trusted Linux budget initialization required')
        self.simulation_only = simulation_only
        self.limit = LIMIT
        self.subcaps = dict(SUBCAPS)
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
                raise BudgetStop('Persisted budget must match the approved Rev9 policy')
        except BaseException:
            self.db.close()
            raise


class Rev9Epoch(EpochBudget):
    """Keep the established atomic admission and historical unknown isolation."""
    def __init__(self, path):
        self.path = Path(path)
        self.policy_migration = migrate(self.path)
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
            raise BudgetStop('Do not reuse an active epoch database')
        self.total = Rev9Budget(self.path)
        self.db = self.total.db
        self.limit, self.subcaps = self.total.limit, self.total.subcaps
        try:
            self.historical = historical_rows(self.db)
            assert validate_history(self.historical)
            assert not self.total.export()['stopped']
            self.historical_sha256 = rows_sha(self.historical)
            self.original_ids = {row[0] for row in self.historical}
            self.active = Rev9Budget(self.active_path)
        except BaseException:
            self.db.close()
            raise

    def reserve(self, stage, role, model, upper_bound, metadata):
        if stage != '2B-3':
            raise BudgetStop('Rev9 permits new requests only in 2B-3')
        return super().reserve(stage, role, model, upper_bound, {**metadata, 'budget_policy_revision': 'Rev9'})
