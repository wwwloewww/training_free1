"""Verify the exact Rev11 ledger and admit only its Rev12 micro continuation."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import threading

from .budget import BudgetStop, Phase2BBudget
from .epoch_budget import EpochBudget, rows_sha
from .rev9_budget import historical_rows, policy, validate_history

LIMIT = 50_000_000
CAPS = {'2B-0': 0, '2B-1': 4_000_000, '2B-2': 14_500_000, '2B-3': 35_000_000}
PRIOR_SIZE = 2054
PRIOR_CONFIRMED = 18_656_254
PRIOR_UNKNOWN = 300_000
PRIOR_CHARGED = PRIOR_CONFIRMED + PRIOR_UNKNOWN
STAGE3_CHARGED = 4_009_692
AVAILABLE = CAPS['2B-3'] - STAGE3_CHARGED
APPROVAL_ATTACHMENT = '2edccd987d2c84d71cc68c42d8d5b17ec05c9c96ae396790464a86c75f99ff6a'
PRIOR_LEDGER_SHA = '6415ff942e36689f71930610e668feb564eb0bc00f909318f3a938e6f3380fff'
PRIOR_LEDGER_BYTES = 2_027_520
SOLVER = 'qwen3.7-plus-2026-05-26'


def inspect_ledger(path, source_sha, expected_rows_sha):
    path = Path(path)
    if sys.platform != 'linux' or path.is_symlink() or not path.is_file():
        raise PermissionError('A restored Linux ledger copy is required')
    if path.resolve().relative_to(Path.cwd().resolve()).parts[0] != 'output':
        raise PermissionError('Ledger copy must stay in this worker output')
    raw = (Path(__file__).parent / 'rev12_approval.json').read_bytes()
    approved = json.loads(raw)
    assert approved['approved_attachment_sha256'] == APPROVAL_ATTACHMENT
    assert approved['global_limit'] == LIMIT and approved['subcaps'] == CAPS
    assert approved['prior_ledger_member_sha256'] == source_sha == PRIOR_LEDGER_SHA
    assert approved['prior_ledger_rows_sha256'] == expected_rows_sha
    assert path.stat().st_size == PRIOR_LEDGER_BYTES
    assert hashlib.sha256(path.read_bytes()).hexdigest() == source_sha
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, isolation_level=None)) as db:
        raw_policy, stopped = db.execute('SELECT policy,stopped FROM settings WHERE id=1').fetchone()
        assert json.loads(raw_policy) == policy(LIMIT, CAPS) and stopped == 0
        before = historical_rows(db)
        digest = rows_sha(before)
        assert len(before) == PRIOR_SIZE and digest == expected_rows_sha
        assert validate_history(before[:1721])
        imo, micro = before[1721:1731], before[1731:]
        assert len(imo) == 10 and all(row[1:4] == ('2B-2', 'executor', SOLVER) and row[6] == 'settled' for row in imo)
        assert sum(row[5] for row in imo) == 61_520
        assert len(micro) == 323 and all(row[1] == '2B-3' and row[6] == 'settled' for row in micro)
        assert sum(row[5] for row in micro) == sum(row[5] for row in before if row[1] == '2B-3') == STAGE3_CHARGED
        assert sum(row[5] or 0 for row in before) == PRIOR_CONFIRMED
    return before, {
        'prior_calls': len(before), 'prior_confirmed_tokens': PRIOR_CONFIRMED,
        'historical_reserved_tokens': PRIOR_UNKNOWN, 'prior_charged_tokens': PRIOR_CHARGED,
        'prior_ledger_member_sha256': source_sha, 'before_rows_sha256': digest, 'after_rows_sha256': digest,
        'historical_rows_byte_exact': True, 'policy_before': json.loads(raw_policy), 'policy_after': json.loads(raw_policy),
        'stopped_flag_unchanged': True, 'historical_database_modified': False,
        'prior_2b3_charged_tokens': STAGE3_CHARGED, 'initial_2b3_remaining_tokens': AVAILABLE,
        'approval_sha256': hashlib.sha256(raw).hexdigest(),
    }


class Rev12Budget(Phase2BBudget):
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
                raise BudgetStop('Persisted policy must match the approved Rev12 limits')
        except BaseException:
            self.db.close()
            raise


class Rev12Epoch(EpochBudget):
    def __init__(self, path, source_sha, expected_rows_sha):
        self.path = Path(path).resolve()
        self.historical, self.policy_migration = inspect_ledger(self.path, source_sha, expected_rows_sha)
        self.simulation_only = False
        self.historical_count = PRIOR_SIZE
        self.historical_sha256 = expected_rows_sha
        self.original_ids = {row[0] for row in self.historical}
        self.admission_closed = False
        self.waiting_requests = 0
        self.queue_timeout = 800.0
        self.lock = threading.RLock()
        self.condition = threading.Condition(self.lock)
        self.context = threading.local()
        self.active_path = self.path.with_name('active-epoch.sqlite')
        if self.active_path.exists():
            raise BudgetStop('Active epoch database already exists')
        self.total = Rev12Budget(self.path)
        self.db = self.total.db
        self.limit, self.subcaps = self.total.limit, self.total.subcaps
        try:
            assert historical_rows(self.db) == self.historical
            assert not self.total.export()['stopped']
            self.active = Rev12Budget(self.active_path)
        except BaseException:
            self.db.close()
            raise

    def reserve(self, stage, role, model, upper_bound, metadata):
        if stage != '2B-3':
            raise BudgetStop('New Rev12 calls are permitted only in 2B-3')
        return super().reserve(stage, role, model, upper_bound, {**metadata, 'budget_policy_revision': 'Rev12'})
