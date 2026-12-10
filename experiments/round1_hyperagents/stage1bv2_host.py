"""Trusted Nebula-only Bailian coordinator; unchanged Proxy/RateGate billing rules.

No model credential is mounted in an actor, placed in an environment variable,
logged, or included in scientific output archives. All model calls occur here.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import http.server
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from infra.proxy.service import Proxy
from infra.proxy.ledger import BudgetExhausted
from infra.proxy.rate_gate import RateGate,RateQueueExpired


def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value));temp.chmod(0o600);temp.replace(path)


class Host:
    def __init__(self,root,config,api):
        assert __import__('sys').platform=='linux','No Mac experiment execution'
        self.root=Path(root);self.root.mkdir(mode=0o700);self.config=config
        self.capability=os.urandom(32).hex();self.capacity=threading.BoundedSemaphore(32)
        self.lock=threading.RLock();self.active=0;self.max_active=0;self.smoke_calls=0;self.claims={}
        gate=RateGate(config['rate_limits'],allow_serialized_oversized=config['serialize_oversized_traffic_bounds'])
        self.proxies={}
        for name,cfg in config['seeds'].items():
            self.proxies[name]=Proxy(*api,model_map=cfg['aliases'],root=self.root/name/'proxy',
                model_policy=cfg['model_policy'],budget=80000000,stage='1B',rate_gate=gate)
        # Separate smoke ledger. A fixed tiny body may reach the provider once only;
        # 300k reservation floor bounds its total liability to 300k, not 80M.
        cfg=next(iter(config['seeds'].values()))
        self.proxies['smoke']=Proxy(*api,model_map=cfg['aliases'],root=self.root/'smoke/proxy',
            model_policy=cfg['model_policy'],budget=80000000,stage='1B',rate_gate=gate)
        host=self
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                if self.path!='/rpc' or not hmac.compare_digest(self.headers.get('X-Host-Capability',''),host.capability):
                    self.send_error(403);return
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=8100000:self.send_error(400);return
                try:result=host.handle(json.loads(self.rfile.read(size)))
                except BaseException as error:
                    result={'status':502,'payload':{'error':{'code':type(error).__name__}}}
                data=json.dumps(result).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers()
                try:self.wfile.write(data)
                except (BrokenPipeError,ConnectionResetError):pass
        self.server=http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.server.daemon_threads=False
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    def handle(self,payload):
        name=payload['name'];cfg=self.config['seeds'].get(name);proxy=self.proxies[name]
        role=payload['role'];context=payload['context'];slot=payload['slot'];body=payload['body']
        assert type(slot) is int and 0<=slot<16384
        assert role in ('coach_meta','solver_task') and body.get('model')==('coach_qwen' if role=='coach_meta' else 'solver_qwen')
        assert set(context)<= {'generation_id','split','question_id'} and type(context['generation_id']) is int and 0<=context['generation_id']<=15
        if name=='smoke':
            assert role=='coach_meta' and payload['seed']==0 and payload['run_id'].startswith(self.config['run_id']+'-smoke-')
            assert body=={'model':'coach_qwen','messages':[{'role':'user','content':'Reply only OK.'}]}
        else:
            assert payload['seed']==cfg['seed'] and payload['run_id'].startswith(cfg['run_id']+'-')
        data=json.dumps(payload,sort_keys=True).encode();digest=hashlib.sha256(data).hexdigest();identity=(name,slot)
        cache=self.root/name/'responses'/f'{slot:05d}.json'
        with self.lock:
            if identity in self.claims:
                assert self.claims[identity]==digest
                return json.loads(cache.read_text()) if cache.exists() else {'status':409,'payload':{'error':{'code':'uncertain_prior_dispatch'}}}
            self.claims[identity]=digest
            if name=='smoke':
                assert self.smoke_calls==0;self.smoke_calls+=1
            write(self.root/name/'requests'/f'{slot:05d}.json',payload)
        with self.capacity:
            with self.lock:self.active+=1;self.max_active=max(self.max_active,self.active)
            try:
                began=time.monotonic();result=None;ctx={**context,'rpc_slot':name+':'+f'{slot:05d}'}
                while result is None:
                    try:
                        response=proxy.dispatch(body,role,payload['run_id'],payload['seed'],
                            requested_model=payload.get('requested_model'),context=ctx)
                        result={'status':200,'payload':response}
                    except RateQueueExpired:
                        with proxy.lock:assert not any(r.get('rpc_slot')==ctx['rpc_slot'] for r in proxy.ledger.export())
                        if time.monotonic()-began<3600 and not proxy.infrastructure_stopped and not proxy.budget_stopped:continue
                        result={'status':502,'payload':{'error':{'code':'pre_dispatch_admission_deadline'}}}
                    except BudgetExhausted:
                        with proxy.lock:active=bool(proxy.active_reservations)
                        if active:time.sleep(.5);continue
                        result={'status':429,'payload':{'error':{'code':'hard_token_budget_exhausted'}}}
                    except ValueError:result={'status':400,'payload':{'error':{'code':'proxy_policy_rejected'}}}
                    except Exception as error:result={'status':502,'payload':{'error':{'code':type(error).__name__}}}
                with proxy.lock:row=next((r for r in proxy.ledger.export() if r.get('rpc_slot')==ctx['rpc_slot']),None)
                if row:
                    result['accounting']={'request_id':row['request_id'],'state':row['state'],'reserved':row['reserved'],'usage':row.get('usage')}
                    if result['status']==400:result.update(status=502,payload={'error':{'code':'reservation_or_usage_invariant_violation'}})
                write(cache,result);return result
            finally:
                with self.lock:self.active-=1

    def summary(self):
        result={}
        for name,proxy in self.proxies.items():
            with proxy.lock:rows=proxy.ledger.export()
            result[name]={'requests':len(rows),'settled':sum(r['state']=='settled' for r in rows),
                'unknown':sum(r['state']!='settled' for r in rows),
                'confirmed':sum(r['used'] for r in rows if r['state']=='settled'),
                'unknown_reserved':sum(r['reserved'] for r in rows if r['state']!='settled'),
                'charged_upper':sum(r['used'] if r['state']=='settled' else r['reserved'] for r in rows)}
            assert result[name]['charged_upper']<= (300000 if name=='smoke' else 80000000)
        return {'seeds':result,'maximum_active_calls':self.max_active,'active':self.active,
                'stage1c_authorized':False,'verse_remote_api_authorized':False,'model_execution_host':'Nebula Linux'}

    def snapshot(self,destination):
        """Consistent SQLite backups plus append-only audit/journal prefixes."""
        import shutil
        destination=Path(destination);destination.mkdir()
        for name,proxy in self.proxies.items():
            target=destination/name;target.mkdir()
            with proxy.lock:
                db=sqlite3.connect(target/'ledger.sqlite');proxy.ledger.db.backup(db);db.close()
                if proxy.audit.exists():shutil.copyfile(proxy.audit,target/'events.jsonl')
                rows=proxy.ledger.export()
                (target/'ledger_export.json').write_text(json.dumps(rows))
                for p in proxy.response_journal.glob('*.json'):
                    if p.stem not in {r['request_id'] for r in rows}:continue
                    q=target/'response_journal'/p.name;q.parent.mkdir(exist_ok=True);shutil.copyfile(p,q)
                failures=proxy.response_journal.parent/'http_failures'
                if failures.exists():shutil.copytree(failures,target/'http_failures')
            for directory in ('requests','responses'):
                source=self.root/name/directory
                if source.exists():shutil.copytree(source,target/directory,ignore=shutil.ignore_patterns('*.tmp'))
        (destination/'host_summary.json').write_text(json.dumps(self.summary(),indent=2))

    def close(self):
        self.server.shutdown();self.server.server_close()
        assert not self.active
        write(self.root/'final.json',self.summary())
