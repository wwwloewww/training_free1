"""Unified text-only Bailian gateway; server-owned role and durable hard budget."""
from datetime import datetime, timezone
import hashlib
import http.server
import json
import os
import re
from pathlib import Path
import subprocess
import threading
import time
import urllib.error
import urllib.request
from infra.proxy.ledger import BudgetExhausted, Ledger
from infra.proxy.streaming import collect_sse, StreamWallTimeout, IncompleteStream
from infra.proxy.request_bounds import request_bound
from infra.proxy.rate_gate import RateWaitCancelled
from infra.proxy.recovery_policy import closed_response_failure

ROLES = {'coach_meta', 'solver_task', 'grader_eval'}
MODELS = {'qwen4-max','qwen3.6-plus','qwen3.6-plus-2026-04-02','glm-5',
          'deepseek-v4-pro','MiniMax-M2.5'}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def load_api():
    config = json.loads(Path(os.environ['BAILIAN_CONFIG']).read_text())
    key = os.environ.get('DASHSCOPE_API_KEY')
    if not key:
        c = config['credential']
        p = subprocess.run(['/usr/bin/security','find-generic-password','-s',c['service'],
                            '-a',c['account'],'-w'],capture_output=True,text=True,timeout=20)
        if p.returncode:
            raise RuntimeError('Bailian credential unavailable')
        key = p.stdout.strip()
    return config['base_url'].rstrip('/'), key


class Proxy:
    def __init__(self, base_url, key, model_map=None, root=None, model_policy=None,
                 budget=49000000, stage='1A',rate_gate=None,retained_pending_ids=None):
        if (stage,budget) not in (('1A',49000000),('1B',80000000)):
            raise ValueError('Unsupported stage budget')
        if stage=='1B' and (root is None or Path(root).resolve()==Path('work/probe').resolve()):
            raise ValueError('Stage1B requires a separate ledger directory')
        self.stage=stage
        self.rate_gate=rate_gate
        self.retained_pending_ids=set(retained_pending_ids or [])
        assert not self.retained_pending_ids or stage=='1B'
        self.base_url, self.key = base_url, key
        self.model_map = model_map or {m:m for m in MODELS}
        self.model_policy = model_policy or {}
        self.reservation_upper_bound = max(self.model_policy.get(m,{}).get('reservation_tokens',2000000)
                                           for m in self.model_map.values())
        if type(self.reservation_upper_bound) is not int or not 0 < self.reservation_upper_bound <= 2000000:
            raise ValueError('Invalid trusted reservation policy')
        self.lock = threading.RLock()
        self.local=threading.local()
        self.active_reservations = set()
        root = Path('work/probe') if root is None else Path(root)
        root.mkdir(parents=True, exist_ok=True)
        # This is the same persisted budget used by the initial real probes.
        self.ledger = Ledger(str(root/'ledger.sqlite'),budget,check_same_thread=False)
        self.audit = root / 'events.jsonl'
        self.response_journal=root/'response_journal'
        self.budget_stop_file=root/'budget_stopped.json'
        self.budget_stopped=stage=='1B' and self.budget_stop_file.exists()
        self.infrastructure_stopped=False
        if stage=='1B':
            self.response_journal.mkdir(exist_ok=True,mode=0o700)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
        known = set()
        if self.audit.exists():
            for line in self.audit.read_text().splitlines():
                event = json.loads(line)
                if event.get('event') in ('settled','recovered_settlement'):
                    known.add(event['request_id'])
        if stage=='1B':
            for record in self.ledger.export():
                cached=self.response_journal/(record['request_id']+'.json')
                if record['state']=='pending' and cached.exists():
                    value=json.loads(cached.read_text())
                    self.ledger.settle(record['request_id'],value['response']['usage'],value['details'])
            all_rows={r['request_id']:r for r in self.ledger.export()}
            failures={json.loads(line)['request_id']:json.loads(line) for line in self.audit.read_text().splitlines()
                      if json.loads(line).get('event')=='unknown_or_failed'} if self.audit.exists() else {}
            for ident in self.retained_pending_ids:
                assert ident in all_rows and closed_response_failure(failures[ident])
            self.infrastructure_stopped=any(r['state']=='pending' and r['request_id'] not in self.retained_pending_ids
                                            for r in all_rows.values())
        for record in self.ledger.export():
            if record['state'] == 'settled' and record['request_id'] not in known:
                self.append({'event':'recovered_settlement', **record})

    def append(self, record):
        payload = (json.dumps(record,ensure_ascii=False)+'\n').encode()
        fd = os.open(self.audit,os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
        try:
            view = memoryview(payload)
            while view:
                view = view[os.write(fd,view):]
            os.fsync(fd)
        finally:
            os.close(fd)

    def provider(self, body):
        started = time.monotonic()
        wall = self.model_policy.get(body['model'],{}).get('stream_wall_seconds',1200)
        body = {**body, 'stream': True, 'stream_options': {'include_usage': True}}
        headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json','Connection':'close'}
        if self.stage=='1B':headers['X-DashScope-Custom-Data']=self.local.request_id
        request = urllib.request.Request(self.base_url+'/chat/completions',
                  data=json.dumps(body).encode(), headers=headers)
        try:
            with self.opener.open(request,timeout=600) as response:
                value=collect_sse(response,max_seconds=wall,started=started)
                if self.stage=='1B':value['_provider_request_id']=response.headers.get('x-request-id')
                return value
        except IncompleteStream as error:
            # The context is already closed here. Preserve diagnostics only;
            # incomplete usage remains unknown and its full reservation stays.
            if self.stage=='1B':
                error.transport={**(getattr(error,'transport',None) or {}),'response_closed':True,
                    'upstream_http_status':getattr(response,'status',None),
                    'provider_request_id':response.headers.get('x-request-id')}
            raise

    def record_http_failure(self,error,rid):
        """Persist the response, never infer usage or erase its reservation."""
        value={'http_status':error.code,'provider_request_id':error.headers.get('x-request-id') if error.headers else None,
               'headers':{key:error.headers.get(key) for key in ('x-request-id','retry-after','content-type')
                          if error.headers and error.headers.get(key)},'usage':None}
        try:
            body=error.read(512*1024)
            value['body_sha256']=hashlib.sha256(body).hexdigest()
            def safe_text(text):
                return re.sub(r'sk-[A-Za-z0-9_-]+','[redacted key]',
                    re.sub(r'https?://\S+','[redacted URL]',str(text)))[:1024]
            try:
                parsed=json.loads(body)
                if isinstance(parsed,dict):
                    fields={key:parsed[key] for key in ('request_id','usage') if key in parsed}
                    source=parsed.get('error') or parsed
                    if isinstance(source,dict):fields['error']={key:safe_text(source[key]) for key in ('code','type','message') if key in source}
                    value['body']=fields
                else:value['body_kind']=type(parsed).__name__
            except (ValueError,UnicodeDecodeError):value['non_json_body_excerpt']=safe_text(body.decode(errors='replace'))
        except Exception as read_error:value['body_read_error']=type(read_error).__name__
        directory=self.response_journal.parent/'http_failures';directory.mkdir(exist_ok=True,mode=0o700)
        path=directory/(rid+'.json');temp=path.with_suffix('.tmp')
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as file:
            json.dump(value,file);file.flush();os.fsync(file.fileno())
        temp.replace(path)
        body=value.get('body') or {};error_data=(body.get('error') or body) if isinstance(body,dict) else {}
        return {'upstream_http_status':error.code,'provider_request_id':value['provider_request_id'],
                'upstream_error_code':error_data.get('code') if isinstance(error_data,dict) else None,
                'http_failure_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}

    def dispatch(self, body, role, run_id, seed=42, child=None, child_bound=None, requested_model=None,
                 context=None):
        if role not in ROLES or not isinstance(body,dict):
            raise ValueError('Invalid role/request')
        incoming_sha256 = hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()
        allowed = {'model','messages','max_tokens','max_completion_tokens','temperature','stream','n','enable_thinking'}
        if set(body)-allowed or body.get('stream',False) or body.get('n',1) != 1:
            raise ValueError('Unsupported or network-enabled API field')
        if not isinstance(body.get('messages'),list) or not 1 <= len(body['messages']) <= 128:
            raise ValueError('Invalid message count')
        messages = []
        duplicate_text_fields = 0
        for msg in body['messages']:
            if 'text' in msg:
                # Untouched upstream conversion preserves a redundant text key.
                # Accept only exact duplicates; never resolve conflicting text.
                if not isinstance(msg.get('text'),str) or msg.get('content') != msg['text']:
                    raise ValueError('Conflicting legacy text/content')
                msg = {k:v for k,v in msg.items() if k != 'text'}
                duplicate_text_fields += 1
            if set(msg)-{'role','content','name'} or not isinstance(msg.get('content'),str):
                raise ValueError('Only plain-text messages are allowed')
            if msg.get('role') not in ('system','user','assistant','tool'):
                raise ValueError('Invalid message role')
            messages.append(msg)
        body = {**body,'messages':messages}
        original_model = body['model']
        mapped = self.model_map.get(original_model)
        if mapped not in MODELS:
            raise ValueError('Unmapped model')
        policy = self.model_policy.get(mapped, {})
        reserved_bound = policy.get('reservation_tokens',2000000)
        if type(reserved_bound) is not int or not 0 < reserved_bound <= 2000000:
            raise ValueError('Invalid trusted request bound')
        if 'enable_thinking' in policy:
            if 'enable_thinking' in body and body['enable_thinking'] != policy['enable_thinking']:
                raise ValueError('Thinking mode differs from frozen model policy')
            body = {**body, 'enable_thinking': policy['enable_thinking']}
        if 'max_tokens' in body and 'max_completion_tokens' in body:
            raise ValueError('Ambiguous output limit')
        output_limit = body.get('max_tokens',body.get('max_completion_tokens',16384))
        if type(output_limit) is not int or not 0 < output_limit <= 16384:
            raise ValueError('Output limit outside frozen protocol')
        if 'max_tokens' not in body and 'max_completion_tokens' not in body:
            body = {**body, 'max_tokens':output_limit}
        if len(json.dumps(body).encode()) > (8000000 if self.stage=='1B' else 2000000):
            raise ValueError('Request too large')
        requested_temperature=body.get('temperature')
        if 'temperature' in policy:
            body={**body,'temperature':policy['temperature']}
        reserved_bound=request_bound(body,mapped,policy)
        if type(reserved_bound) is not int or not 0<reserved_bound<=2000000:
            raise ValueError('Invalid dynamic reservation')
        meta = {'timestamp_utc':datetime.now(timezone.utc).isoformat(), 'run_id':run_id,
                'stage':self.stage,'seed':seed,'role':role,'original_model':requested_model or original_model,
                'routing_alias':original_model,
                'mapped_model':mapped,'request_sha256':incoming_sha256,
                'thinking_enabled':body.get('enable_thinking', policy.get('thinking_enabled')),
                'thinking_policy':policy.get('description', 'caller_explicit' if 'enable_thinking' in body else 'legacy_provider_default_unknown'),
                'upstream_read_timeout_seconds':600,
                'upstream_stream_wall_seconds':policy.get('stream_wall_seconds',1200),
                'reservation_bound_tokens':reserved_bound,
                'reservation_bound_basis':policy.get('reservation_basis','legacy_conservative_context_bound'),
                'duplicate_legacy_text_fields_removed':duplicate_text_fields,
                'normalized_request_sha256':hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()}
        if 'temperature' in policy:
            meta.update(temperature=body['temperature'],requested_temperature=requested_temperature)
        if context is not None:
            if set(context)-{'generation_id','split','question_id','rpc_slot','replacement_of'}:
                raise ValueError('Invalid trusted context')
            meta.update(context)
        permit=None;rate_finished=False
        if self.rate_gate is not None:
            upper=request_bound(body,mapped,policy,apply_floor=False)
            meta['traffic_bound_tokens']=upper
            try:permit=self.rate_gate.acquire(mapped,upper,lambda:self.budget_stopped or self.infrastructure_stopped)
            except RateWaitCancelled:
                if self.budget_stopped:raise BudgetExhausted('hard_token_budget_exhausted') from None
                raise
        with self.lock:
            if self.stage=='1B' and self.budget_stopped:
                if permit:self.rate_gate.cancel(permit)
                raise BudgetExhausted('hard_token_budget_exhausted')
            if self.stage=='1B' and self.infrastructure_stopped:
                if permit:self.rate_gate.cancel(permit)
                raise RuntimeError('seed_infrastructure_stopped')
            replacement=meta.get('replacement_of')
            if replacement:
                prior_rows=self.ledger.export();original=next((r for r in prior_rows if r['request_id']==replacement),None)
                if original is None or original.get('replacement_of') or any(r.get('replacement_of')==replacement for r in prior_rows):
                    if permit:self.rate_gate.cancel(permit)
                    raise ValueError('A failed request permits one replacement, never a replacement chain')
            child_id = child.reserve(child_bound, meta) if child is not None else None
            try:rid = self.ledger.reserve(reserved_bound, meta)
            except BudgetExhausted:
                if permit:self.rate_gate.cancel(permit)
                if self.stage=='1B' and not self.active_reservations:
                    self.budget_stopped=True
                    self.budget_stop_file.write_text(json.dumps({'reason':'hard_token_budget_exhausted',
                        'next_request_bound':reserved_bound,'budget':self.ledger.budget}))
                raise
            self.append({'event':'reserved','request_id':rid,'reserved_tokens':reserved_bound,**meta})
            self.active_reservations.add(rid)
        started = time.monotonic()
        try:
            forwarded = {**body,'model':mapped}
            if 'max_completion_tokens' in forwarded:
                forwarded['max_tokens'] = forwarded.pop('max_completion_tokens')
            self.local.request_id=rid
            response = self.provider(forwarded)
            usage = response['usage']
            cached = usage.get('prompt_tokens_details',{}).get('cached_tokens')
            details = {'latency_ms':round((time.monotonic()-started)*1000),
                       'prompt_tokens':usage['prompt_tokens'],'output_tokens':usage['completion_tokens'],
                       'total_tokens':usage['total_tokens'],'cached_tokens':cached,
                       'noncached_equivalent_tokens':None if cached is None else usage['total_tokens']-cached,
                       'cache_field':None if cached is None else 'usage.prompt_tokens_details.cached_tokens',
                       'reasoning_tokens':usage.get('completion_tokens_details',{}).get('reasoning_tokens'),
                       'reasoning_tokens_field':'usage.completion_tokens_details.reasoning_tokens' if 'reasoning_tokens' in usage.get('completion_tokens_details',{}) else None,
                       'transport':response.get('_transport'),
                       'returned_model':response.get('model'),'finish_reason':response['choices'][0].get('finish_reason')}
            if self.stage=='1B':details['provider_request_id']=response.get('_provider_request_id') or response.get('id')
            if self.stage=='1B':
                path=self.response_journal/(rid+'.json')
                temp=path.with_suffix('.tmp')
                fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'w') as file:
                    json.dump({'response':response,'details':details},file)
                    file.flush();os.fsync(file.fileno())
                temp.replace(path)
            with self.lock:
                self.ledger.settle(rid,usage,details)
                if child is not None:
                    child.settle(child_id,usage,details)
                self.append({'event':'settled','request_id':rid,**meta,**details})
            if permit:
                self.rate_gate.finish(permit,usage['total_tokens']);rate_finished=True
            return response
        except BaseException as e:
            http_details={}
            with self.lock:
                failed_state=self.ledger.db.execute('SELECT state FROM events WHERE id=?',(rid,)).fetchone()[0]
                if self.stage=='1B' and failed_state!='settled' and isinstance(e,Exception):self.infrastructure_stopped=True
            if self.stage=='1B' and isinstance(e,urllib.error.HTTPError):
                try:http_details=self.record_http_failure(e,rid)
                except Exception as log_error:http_details={'http_failure_recording_error':type(log_error).__name__}
            if self.stage=='1B' and isinstance(e,IncompleteStream):
                transport=getattr(e,'transport',None) or {}
                http_details={'upstream_http_status':transport.get('upstream_http_status'),
                    'provider_request_id':transport.get('provider_request_id'),'upstream_error_code':transport.get('provider_error_code')}
            if permit and not rate_finished:self.rate_gate.finish(permit,terminal=isinstance(e,(urllib.error.HTTPError,IncompleteStream)))
            with self.lock:
                state = self.ledger.db.execute('SELECT state,used FROM events WHERE id=?',(rid,)).fetchone()
                if self.stage=='1B' and state[0]!='settled' and isinstance(e,Exception):
                    self.infrastructure_stopped=True
                self.append({'event':'unknown_or_failed','request_id':rid,'error_type':type(e).__name__,
                             'failure_category':'stream_total_deadline' if isinstance(e,StreamWallTimeout) else
                                'socket_inactivity_or_connect_timeout' if isinstance(e,TimeoutError) else 'other',
                             'partial_transport':getattr(e,'transport',None),
                             'latency_ms':round((time.monotonic()-started)*1000),
                             'reservation_retained':state[0] != 'settled','actual_tokens_charged':state[1],**meta,**http_details})
            raise
        finally:
            with self.lock:
                self.active_reservations.discard(rid)


def serve(proxy, role, run_id, child=None, child_bound=None, port=0):
    class Gateway(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_POST(self):
            try:
                if self.path != '/v1/chat/completions':
                    raise ValueError('Invalid route')
                length = int(self.headers.get('Content-Length','0'))
                if not 0 < length <= 2000000:
                    raise ValueError('Invalid request length')
                result = proxy.dispatch(json.loads(self.rfile.read(length)),role,run_id,
                                        child=child,child_bound=child_bound)
                status = 200
            except BudgetExhausted:
                status,result = 429,{'error':{'code':'hard_token_budget_exhausted','message':'No further request was dispatched'}}
            except urllib.error.HTTPError as e:
                status,result = 502,{'error':{'code':'upstream_http_error','status':e.code}}
            except Exception as e:
                status,result = 400,{'error':{'code':type(e).__name__}}
            data = json.dumps(result).encode()
            self.send_response(status)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(data)))
            self.end_headers()
            self.wfile.write(data)
    server = http.server.ThreadingHTTPServer(('127.0.0.1',port),Gateway)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--role',choices=sorted(ROLES),required=True)
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--model-map',type=Path,required=True)
    parser.add_argument('--port',type=int,default=8080)
    args = parser.parse_args()
    if not args.run_id.replace('-','').replace('_','').isalnum():
        raise ValueError('Invalid run ID')
    budget = int(os.environ['HARD_TOKEN_BUDGET'])
    if not 0 < budget <= 49000000:
        raise ValueError('Stage 1A run budget outside global budget')
    proxy = Proxy(*load_api(),model_map=json.loads(args.model_map.read_text())['aliases'])
    root = Path('work/proxy-runs') / args.run_id
    root.mkdir(parents=True,exist_ok=True)
    child = Ledger(str(root/'ledger.sqlite'),budget,check_same_thread=False)
    server = serve(proxy,args.role,args.run_id,child,2000000,args.port)
    print(json.dumps({'status':'listening','role':args.role,'run_id':args.run_id,
                      'bind':'127.0.0.1','port':server.server_port,'HARD_TOKEN_BUDGET':budget}),flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()


if __name__ == '__main__':
    main()
