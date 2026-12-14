"""Run-scoped unknown guard around the byte-frozen budget implementation.

production-ledger.sqlite retains every historical row, including unknowns.
The frozen active ledger contains this authorized revision's rows only. A
single admission lock checks aggregate historical+new cost before calling its
unchanged reserve(). Its committed reservation is mirrored durably into the
aggregate ledger BEFORE returning to the frozen broker/provider. No historical
row is changed, no artificial call is seeded, no model ID is renamed.
"""
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from .budget import Phase2BBudget, BudgetStop, OptionalModelStop
from .model_policy import is_executor_id

def rows_sha(rows):
    return hashlib.sha256(json.dumps(rows,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()

class EpochBudget:
    def __init__(self,path,*,historical_count=1235,simulation_only=False,fixture_limit=None):
        self.path=Path(path);self.simulation_only=simulation_only
        if not simulation_only:
            from .approved_policy_migration import migrate_approved_copy
            self.policy_migration=migrate_approved_copy(self.path)
        self.total=Phase2BBudget(path,simulation_only=simulation_only,fixture_limit=fixture_limit)
        self.db=self.total.db;self.limit=self.total.limit;self.subcaps=self.total.subcaps
        self.lock=threading.RLock();self.condition=threading.Condition(self.lock);self.context=threading.local();self.historical_count=historical_count
        self.admission_closed=False;self.waiting_requests=0;self.queue_timeout=2.0 if simulation_only else 800.0
        existing=self.db.execute('SELECT * FROM events ORDER BY rowid').fetchall()
        if len(existing)<historical_count:raise BudgetStop('Historical row prefix missing')
        self.historical=existing[:historical_count];self.historical_sha256=rows_sha(self.historical)
        if not simulation_only:
            if historical_count!=1235 or sum(x[5] or 0 for x in self.historical)!=5840709 or sum(x[4] for x in self.historical if x[6] in ('unknown','pending'))!=300000 or sum(x[6]=='unknown' for x in self.historical)!=1:raise BudgetStop('Pinned Rev3-Rev7 carry does not match1235/5840709+300000')
        self.original_ids={x[0] for x in self.historical}
        self.active_path=self.path.with_name('active-epoch.sqlite')
        if self.active_path.exists():raise BudgetStop('Never silently reuse an active epoch database')
        self.active=Phase2BBudget(self.active_path,simulation_only=simulation_only,fixture_limit=fixture_limit)
        # Later stages restore all rows of this revision, retaining its own
        # unknown guard and spending. This is not a fresh spending allowance.
        for row in existing[historical_count:]:self.active.db.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?)',row)
        if self.total.export()['stopped']:raise BudgetStop('An earlier durable stop cannot be cleared')

    def _sync(self):
        assert self.db.execute('SELECT * FROM events ORDER BY rowid LIMIT ?', (self.historical_count,)).fetchall()==self.historical
        self.db.execute('BEGIN IMMEDIATE')
        try:
            for row in self.active.db.execute('SELECT * FROM events ORDER BY rowid').fetchall():
                if row[0] in self.original_ids:raise BudgetStop('New epoch collided with historical identity')
                old=self.db.execute('SELECT * FROM events WHERE id=?',(row[0],)).fetchone()
                if old is None:self.db.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?)',row)
                elif old!=row:self.db.execute('UPDATE events SET stage=?,role=?,model=?,bound=?,used=?,state=?,metadata=? WHERE id=?',(*row[1:],row[0]))
            if self.active.export()['stopped']:self.db.execute('UPDATE settings SET stopped=1 WHERE id=1')
            self.db.execute('COMMIT')
        except BaseException:
            if self.db.in_transaction:self.db.execute('ROLLBACK')
            raise

    def reserve(self,stage,role,model,upper_bound,metadata):
        with self.condition:
            charge=lambda xs:sum(x['used'] if x['state'] in ('settled','bound_violation') else x['reserved'] for x in xs)
            if type(upper_bound) is not int or upper_bound<=0:raise ValueError('Positive conservative bound required')
            deadline=time.monotonic()+self.queue_timeout
            while True:
                self._sync();e=self.total.export();events=e['events']
                if self.admission_closed or e['stopped'] or stage not in self.subcaps:raise BudgetStop('Aggregate admission closed, durable stop, or invalid stage')
                total=charge(events);subtotal=charge([x for x in events if x['stage']==stage])
                if total+upper_bound<=self.limit and subtotal+upper_bound<=self.subcaps[stage]:break
                pending=[x for x in events[self.historical_count:] if x['state']=='pending']
                if not pending or total-charge(pending)+upper_bound>self.limit or subtotal-charge([x for x in pending if x['stage']==stage])+upper_bound>self.subcaps[stage]:raise BudgetStop('Historical+new confirmed/retained spending cannot fit bound')
                remaining=deadline-time.monotonic()
                if remaining<=0:raise BudgetStop('Bounded admission wait expired; no provider call')
                self.waiting_requests+=1
                try:self.condition.wait(remaining)
                finally:self.waiting_requests-=1
            if not self.simulation_only and stage=='2B-1' and model not in ('qwen4-max','qwen3.6-plus-2026-04-02') and not is_executor_id(model) and charge([x for x in events if x['stage']==stage and x['model']==model])+upper_bound>600000:raise OptionalModelStop('Aggregate optional600K fuse')
            episode=getattr(self.context,'episode_id',None)
            tagged={**metadata,'qualification_revision':'Rev8'}
            if episode is not None:tagged['episode_id']=episode
            rid=self.active.reserve(stage,role,model,upper_bound,tagged)
            self._sync() # Must succeed durably before the provider is reachable.
            return rid

    def settle(self,rid,usage):
        with self.condition:
            try:return self.active.settle(rid,usage)
            finally:self._sync();self.condition.notify_all()

    def unknown(self,rid,reason_type):
        with self.condition:
            try:return self.active.unknown(rid,reason_type)
            finally:self._sync();self.condition.notify_all()

    def close_admission(self):
        with self.condition:self.admission_closed=True;self.condition.notify_all()

    def export(self):
        with self.lock:
            self._sync();value=self.total.export();new=self.active.export()
            value.update(historical_calls=self.historical_count,historical_rows_sha256=self.historical_sha256,
                historical_unknown_requests=sum(x[6] in ('pending','unknown') for x in self.historical),
                historical_retained_unknown_reservations=sum(x[4] for x in self.historical if x[6] in ('pending','unknown')),
                revision_unknown_requests=new['unknown_requests'],revision_confirmed_tokens=new['confirmed_tokens'],revision_calls=len(new['events']))
            return value

    def close(self):
        with self.lock:
            self._sync()
            for b in (self.active,self.total):b.db.execute('PRAGMA wal_checkpoint(TRUNCATE)');b.db.close()
