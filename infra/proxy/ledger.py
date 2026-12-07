"""Fail-closed durable reservations. Unknown requests retain their full reservation."""
import json
import sqlite3
import time
import uuid


class BudgetExhausted(Exception):
    pass


class Ledger:
    def __init__(self, path, budget, check_same_thread=True):
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=check_same_thread)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS settings (budget INTEGER NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS events '
                        '(id TEXT PRIMARY KEY, state TEXT, reserved INTEGER, used INTEGER, metadata TEXT)')
        self.db.execute('INSERT INTO settings SELECT ? WHERE NOT EXISTS (SELECT 1 FROM settings)', (budget,))
        if self.db.execute('SELECT budget FROM settings').fetchone()[0] != budget:
            raise ValueError('Cannot change a persisted run budget')
        self.budget = budget

    def reserve(self, upper_bound, metadata):
        if not isinstance(upper_bound, int) or upper_bound <= 0:
            raise ValueError('A verified positive request upper bound is required')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            used = self.db.execute('SELECT COALESCE(SUM(CASE WHEN state="settled" THEN used ELSE reserved END),0) FROM events').fetchone()[0]
            if used + upper_bound > self.budget:
                raise BudgetExhausted('hard_token_budget_exhausted')
            rid = uuid.uuid4().hex
            self.db.execute('INSERT INTO events VALUES (?,"pending",?,NULL,?)',
                            (rid, upper_bound, json.dumps(metadata)))
            self.db.execute('COMMIT')
            return rid
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def settle(self, rid, usage, details=None):
        prompt, output = usage['prompt_tokens'], usage['completion_tokens']
        total = usage['total_tokens']
        if any(type(x) is not int or x < 0 for x in (prompt, output, total)) or total != prompt + output:
            raise ValueError('Invalid usage; reservation remains charged')
        reserved, state, metadata = self.db.execute('SELECT reserved,state,metadata FROM events WHERE id=?', (rid,)).fetchone()
        if state != 'pending' or total > reserved:
            raise ValueError('Usage bound violated; halt run and audit')
        record = json.loads(metadata)
        record.update(details or {})
        record.update(usage=usage, timestamp=time.time())
        self.db.execute('UPDATE events SET state="settled",used=?,metadata=? WHERE id=?', (total, json.dumps(record), rid))

    def export(self):
        return [dict(request_id=r[0], state=r[1], reserved=r[2], used=r[3], **json.loads(r[4]))
                for r in self.db.execute('SELECT * FROM events ORDER BY rowid')]
