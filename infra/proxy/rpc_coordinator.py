"""Local authoritative ledger/API service for bounded OSS request slots."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from pathlib import Path
import threading
import time
import urllib.error
import oss2
from infra.oss import bucket, PREFIX
from infra.proxy.ledger import BudgetExhausted
from infra.proxy.service import Proxy, load_api


def dispatch_capacity(proxy, maximum):
    """Leave room for every active request's full bound, including queued I/O."""
    with proxy.lock:
        spent = sum(row['used'] if row['state']=='settled' else row['reserved']
                    for row in proxy.ledger.export()
                    if row['state']=='settled' or row['request_id'] not in proxy.active_reservations)
        return min(maximum, max(0, (proxy.ledger.budget - spent) // proxy.reservation_upper_bound))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--timeout',type=int,default=7200)
    parser.add_argument('--max-concurrency',type=int,default=4)
    args = parser.parse_args()
    if not 1 <= args.max_concurrency <= 32:
        raise ValueError('Concurrency must be between one and thirty-two')
    plan = json.loads(args.plan.read_text())
    prefix = plan['rpc_prefix']
    if not prefix.startswith(PREFIX):
        raise ValueError('RPC prefix outside this project')
    store = bucket()
    proxy = Proxy(*load_api(),model_map=plan['aliases'],model_policy=plan.get('model_policy'))
    root = args.plan.parent / 'coordinator'
    root.mkdir(parents=True,exist_ok=True)
    (root/'pid').write_text(str(os.getpid()))
    (root/'claims').mkdir(exist_ok=True)
    (root/'responses').mkdir(exist_ok=True)
    def transport(fn):
        for attempt in range(3):
            try:
                return fn()
            except (oss2.exceptions.RequestError, oss2.exceptions.ServerError):
                if attempt == 2:
                    raise
                time.sleep(attempt + 1)
    transport(lambda: list(oss2.ObjectIterator(store,prefix=prefix+'requests/',max_keys=1)))
    transport(lambda: store.put_object(prefix+'coordinator-ready.json',json.dumps({'stage':'1A','ready':True}).encode()))
    completed = set()
    active = {}
    deadline = time.monotonic()+args.timeout
    stats = {'handled':0,'provider_errors':0,'budget_rejections':0}
    worker_local = threading.local()

    def handle(key):
        if not hasattr(worker_local, 'store'):
            worker_local.store = bucket()
        worker_store = worker_local.store
        slot = key.rsplit('/',1)[-1]
        if not re.fullmatch(r'\d{5}\.json',slot):
            raise ValueError('Invalid RPC slot name')
        dest = prefix+'responses/'+slot
        cached = root/'responses'/slot
        if cached.exists():
            data = cached.read_bytes()
            transport(lambda: worker_store.put_object(dest,data))
            return json.loads(data)['status']
        # A persisted response is authoritative; never redispatch its API call.
        if transport(lambda: worker_store.object_exists(dest)):
            return
        try:
            fd = os.open(root/'claims'/slot,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            os.close(fd)
        except FileExistsError:
            transport(lambda: worker_store.put_object(dest,json.dumps({'status':409,'payload':{'error':{'code':'uncertain_prior_dispatch'}}}).encode()))
            return 409
        payload = json.loads(transport(lambda: worker_store.get_object(key).read()))
        try:
            if (root/'dispatch_stop.json').exists():
                # Explicit operator/protocol stop, never misreported as budget
                # exhaustion. Completed cached responses above still replay.
                status,result = 400,{'error':{'code':'protocol_revision_stopped_before_dispatch'}}
            else:
                result = proxy.dispatch(payload['body'],payload['role'],payload['run_id'],payload.get('seed',42),
                                        requested_model=payload.get('requested_model'))
                status = 200
        except BudgetExhausted:
            status,result = 429,{'error':{'code':'hard_token_budget_exhausted'}}
        except urllib.error.HTTPError as e:
            status,result = 502,{'error':{'code':'upstream_http_error','status':e.code}}
        except ValueError:
            status,result = 400,{'error':{'code':'proxy_policy_rejected'}}
        except Exception as e:
            status,result = 502,{'error':{'code':type(e).__name__}}
        envelope = {'status':status,'payload':result}
        data = json.dumps(envelope).encode()
        temporary = cached.with_suffix('.tmp')
        temporary.write_bytes(data)
        temporary.replace(cached)
        transport(lambda: worker_store.put_object(dest,data))
        return status

    print(json.dumps({'status':'ready','pid':os.getpid(),'max_concurrency':args.max_concurrency}),flush=True)
    with ThreadPoolExecutor(max_workers=args.max_concurrency) as pool:
        while time.monotonic() < deadline:
            for key,future in list(active.items()):
                if future.done():
                    status = future.result()
                    stats['handled'] += 1
                    stats['provider_errors'] += status == 502
                    stats['budget_rejections'] += status == 429
                    completed.add(key)
                    del active[key]
                    (root/'stats.json').write_text(json.dumps(stats,indent=2))
            if transport(lambda: store.object_exists(plan['status_key'])):
                status = json.loads(transport(lambda: store.get_object(plan['status_key']).read()))
                if status.get('terminal'):
                    print(json.dumps({'status':'worker_terminal',**stats}),flush=True)
                    return
            objects = transport(lambda: list(oss2.ObjectIterator(store,prefix=prefix+'requests/')))
            capacity = dispatch_capacity(proxy, args.max_concurrency)
            # If no request is active and no reservation can fit, dispatch
            # exactly one to return the real hard-budget terminal response.
            if capacity == 0 and not active:
                capacity = 1
            for obj in objects:
                key = obj.key
                if key in completed or key in active or not key.endswith('.json'):
                    continue
                if len(active) >= capacity:
                    break
                active[key] = pool.submit(handle,key)
            time.sleep(1)
    raise TimeoutError('Bounded coordinator lifetime reached')


if __name__ == '__main__':
    main()
