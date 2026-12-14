"""Explicit approved policy migration of a verified new ledger COPY only."""
from pathlib import Path
import hashlib
import json
import sqlite3
import sys

APPROVAL_SHA='6fe7446d84ebe741a2969b1e8b41544034c136838892d18e10daf3c8003fd5e0'

def rows_sha(rows):return hashlib.sha256(json.dumps(rows,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()

def migrate_approved_copy(path):
    if sys.platform!='linux':raise RuntimeError('Ledger policy migration is Nebula Linux only')
    path=Path(path);relative=path.resolve().relative_to(Path.cwd().resolve())
    if not relative.parts or relative.parts[0]!='output' or path.is_symlink():raise PermissionError('Only a new worker output ledger copy is eligible')
    raw=(Path(__file__).parent/'approved_budget_policy.json').read_bytes();assert hashlib.sha256(raw).hexdigest()==APPROVAL_SHA
    approval=json.loads(raw);assert approval['approved'] is True and approval['global_limit']==20000000
    from .gate_policy import SUBCAPS
    assert SUBCAPS==approval['new_subcaps']=={'2B-0':0,'2B-1':4000000,'2B-2':13000000,'2B-3':11000000}
    if not path.is_file():raise PermissionError('Exact prior ledger must be restored before policy migration')
    before_file_sha=hashlib.sha256(path.read_bytes()).hexdigest()
    db=sqlite3.connect(str(path),isolation_level=None)
    try:
        policy,stopped=db.execute('SELECT policy,stopped FROM settings WHERE id=1').fetchone();policy=json.loads(policy)
        rows=db.execute('SELECT * FROM events ORDER BY rowid').fetchall();historical=rows[:1235]
        assert len(historical)==1235 and sum(r[5] or 0 for r in historical)==5840709
        assert sum(r[4] for r in historical if r[6] in ('unknown','pending'))==300000 and sum(r[6]=='unknown' for r in historical)==1
        old={'limit':20000000,'subcaps':approval['old_subcaps'],'simulation_only':False,'optional_model_cap':600000}
        new={'limit':20000000,'subcaps':approval['new_subcaps'],'simulation_only':False,'optional_model_cap':600000}
        if policy==new:
            return {'migration_applied':False,'approved_policy_already_present':True,'approval_sha256':APPROVAL_SHA,'global_limit':20000000,'historical_prefix_sha256':rows_sha(historical),'stopped_flag_not_cleared':True}
        assert policy==old and not stopped and len(rows)==1235
        assert before_file_sha==approval['prior_ledger_member_sha256'],'Prior ledger bytes do not match the approved sealed archive member'
        digest=rows_sha(rows);db.execute('BEGIN IMMEDIATE')
        db.execute('UPDATE settings SET policy=? WHERE id=1',(json.dumps(new,sort_keys=True),))
        assert db.execute('SELECT * FROM events ORDER BY rowid').fetchall()==rows
        assert db.execute('SELECT stopped FROM settings WHERE id=1').fetchone()[0]==stopped
        db.execute('COMMIT');db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        receipt={'migration_applied':True,'scope':'new verified worker ledger copy only','approval_sha256':APPROVAL_SHA,'original_ledger_member_sha256':before_file_sha,
          'policy_before':old,'policy_after':new,'prior_calls':1235,'prior_confirmed_tokens':5840709,'permanent_unknown_reserved_tokens':300000,
          'all_event_row_byte_values_unchanged':True,'before_event_rows_sha256':digest,'after_event_rows_sha256':rows_sha(db.execute('SELECT * FROM events ORDER BY rowid').fetchall()),
          'stopped_flag_not_cleared':True,'budget_reset':False,'model_api_calls':0}
        path.with_suffix('.policy-migration.json').write_text(json.dumps(receipt,indent=2)+'\n')
        return receipt
    finally:
        if db.in_transaction:db.execute('ROLLBACK')
        db.close()
