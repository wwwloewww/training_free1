"""One fair 32-call scheduler; three completely separate 80M ledgers."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import itertools
import fcntl
import json
from pathlib import Path
import re
import threading
import hashlib
import time
import urllib.error
import oss2
from infra.oss import bucket, PREFIX
from infra.proxy.ledger import BudgetExhausted
from infra.proxy.service import Proxy, load_api
from infra.proxy.rate_gate import RateGate,RateQueueExpired
from infra.proxy.recovery_policy import closed_response_failure


def transport(fn):
    for attempt in range(3):
        try:return fn()
        except (oss2.exceptions.RequestError,oss2.exceptions.ServerError):
            if attempt==2:raise
            time.sleep(attempt+1)


def accounting(proxy,row):
    return {'request_id':row['request_id'],'state':row['state'],'reserved':row['reserved'],
            'usage':row.get('usage')}


class SeedService:
    def __init__(self,plan,root,api,rate_gate=None):
        self.plan=plan;self.root=root;self.root.mkdir(parents=True,exist_ok=True)
        self.prefix=plan['rpc_prefix'];assert self.prefix.startswith(PREFIX+'stage1b/')
        for d in ('claims','responses'):(self.root/d).mkdir(exist_ok=True)
        self.proxy=Proxy(*api,model_map=plan['aliases'],root=self.root/'proxy',
                         model_policy=plan['model_policy'],budget=80000000,stage='1B',rate_gate=rate_gate,
                         retained_pending_ids=plan.get('retained_pending_ids'))
        self.completed=set();self.cursor=-1;self.local=threading.local()

    def handle(self,key):
        try:return self._handle(key)
        except (ValueError,TypeError,KeyError,AssertionError,StopIteration):
            slot=key.rsplit('/',1)[-1]
            if not re.fullmatch(r'\d{5}\.json',slot):return 400
            envelope={'status':400,'payload':{'error':{'code':'trusted_rpc_context_rejected'}}}
            data=json.dumps(envelope).encode();cached=self.root/'responses'/slot
            tmp=cached.with_suffix('.tmp');tmp.write_bytes(data);tmp.replace(cached)
            store=getattr(self.local,'store',None) or bucket()
            transport(lambda:store.put_object(self.prefix+'responses/'+slot,data))
            return 400

    def _handle(self,key):
        if not hasattr(self.local,'store'):self.local.store=bucket()
        store=self.local.store;slot=key.rsplit('/',1)[-1]
        if not re.fullmatch(r'\d{5}\.json',slot):raise ValueError('Invalid RPC slot')
        dest=self.prefix+'responses/'+slot;cached=self.root/'responses'/slot
        if cached.exists():
            data=cached.read_bytes();transport(lambda:store.put_object(dest,data));return json.loads(data)['status']
        if transport(lambda:store.object_exists(dest)):return 200
        payload=json.loads(transport(lambda:store.get_object(key).read()))
        rpc_slot=self.plan['name']+':'+slot[:-5]
        with self.proxy.lock:
            old=next((r for r in self.proxy.ledger.export() if r.get('rpc_slot')==rpc_slot),None)
        envelope=None
        if old is not None:
            journal=self.proxy.response_journal/(old['request_id']+'.json')
            if journal.exists():
                envelope={'status':200,'payload':json.loads(journal.read_text())['response'],
                          'accounting':accounting(self.proxy,old)}
            else:
                envelope={'status':409,'payload':{'error':{'code':'uncertain_prior_dispatch'}},
                          'accounting':accounting(self.proxy,old)}
        # A claim alone cannot imply a provider call: reservation is the durable
        # proof that dispatch could have started. No reservation => safe retry.
        (self.root/'claims'/slot).touch(exist_ok=True)
        if envelope is None:
            role=payload['role'];body=payload['body'];context=payload['context']
            if role not in ('coach_meta','solver_task') or payload['seed']!=self.plan['seed']:
                raise ValueError('Cross-seed or role request rejected')
            expected='coach_qwen' if role=='coach_meta' else 'solver_qwen'
            if body.get('model')!=expected or not payload['run_id'].startswith(self.plan['run_id']+'-'):
                raise ValueError('Frozen routing mismatch')
            if set(context)-{'generation_id','split','question_id'} or not 0<=context['generation_id']<=15:
                raise ValueError('Invalid task context')
            replacement=payload.get('replacement_of')
            if replacement:
                with self.proxy.lock:
                    rows=self.proxy.ledger.export();original=next(r for r in rows if r['request_id']==replacement)
                    assert not any(r.get('replacement_of')==replacement for r in rows),'Only one bounded replacement is permitted'
                assert replacement in self.plan.get('replacement_request_ids',[])
                assert not original.get('replacement_of'), 'Replacement chains are forbidden'
                assert role=='solver_task' and context['generation_id']==original['generation_id'] and context['split'] in ('train','val','screen')
                assert context['split']==original['split']
                assert context['question_id']==original['question_id']
                assert hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()==original['request_sha256']
                context={**context,'replacement_of':replacement}
            context={**context,'rpc_slot':rpc_slot}
            admission_began=time.monotonic()
            while envelope is None:
                try:
                    response=self.proxy.dispatch(body,role,payload['run_id'],self.plan['seed'],
                        requested_model=payload.get('requested_model'),context=context)
                    with self.proxy.lock:row=next(r for r in self.proxy.ledger.export() if r.get('rpc_slot')==rpc_slot)
                    envelope={'status':200,'payload':response,'accounting':accounting(self.proxy,row)}
                except RateQueueExpired:
                    # No reservation or provider call exists. Renew only the
                    # admission queue, never an inference or SDK request.
                    with self.proxy.lock:
                        assert not any(r.get('rpc_slot')==rpc_slot for r in self.proxy.ledger.export())
                    if time.monotonic()-admission_began<3600 and not self.proxy.infrastructure_stopped and not self.proxy.budget_stopped:
                        continue
                    envelope={'status':502,'payload':{'error':{'code':'pre_dispatch_admission_deadline'}},'accounting':None}
                except BudgetExhausted:
                    with self.proxy.lock:active=bool(self.proxy.active_reservations)
                    if active:
                        # Wait for exact in-flight settlement. No provider retry
                        # occurs because reserve() rejected before dispatch.
                        time.sleep(.5);continue
                    envelope={'status':429,'payload':{'error':{'code':'hard_token_budget_exhausted'}}}
                except ValueError:
                    with self.proxy.lock:
                        row=next((r for r in self.proxy.ledger.export() if r.get('rpc_slot')==rpc_slot),None)
                    envelope=({'status':502,'payload':{'error':{'code':'reservation_or_usage_invariant_violation'}},
                               'accounting':accounting(self.proxy,row)} if row else
                              {'status':400,'payload':{'error':{'code':'proxy_policy_rejected'}}})
                except Exception as error:
                    with self.proxy.lock:
                        row=next((r for r in self.proxy.ledger.export() if r.get('rpc_slot')==rpc_slot),None)
                    envelope={'status':502,'payload':{'error':{'code':type(error).__name__}},
                              'accounting':accounting(self.proxy,row) if row else None}
        data=json.dumps(envelope).encode();tmp=cached.with_suffix('.tmp');tmp.write_bytes(data);tmp.replace(cached)
        transport(lambda:store.put_object(dest,data));return envelope['status']

    def advance(self,slot):
        self.completed.add(int(slot))
        while self.cursor+1 in self.completed:self.cursor+=1


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--timeout',type=int,default=6*86400);args=parser.parse_args()
    plan=json.loads(args.plan.read_text());assert plan['stage']=='1B' and plan['stage1c_authorized'] is False
    assert plan.get('mode')!='exact_response_replay_selftest','Replay diagnostics must never start a model coordinator'
    assert [p['seed'] for p in plan['seeds']]==[42,43,44] and len({p['name'] for p in plan['seeds']})==3
    assert all(p['hard_token_budget']==80000000 for p in plan['seeds'])
    root=Path(plan.get('coordinator_root',args.plan.parent/'coordinator'))
    assert root.resolve().is_relative_to(Path('work/stage1b').resolve()) and root.name=='coordinator'
    root.mkdir(exist_ok=True)
    lock=(root/'coordinator.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if (root/'final.json').exists():
        (root/'final.json').rename(root/('final-before-'+str(time.time_ns())+'.json'))
    (root/'pid').write_text(str(__import__('os').getpid()))
    api=load_api();gate=RateGate(plan['rate_limits'],allow_serialized_oversized=plan.get('serialize_oversized_traffic_bounds',False)) if plan.get('rate_limits') else None
    services=[SeedService(p,root/p['name'],api,gate) for p in plan['seeds']]
    if gate:
        closed={}
        for service in services:
            for line in service.proxy.audit.read_text().splitlines() if service.proxy.audit.exists() else []:
                event=json.loads(line)
                if event.get('event')=='unknown_or_failed' and event['request_id'] in service.proxy.retained_pending_ids:
                    assert closed_response_failure(event);closed[event['request_id']]=event
        gate.recover([row for service in services for row in service.proxy.ledger.export()],closed)
    store=bucket();active={};stats={'processed_rpc_slots':0,'provider_errors':0,'budget_rejections':0}
    deadline=time.monotonic()+args.timeout
    print(json.dumps({'stage':'1B','status':'ready','pid':__import__('os').getpid(),
                      'seeds':[s.plan['seed'] for s in services],'global_max_concurrency':32}),flush=True)
    with ThreadPoolExecutor(max_workers=32) as pool:
        while time.monotonic()<deadline:
            for identity,(service,key,future) in list(active.items()):
                if future.done():
                    try:status=future.result()
                    except Exception as error:
                        print(json.dumps({'event':'rpc_delivery_deferred','seed':service.plan['seed'],
                            'error_type':type(error).__name__}),flush=True)
                    else:
                        stats['processed_rpc_slots']+=1;stats['provider_errors']+=status==502;stats['budget_rejections']+=status==429
                        service.advance(key.rsplit('/',1)[-1][:-5])
                    del active[identity]
            (root/'stats.json').write_text(json.dumps(stats,indent=2))
            worker_keys=plan.get('worker_status_keys',[plan['status_key']])
            terminal=[]
            for status_key in worker_keys:
                if transport(lambda k=status_key:store.object_exists(k)):
                    status=json.loads(transport(lambda k=status_key:store.get_object(k).read()))
                    terminal.append(bool(status.get('terminal')))
                else:terminal.append(False)
            if all(terminal):break
            queues=[]
            for service in services:
                marker=service.prefix+f'requests/{service.cursor:05d}.json' if service.cursor>=0 else ''
                objects=transport(lambda s=service,m=marker:list(oss2.ObjectIterator(store,prefix=s.prefix+'requests/',marker=m)))
                queues.append([o.key for o in objects if o.key.endswith('.json') and
                    re.fullmatch(r'\d{5}\.json',o.key.rsplit('/',1)[-1]) and
                    int(o.key.rsplit('/',1)[-1][:-5]) not in service.completed and
                    (service.plan['name'],o.key) not in active])
            for group in itertools.zip_longest(*queues):
                for service,key in zip(services,group):
                    if key is None or len(active)>=32:continue
                    identity=(service.plan['name'],key)
                    active[identity]=(service,key,pool.submit(service.handle,key))
                if len(active)>=32:break
            time.sleep(1)
        else:raise TimeoutError('Coordinator operational lifetime reached; preserve these exact ledgers on resume')
    # All provider threads have drained before declaring a final accounting view.
    summary={}
    for service in services:
        rows=service.proxy.ledger.export()
        summary[service.plan['name']]={'requests':len(rows),'settled':sum(r['state']=='settled' for r in rows),
            'unknown':sum(r['state']!='settled' for r in rows),'charged_upper':sum(r['used'] if r['state']=='settled' else r['reserved'] for r in rows)}
    (root/'final.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps({'status':'worker_terminal_all_provider_threads_drained','seeds':summary}),flush=True)


if __name__=='__main__':main()
