"""Reconcile only user-supplied complete provider audits; never estimate usage."""
import argparse
from datetime import datetime,timezone,timedelta
import fcntl
import hashlib
import json
from pathlib import Path
from infra.proxy.service import Proxy
from .stage1b_resume_prepare import rows,read


def utc(value):
    result=datetime.fromisoformat(value.replace('Z','+00:00'))
    if result.tzinfo is None:result=result.replace(tzinfo=timezone(timedelta(hours=8)))
    return result.astimezone(timezone.utc)


def canonical_usage(record):
    value=record['usage'];result={}
    for dest,keys in (('prompt_tokens',('input_tokens','prompt_tokens')),('completion_tokens',('output_tokens','completion_tokens')),
                      ('total_tokens',('total_tokens',))):
        item=next((value[key] for key in keys if key in value),None)
        if isinstance(item,str) and item.isdigit():item=int(item)
        assert type(item) is int and item>=0, 'Missing provider usage must stay unknown; no zero filling'
        result[dest]=item
    assert result['total_tokens']==result['prompt_tokens']+result['completion_tokens']
    return result


def match(unknown,records,failures):
    assert len(records)==len(unknown)>0,'The complete provider error set must match the unresolved client request count'
    assert len({r['request_id'] for r in records})==len(records)
    assert len({r.get('apikey_id') for r in records})==1 and records[0].get('apikey_id')
    assert len({r.get('workspace_id') for r in records})==1 and records[0].get('workspace_id')
    normalized=[canonical_usage(r) for r in records];edges={}
    for i,row in enumerate(unknown):
        event=failures[row['request_id']]
        assert event['error_type']=='HTTPError' and event.get('partial_transport') is None
        start=utc(row['timestamp_utc']);end=start+timedelta(milliseconds=event['latency_ms'])
        candidates=[]
        for j,record in enumerate(records):
            status=record['status_code']
            if isinstance(status,str) and status.isdigit():status=int(status)
            assert type(status) is int and 400<=status<600
            if record['model']==row['mapped_model'] and start-timedelta(seconds=2)<=utc(record['start_time'])<=end+timedelta(seconds=2):
                candidates.append(j)
        assert candidates,'No provider error matches this original dispatch window'
        # When timestamps overlap, billing must still be uniquely determined.
        assert len({json.dumps(normalized[j],sort_keys=True) for j in candidates})==1, \
            'Ambiguous audit matching with different usages requires explicit Request-ID evidence'
        edges[i]=candidates
    assigned={}
    def augment(i,seen):
        for j in edges[i]:
            if j in seen:continue
            seen.add(j)
            if j not in assigned or augment(assigned[j],seen):assigned[j]=i;return True
        return False
    assert all(augment(i,set()) for i in edges),'Provider errors do not cover every failed client dispatch one-to-one'
    return {row['request_id']:{'usage':normalized[edges[i][0]],
        'possible_provider_request_ids':[records[j]['request_id'] for j in edges[i]],
        'binding':'exact_time_window' if len(edges[i])==1 else 'complete_error_set_with_identical_usage_in_every_possible_match'}
        for i,row in enumerate(unknown)}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--provider-audit',type=Path,required=True);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    plan=read(args.plan);assert plan['stage']=='1B' and not plan['stage1c_authorized']
    root=args.plan.parent/'coordinator';assert root.resolve().is_relative_to(Path('work/stage1b').resolve())
    lock=(root/'coordinator.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    audit=read(args.provider_audit)
    assert audit['scope']['user_confirms_this_project_api_key_and_workspace'] is True, \
        'Provider audit scope must be explicitly confirmed; do not infer an account or API key'
    records=audit['records'];unknown=[];failures={};by_seed={}
    for cfg in plan['seeds']:
        name=cfg['name'];ledger=rows(root/name/'proxy/ledger.sqlite');by_seed[name]=ledger
        unknown.extend({**row,'seed_name':name} for row in ledger if row['state']!='settled')
        for line in (root/name/'proxy/events.jsonl').read_text().splitlines():
            event=json.loads(line)
            if event['event']=='unknown_or_failed':failures[event['request_id']]=event
    decisions=match(unknown,records,failures);digest=hashlib.sha256(args.provider_audit.read_bytes()).hexdigest()
    assert all(decisions[row['request_id']]['usage']['total_tokens']<=row['reserved'] for row in unknown)
    result={'stage':'1B','provider_audit_sha256':digest,'matched_failed_requests':len(decisions),
        'provider_reported_tokens':sum(r['usage']['total_tokens'] for r in decisions.values()),
        'missing_usage_estimated':False,'applied':False,'new_model_generation_calls':0}
    if args.apply:
        for cfg in plan['seeds']:
            name=cfg['name'];proxy=Proxy('unused-no-network','unused',cfg['aliases'],root/name/'proxy',cfg['model_policy'],budget=80000000,stage='1B')
            for row in by_seed[name]:
                if row['request_id'] not in decisions:continue
                decision=decisions[row['request_id']]
                details={'settlement_source':'provider_audit_verified','provider_audit_sha256':digest,
                    'provider_request_ids_possible':decision['possible_provider_request_ids'],
                    'provider_audit_binding':decision['binding'],'original_http_failure_preserved':True,
                    'cached_tokens':None,'cache_field':None,'noncached_equivalent_tokens':None}
                proxy.ledger.settle(row['request_id'],decision['usage'],details)
                proxy.append({'event':'settled','request_id':row['request_id'],
                    'usage':decision['usage'],**details})
            proxy.ledger.db.close()
        result['applied']=True
        path=args.plan.parent/'provider_audit_reconciliation.json';path.write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
