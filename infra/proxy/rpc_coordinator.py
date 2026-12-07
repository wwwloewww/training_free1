"""Local authoritative ledger/API service for bounded OSS request slots."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from pathlib import Path
import time
import urllib.error
import oss2
from infra.oss import bucket, PREFIX
from infra.proxy.ledger import BudgetExhausted
from infra.proxy.service import Proxy, load_api


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--timeout',type=int,default=7200)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    prefix = plan['rpc_prefix']
    if not prefix.startswith(PREFIX):
        raise ValueError('RPC prefix outside this project')
    store = bucket()
    proxy = Proxy(*load_api(),model_map=plan['aliases'])
    root = args.plan.parent / 'coordinator'
    root.mkdir(parents=True,exist_ok=True)
    (root/'pid').write_text(str(os.getpid()))
    (root/'claims').mkdir(exist_ok=True)
    list(oss2.ObjectIterator(store,prefix=prefix+'requests/',max_keys=1))
    store.put_object(prefix+'coordinator-ready.json',json.dumps({'stage':'1A','ready':True}).encode())
    completed = set()
    active = {}
    deadline = time.monotonic()+args.timeout
    stats = {'handled':0,'provider_errors':0,'budget_rejections':0}

    def handle(key):
        slot = key.rsplit('/',1)[-1]
        if not re.fullmatch(r'\d{5}\.json',slot):
            raise ValueError('Invalid RPC slot name')
        dest = prefix+'responses/'+slot
        # A persisted response is authoritative; never redispatch its API call.
        if store.object_exists(dest):
            return
        try:
            fd = os.open(root/'claims'/slot,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            os.close(fd)
        except FileExistsError:
            store.put_object(dest,json.dumps({'status':409,'payload':{'error':{'code':'uncertain_prior_dispatch'}}}).encode())
            return 409
        payload = json.loads(store.get_object(key).read())
        try:
            result = proxy.dispatch(payload['body'],payload['role'],payload['run_id'],payload.get('seed',42),
                                    requested_model=payload.get('requested_model'))
            status = 200
        except BudgetExhausted:
            status,result = 429,{'error':{'code':'hard_token_budget_exhausted'}}
        except urllib.error.HTTPError as e:
            status,result = 502,{'error':{'code':'upstream_http_error','status':e.code}}
        except Exception as e:
            status,result = 502,{'error':{'code':type(e).__name__}}
        envelope = {'status':status,'payload':result}
        store.put_object(dest,json.dumps(envelope).encode())
        return status

    print(json.dumps({'status':'ready','pid':os.getpid(),'max_concurrency':8}),flush=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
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
            if store.object_exists(plan['status_key']):
                status = json.loads(store.get_object(plan['status_key']).read())
                if status.get('terminal'):
                    print(json.dumps({'status':'worker_terminal',**stats}),flush=True)
                    return
            for obj in oss2.ObjectIterator(store,prefix=prefix+'requests/'):
                key = obj.key
                if key in completed or key in active or not key.endswith('.json'):
                    continue
                if len(active) >= 8:
                    break
                active[key] = pool.submit(handle,key)
            time.sleep(1)
    raise TimeoutError('Bounded coordinator lifetime reached')


if __name__ == '__main__':
    main()
