"""Trusted Nebula synthetic probes, metered before transport; no key on disk."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from .budget import Phase2BBudget,BudgetStop
from .broker import Phase2BBroker
from .gate_policy import authorize_provider
from .credential_envelope import keypair,open_envelope
from .rpc import start_role_server


def main():
    if sys.platform!='linux' or os.geteuid()!=0:raise RuntimeError('Trusted Nebula CPU host only')
    root=Path.cwd();out=root/'output';out.mkdir();out.chmod(0o777)
    private=json.loads((root/'private-probes.json').read_text());manifest=json.loads((root/'source-manifest.json').read_text())
    assert private['mode']=='phase2b_rev3_provider_probes' and private['stage']=='2B-1' and private['model_calls_allowed'] is True
    for name,sha in manifest['files'].items():
        if hashlib.sha256((root/name).read_bytes()).hexdigest()!=sha:raise PermissionError('Execution source changed')
    approval={'config_path':root/'phase2b_rev3/config.json','gate_files':{'2B-0':root/'gates/2B-0.json'},'expected_gate_hashes':private['expected_gate_hashes']}
    config=authorize_provider(approval['config_path'],'2B-1',approval['gate_files'],approval['expected_gate_hashes'])
    # This validates the entire gate chain before credential generation/hand-off.
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));lock=threading.RLock();done=threading.Event()
    state={'mode':private['mode'],'phase':'2B-1','status':'preparing','model_api_calls':0,'api_tokens':0,'model_credentials_received':False,'started_unix':time.time()}
    budget=None;ledger_export=None;exit_code=1
    def put(url,data,ctype):
        with opener.open(urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':ctype}),timeout=180) as response:
            if response.status not in (200,201):raise RuntimeError('Evidence PUT failed')
    def status():
        with lock:value={**state,'heartbeat_unix':time.time()}
        if budget is not None:
            e=budget.export();value.update(model_api_calls=len(e['events']),api_tokens=e['confirmed_tokens'],charged_tokens=e['confirmed_plus_retained_reservations'],unknown_requests=e['unknown_requests'])
        put(private['status_put'],json.dumps(value).encode(),'application/json')
    def heartbeat():
        while not done.wait(15):
            try:status()
            except Exception:pass
    thread=threading.Thread(target=heartbeat,daemon=True);thread.start()
    try:
        snapshot=out/'reviewed-source-snapshot';snapshot.mkdir()
        for name in manifest['files']:
            p=snapshot/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,p)
        shutil.copyfile(root/'source-manifest.json',snapshot/'source-manifest.json')
        state.update(status='building_offline_environment');status()
        import subprocess
        with (out/'setup.log').open('w') as log:
            cp=subprocess.run([sys.executable,'setup_rootless.py'],stdout=log,stderr=log,timeout=1500)
        if cp.returncode:raise RuntimeError('Offline probe environment failed')
        private_key,public_key=keypair()
        state.update(status='awaiting_encrypted_credential',ephemeral_public_key=public_key.decode(),public_key_sha256=hashlib.sha256(public_key).hexdigest(),credential_nonce=private['credential_nonce']);status()
        deadline=time.monotonic()+1200
        while True:
            if time.monotonic()>deadline:raise TimeoutError('Credential handoff expired; no provider call')
            try:
                with opener.open(private['envelope_receipt_get'],timeout=30) as response:ack=json.load(response)
                with opener.open(private['envelope_get'],timeout=30) as response:raw=response.read()
                if hashlib.sha256(raw).hexdigest()!=ack['sha256'] or ack['CLI_full_byte_readback_verified'] is not True:raise PermissionError('Encrypted handoff was not independently CLI verified')
                key=open_envelope(json.loads(raw),private_key,public_key,private['run_id'],private['credential_nonce']);break
            except urllib.error.HTTPError as error:
                if error.code!=404:raise
                time.sleep(5)
        del private_key
        state.update(status='credential_received',model_credentials_received=True);status()
        from infra.proxy.streaming import collect_sse
        from .codec_core import NoRedirect
        base_url=private['base_url'].rstrip('/');transport=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
        budget=Phase2BBudget(out/'production-ledger.sqlite',simulation_only=False)
        rawdir=out/'provider-responses';rawdir.mkdir()
        def provider_factory(checked):
            if checked!=config:raise PermissionError('Provider policy changed')
            def provider(body):
                tag=uuid.uuid4().hex;started=time.monotonic();record={'model':body['model'],'request':body,'automatic_retries':0,'fallbacks':0}
                try:
                    data={**body,'stream':True,'stream_options':{'include_usage':True}}
                    request=urllib.request.Request(base_url+'/chat/completions',data=json.dumps(data).encode(),method='POST',headers={'Authorization':'Bearer '+key,'Content-Type':'application/json','Connection':'close'})
                    with transport.open(request,timeout=600) as response:result=collect_sse(response,max_seconds=3600,started=started)
                    record['response']=result
                    if body['model'] in ('qwen4-max','qwen3.6-plus-2026-04-02') and result.get('model')!=body['model']:
                        # Exact measured usage must still be settled by the broker;
                        # record the identity fault for the mandatory gate below.
                        record['model_identity_mismatch']=True
                    return result
                except BaseException as error:
                    record.update(error_type=type(error).__name__,HTTP_status=getattr(error,'code',None))
                    if isinstance(error,urllib.error.HTTPError):
                        record['request_id']=error.headers.get('x-request-id') or error.headers.get('x-dashscope-request-id')
                        try:
                            payload=json.loads(error.read());record['provider_error_code']=payload.get('code') or payload.get('error',{}).get('code')
                        except Exception:pass
                    raise
                finally:
                    record['latency_seconds']=time.monotonic()-started
                    text=json.dumps(record,ensure_ascii=False).replace(key,'[redacted credential]')
                    (rawdir/(tag+'.json')).write_text(text+'\n')
            return provider
        try:
            req=urllib.request.Request(base_url+'/models',headers={'Authorization':'Bearer '+key})
            with transport.open(req,timeout=60) as response:catalog=json.load(response)
            ids=[r['id'] for r in catalog.get('data',[]) if isinstance(r,dict) and isinstance(r.get('id'),str)]
            (out/'model_catalog.json').write_text(json.dumps({'ids':ids},indent=2)+'\n')
        except Exception as error:
            ids=[];(out/'model_catalog.json').write_text(json.dumps({'catalog_unavailable':True,'error_type':type(error).__name__,'HTTP_status':getattr(error,'code',None),'fallback':'Only originally authorized exact model IDs, no substitution'})+'\n')
        evidence_raw=(root/'phase2b_rev3/official_probe_limits.json').read_bytes();bounds=json.loads(evidence_raw)['probe_bounds'];evidence_sha=hashlib.sha256(evidence_raw).hexdigest()
        bounds={m:{**v,'official_limit_evidence_sha256':evidence_sha} for m,v in bounds.items()}
        from remote_tests import offline
        engine=json.loads((root/'engine-config.json').read_text());code=out/'probe-code';code.mkdir()
        for name in ['frontend_bridge.py','phase2b_rev3/__init__.py','phase2b_rev3/codec.py','phase2b_rev3/codec_core.py','phase2b_rev3/pid_isolation.py','phase2b_rev3/probe_actor.py']:
            p=code/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,p)
        results=[]
        for model,role,mandatory in [('qwen4-max','optimizer',True),('qwen3.6-plus-2026-04-02','executor',True),('deepseek-v4-pro','executor',False),('glm-5','executor',False),('MiniMax-M2.5','executor',False)]:
            state.update(status='probing',model=model);status()
            folder=out/('model-'+str(len(results)));folder.mkdir();inputs=folder/'input';output=folder/'result';sock=folder/'broker'
            for p in (inputs,output,sock):p.mkdir();p.chmod(0o755)
            os.chown(output,engine['container_host_uid'],engine['container_host_gid'])
            (inputs/'probe.json').write_text(json.dumps({'model':model,'role':role,'dialog_concurrency':5 if mandatory else 1,'host_pid_namespace':os.readlink('/proc/self/ns/pid')}))
            bindings={role:model};broker=Phase2BBroker(budget,'2B-1',config,provider_factory=provider_factory,approval=approval,bindings=bindings,probe_only=True,probe_bounds=bounds)
            class TrackedBroker:
                def __init__(self):self.condition=threading.Condition();self.active=0;self.stopped=False
                def role_for(self,capability):return broker.role_for(capability)
                def dispatch(self,capability,body):
                    with self.condition:
                        if self.stopped:raise BudgetStop('No new calls after probe stop')
                        self.active+=1
                    try:return broker.dispatch(capability,body)
                    finally:
                        with self.condition:self.active-=1;self.condition.notify_all()
                def stop_and_drain(self):
                    with self.condition:
                        self.stopped=True
                        if not self.condition.wait_for(lambda:self.active==0,timeout=4500):raise TimeoutError('In-flight request accounting did not drain')
            tracked=TrackedBroker()
            cap=broker.issue(role);server,broker_thread=start_role_server(sock/'role.sock',tracked,cap,lambda *a:(_ for _ in ()).throw(PermissionError('No task tools in synthetic probes')))
            try:
                cp=offline(['-m','phase2b_rev3.probe_actor'],[(code,'/code','ro'),(inputs,'/input','ro'),(output,'/output','rw'),(sock,'/broker','ro')],
                    env=['PYTHONPATH=/code','VERSE_ROLE='+role,'VERSE_BROKER_CAPABILITY='+cap],timeout=3*3600)
                (folder/'stdout.log').write_text(cp.stdout);(folder/'stderr.log').write_text(cp.stderr)
            finally:
                server.shutdown();server.server_close();broker_thread.join();tracked.stop_and_drain();(sock/'role.sock').unlink(missing_ok=True)
            summary=json.loads((output/'probe_summary.json').read_text()) if (output/'probe_summary.json').exists() else {'passed':False,'reason':'probe container failed before report','closed_loop_rate':None}
            events=[r for r in budget.export()['events'] if r['model']==model]
            unknown=sum(r['state'] in ('unknown','pending') for r in events)
            identity_fault=any(json.loads(p.read_text()).get('model_identity_mismatch') for p in rawdir.glob('*.json') if json.loads(p.read_text())['model']==model)
            result={'model':model,'mandatory':mandatory,'passed':bool(cp.returncode==0 and summary['passed'] and (summary.get('closed_loop_rate') or 0)>=0.95 and unknown==0 and not identity_fault),
                'closed_loop_rate':summary.get('closed_loop_rate'),'unknown_requests':unknown,'model_identity_mismatch':identity_fault,'calls':len(events),'boundary_summary':summary.get('boundaries',[]),
                'formal_evolution':'fail_closed_pending_human_review' if not mandatory else 'primary_only','native_limit_evidence_sha256':evidence_sha}
            results.append(result);(out/'provider_probes.private.json').write_text(json.dumps({'models':results,'primary_gate_passed':all(r['passed'] for r in results if r['mandatory'])},indent=2)+'\n')
            if mandatory and not result['passed']:raise RuntimeError('Mandatory Qwen probe failed: stop before all later models/stages')
        state['primary_gate_passed']=all(r['passed'] for r in results if r['mandatory']);exit_code=0
    except BaseException as error:
        state.update(status='failed',error_type=type(error).__name__,error_message=str(error)[:220],stop_loss=True,no_automatic_rerun=True)
    finally:
        done.set();thread.join(timeout=20)
        if budget is not None:
            ledger_export=budget.export();(out/'ledger_export.json').write_text(json.dumps(ledger_export,indent=2)+'\n')
            state.update(model_api_calls=len(ledger_export['events']),api_tokens=ledger_export['confirmed_tokens'],charged_tokens=ledger_export['confirmed_plus_retained_reservations'],unknown_requests=ledger_export['unknown_requests'])
            budget.db.execute('PRAGMA wal_checkpoint(TRUNCATE)');budget.db.close();budget=None
        if (root/'engine-namespace.json').exists():
            from engine_ns import stop
            stop(root)
        state.update(exit_code=exit_code,finished_unix=time.time(),status='completed' if exit_code==0 else 'failed')
        (out/'worker_summary.json').write_text(json.dumps(state,indent=2)+'\n')
        # Public handshake material is not a provider credential. Plaintext key
        # and ephemeral private key have never been written to any file.
        from evidence import pack
        payload,artifact=pack(out);put(private['results_put'],payload,'application/octet-stream');del payload
        state.update(artifact=artifact,terminal=True);status()
    return exit_code


if __name__=='__main__':raise SystemExit(main())
