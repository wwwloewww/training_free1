"""Linux-only approved13M policy tests; no model key, provider or benchmark read."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
import sys
import tarfile
import urllib.request

def main():
    if sys.platform!='linux':raise RuntimeError('Policy test execution is Nebula Linux only')
    root=Path.cwd();out=root/'output';folder=out/'budget-policy-preflight';folder.mkdir()
    private=json.loads((root/'private-offline.json').read_text());assert private['model_calls_allowed'] is False and private['hard_token_budget']==0
    from .budget import Phase2BBudget,BudgetStop
    from .epoch_budget import EpochBudget
    from .gate_policy import SUBCAPS,validate_config
    here=Path(__file__).parent;config=json.loads((here/'config.json').read_text());assert validate_config(config)
    assert SUBCAPS=={'2B-0':0,'2B-1':4000000,'2B-2':13000000,'2B-3':11000000}
    approval=json.loads((here/'approved_budget_policy.json').read_text())
    for name,digest in approval['frozen_five_sha256'].items():assert hashlib.sha256((here/name).read_bytes()).hexdigest()==digest
    tests=[]
    def passed(name,**details):tests.append({'name':name,'passed':True,**details})
    passed('approved_config_and_five_frozen_SHA')
    spec=private['prior_ledger'];opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(spec['archive_get'],timeout=180) as response:raw=response.read()
    assert len(raw)==spec['bytes'] and hashlib.sha256(raw).hexdigest()==spec['sha256']
    ledger=None
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r|gz') as archive:
        for m in archive:
            if m.name==spec['member']:
                assert ledger is None and m.isfile();ledger=archive.extractfile(m).read()
    assert ledger is not None and len(ledger)==spec['member_bytes'] and hashlib.sha256(ledger).hexdigest()==spec['member_sha256']
    path=folder/'verified-production-ledger-copy.sqlite';path.write_bytes(ledger);path.chmod(0o600);del raw,ledger
    budget=EpochBudget(path)
    before=budget.db.execute('SELECT * FROM events ORDER BY rowid').fetchall();e=budget.export()
    assert len(before)==1235 and e['confirmed_tokens']==5840709 and e['confirmed_plus_retained_reservations']==6140709
    assert e['historical_retained_unknown_reservations']==300000 and e['revision_calls']==e['revision_unknown_requests']==0
    assert budget.subcaps==SUBCAPS and budget.limit==20000000
    migration=budget.policy_migration;assert migration['all_event_row_byte_values_unchanged'] and migration['before_event_rows_sha256']==migration['after_event_rows_sha256']
    passed('new_copy_policy_migration_preserves_all1235_rows_and300K',migration=migration)
    try:budget.reserve('2B-2','executor','qwen3.7-plus-2026-05-26',9358531,{'zero_model_preflight':'must reject before event creation'})
    except BudgetStop:pass
    else:raise AssertionError('Historical3,641,470 plus upper bound must exceed13M')
    assert budget.db.execute('SELECT * FROM events ORDER BY rowid').fetchall()==before and budget.export()['revision_calls']==0
    passed('production_history_plus_bound_fuse_no_fake_event_created')
    budget.close()
    def make(name):return Phase2BBudget(folder/(name+'.simulation.sqlite'),simulation_only=True)
    def settle(b,rid,n):b.settle(rid,{'prompt_tokens':n,'completion_tokens':0,'total_tokens':n})
    b=make('stage-boundary')
    try:
        rid=b.reserve('2B-2','executor','synthetic-policy-test',13000000,{});settle(b,rid,13000000)
        try:b.reserve('2B-2','executor','synthetic-policy-test',1,{})
        except BudgetStop:pass
        else:raise AssertionError('13M+1 admitted')
        passed('exact13M_stage_boundary_and_next_token_rejected')
    finally:b.db.close()
    b=make('shared-global')
    try:
        for stage,n in [('2B-1',4000000),('2B-2',13000000),('2B-3',3000000)]:
            rid=b.reserve(stage,'executor','synthetic-policy-test',n,{});settle(b,rid,n)
        assert b.export()['confirmed_plus_retained_reservations']==20000000
        try:b.reserve('2B-3','executor','synthetic-policy-test',1,{})
        except BudgetStop:pass
        else:raise AssertionError('Subcaps cannot authorize28M; global20M must dominate')
        passed('shared20M_global_fuse_overrides_nominal28M_subcap_sum')
    finally:b.db.close()
    b=make('concurrency')
    try:
        def reserve(_):
            try:return b.reserve('2B-2','executor','synthetic-policy-test',7000000,{})
            except BudgetStop:return None
        with ThreadPoolExecutor(max_workers=2) as pool:rows=list(pool.map(reserve,range(2)))
        assert sum(x is not None for x in rows)==1 and b.export()['confirmed_plus_retained_reservations']==7000000
        passed('concurrent_reservations_atomic_7M_plus7M_cannot_exceed13M')
    finally:b.db.close()
    b=make('unknown')
    try:
        rid=b.reserve('2B-2','executor','synthetic-policy-test',100,{});b.unknown(rid,'synthetic-no-usage')
        assert b.export()['confirmed_plus_retained_reservations']==100 and b.export()['unknown_requests']==1
        try:b.reserve('2B-2','executor','synthetic-policy-test',1,{})
        except BudgetStop:pass
        else:raise AssertionError('Unknown guard must retain reservation and stop model')
        passed('unknown_reservation_never_released_or_retried')
    finally:b.db.close()
    result={'status':'passed','tests':tests,'tests_passed':len(tests),'global_limit':20000000,'subcaps':SUBCAPS,'production_prior_calls':1235,'production_new_calls':0,'permanent_unknown_reserved_tokens':300000,'model_api_calls':0,'api_tokens':0,'synthetic_tests_use_separate_simulation_databases':True,'approval_sha256':hashlib.sha256((here/'approved_budget_policy.json').read_bytes()).hexdigest(),'config_sha256':hashlib.sha256((here/'config.json').read_bytes()).hexdigest()}
    (out/'approved_budget_preflight.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'approved_policy_preflight':'passed','tests_passed':len(tests),'model_api_calls':0}),flush=True)

if __name__=='__main__':main()
