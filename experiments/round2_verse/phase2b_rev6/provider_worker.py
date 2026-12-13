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
from .model_policy import ExecutorLadder,resolve_catalog,coach_reuse_decision,CORE_FILES,E1_ALIAS,E2_ALIAS,OPTIONALS,family


def main():
    if sys.platform!='linux' or os.geteuid()!=0:raise RuntimeError('Trusted Nebula CPU host only')
    root=Path.cwd();out=root/'output';out.mkdir();out.chmod(0o777)
    private=json.loads((root/'private-probes.json').read_text());manifest=json.loads((root/'source-manifest.json').read_text())
    assert private['mode']=='phase2b_rev6_provider_probes' and private['stage']=='2B-1' and private['model_calls_allowed'] is True
    for name,sha in manifest['files'].items():
        if hashlib.sha256((root/name).read_bytes()).hexdigest()!=sha:raise PermissionError('Execution source changed')
    approval={'config_path':root/'phase2b_rev6/config.json','gate_files':{'2B-0':root/'gates/2B-0.json'},'expected_gate_hashes':private['expected_gate_hashes']}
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
            e=budget.export();value.update(model_api_calls=len(e['events']),api_tokens=e['confirmed_tokens'],charged_tokens=e['confirmed_plus_retained_reservations'],unknown_requests=e['unknown_requests'],rev6_model_api_calls=len(e['events'])-state.get('historical_model_calls',0),rev6_api_tokens=e['confirmed_tokens']-state.get('historical_confirmed_tokens',0))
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
        from .native_streaming import collect_sse
        from .codec_core import NoRedirect
        base_url=private['base_url'].rstrip('/');transport=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect)
        from .task_cache import restore_members
        carry=private['prior_ledger'];member=carry['member']
        wanted={carry['member']:{'sha256':carry['member_sha256'],'bytes':carry['member_bytes']},**carry['coach_members']}
        recovered=restore_members(carry['archive_get'],carry,wanted)
        ledger_path=out/'production-ledger.sqlite';ledger_path.write_bytes(recovered[member]);ledger_path.chmod(0o600)
        budget=Phase2BBudget(ledger_path,simulation_only=False)
        inherited=budget.export();prior_ids={e['request_id'] for e in inherited['events']}
        assert len(prior_ids)==carry['expected_prior_calls']==516 and inherited['confirmed_tokens']==carry['expected_prior_tokens']==1096331 and inherited['unknown_requests']==0 and inherited['stopped'] is False
        original_rows=budget.db.execute('SELECT * FROM events ORDER BY rowid').fetchall()
        original_rows_sha=hashlib.sha256(json.dumps(original_rows,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()
        state.update(historical_model_calls=516,historical_confirmed_tokens=1096331,budget_reset=False)
        (out/'ledger_carry_receipt.json').write_text(json.dumps({'source_archive_sha256':carry['sha256'],'ledger_member_sha256':carry['member_sha256'],'prior_calls':516,'prior_confirmed_tokens':1096331,'prior_unknown_requests':0,'historical_event_rows_sha256':original_rows_sha,'persisted_budget_policy_unchanged':True,'budget_reset':False},indent=2)+'\n')
        identity_pins={};identity_lock=threading.RLock()
        def allowed_identity(requested,returned):
            if not isinstance(returned,str) or not returned:return False
            if requested==E1_ALIAS:return family('E1',returned)
            if requested==E2_ALIAS:return family('E2',returned)
            if requested=='deepseek-v4-pro':return bool(__import__('re').fullmatch(r'deepseek-v4-pro(?:-\d{4}-\d{2}-\d{2}|-\d{4})?',returned))
            if requested=='MiniMax-M2.5':return returned.lower()=='minimax-m2.5'
            return returned==requested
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
                    with identity_lock:
                        actual=result.get('model');pin=identity_pins.get(body['model'])
                        if allowed_identity(body['model'],actual) and pin is None:identity_pins[body['model']]=actual;pin=actual
                        record['model_identity_mismatch']=not allowed_identity(body['model'],actual) or actual!=pin
                        record['pinned_response_model_id']=pin
                    return result
                except BaseException as error:
                    record.update(error_type=type(error).__name__,HTTP_status=getattr(error,'code',None),stream_transport=getattr(error,'transport',None))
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
            ids=[];(out/'model_catalog.json').write_text(json.dumps({'catalog_unavailable':True,'error_type':type(error).__name__,'HTTP_status':getattr(error,'code',None),'E1_E2_resolution':'unavailable_without_verified_catalog; optional exact registered IDs remain bounded diagnostics'})+'\n')
        resolved=resolve_catalog(ids)
        catalog_sha=hashlib.sha256(json.dumps(sorted(set(ids)),ensure_ascii=True).encode()).hexdigest()
        (out/'executor_catalog_resolution.json').write_text(json.dumps({'catalog_requests':1,'catalog_snapshot_sha256':catalog_sha,'resolved':resolved,'registered_order':['E1','E2'],'no_unregistered_substitution':True},indent=2)+'\n')
        evidence_raw=(root/'phase2b_rev6/official_probe_limits.json').read_bytes();bounds=json.loads(evidence_raw)['probe_bounds'];evidence_sha=hashlib.sha256(evidence_raw).hexdigest()
        bounds={m:{**v,'official_limit_evidence_sha256':evidence_sha} for m,v in bounds.items()}
        from remote_tests import offline
        engine=json.loads((root/'engine-config.json').read_text());code=out/'probe-code';code.mkdir()
        for name in ['frontend_bridge.py','phase2b_rev6/__init__.py','phase2b_rev6/codec.py','phase2b_rev6/codec_core.py','phase2b_rev6/pid_isolation.py','phase2b_rev6/probe_actor.py']:
            p=code/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/name,p)
        results=[]
        def run_model(model,role,mandatory,candidate):
            state.update(status='probing',model=model);status()
            folder=out/('model-'+str(len(results)));folder.mkdir();inputs=folder/'input';output=folder/'result';sock=folder/'broker'
            for p in (inputs,output,sock):p.mkdir();p.chmod(0o755)
            os.chown(output,engine['container_host_uid'],engine['container_host_gid'])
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
            count=config['probe_suite']['primary_dialogs' if mandatory else 'candidate_dialogs']
            channels={'boundary':{'max_requests':3}}
            channels.update({'dialog-'+str(i):{'max_requests':6} for i in range(count)})
            if mandatory:channels['stress']={'max_requests':12}
            role_servers=[]
            try:
                for channel,details in channels.items():
                    cap=broker.issue(role,details['max_requests']);details['capability']=cap
                    server,broker_thread=start_role_server(sock/(channel+'.sock'),tracked,cap,lambda *a:(_ for _ in ()).throw(PermissionError('No task tools in synthetic probes')))
                    role_servers.append((server,broker_thread,sock/(channel+'.sock')))
                probe={'model':model,'role':role,'dialog_count':count,'dialog_concurrency':5 if mandatory else 1,
                      'standard_turns':6,'stress_turns':12 if mandatory else 0,'host_pid_namespace':os.readlink('/proc/self/ns/pid'),'channels':channels}
                (inputs/'probe.json').write_text(json.dumps(probe))
                (folder/'probe_plan.json').write_text(json.dumps({**probe,'channels':{k:{'max_requests':v['max_requests']} for k,v in channels.items()}},indent=2)+'\n')
                try:
                    cp=offline(['-m','phase2b_rev6.probe_actor'],[(code,'/code','ro'),(inputs,'/input','ro'),(output,'/output','rw'),(sock,'/broker','ro')],
                        env=['PYTHONPATH=/code','VERSE_ROLE='+role,'VERSE_BROKER_CAPABILITY='+channels['boundary']['capability']],timeout=3*3600)
                except (TimeoutError,subprocess.TimeoutExpired) as error:
                    from types import SimpleNamespace
                    cp=SimpleNamespace(returncode=1,stdout='',stderr='Optional model bounded timeout; quarantined without retry: '+type(error).__name__)
                (folder/'stdout.log').write_text(cp.stdout);(folder/'stderr.log').write_text(cp.stderr)
            finally:
                # Only independent, short-lived UDS capabilities were present in
                # this actor input; omit them from evidence and retain the exact
                # nonsecret plan, source and all provider response records.
                (inputs/'probe.json').unlink(missing_ok=True)
                for server,broker_thread,path in role_servers:
                    server.shutdown();server.server_close();broker_thread.join();path.unlink(missing_ok=True)
                tracked.stop_and_drain()
            summary=json.loads((output/'probe_summary.json').read_text()) if (output/'probe_summary.json').exists() else {'passed':False,'reason':'probe container failed before report','closed_loop_rate':None}
            events=[r for r in budget.export()['events'] if r['model']==model and r['request_id'] not in prior_ids]
            unknown=sum(r['state'] in ('unknown','pending') for r in events)
            identity_fault=any(json.loads(p.read_text()).get('model_identity_mismatch') for p in rawdir.glob('*.json') if json.loads(p.read_text())['model']==model)
            result={'model':model,'candidate':candidate,'role':role,'mandatory':mandatory,'folder':folder.name,
                'closed_loop_rate':summary.get('closed_loop_rate'),'planned_dialogs':count,'attempted_dialogs':summary.get('attempted_dialogs'),
                'dialogs_completed':sum(d['passed'] for d in summary.get('dialogs',[])),
                'all_standard_dialogs_reached_own_terminal_state':summary.get('all_standard_dialogs_reached_own_terminal_state'),
                'censored_by_other_dialog':summary.get('standard_dialogs_censored_by_other_dialog'),
                'uncensored_measurement_complete':summary.get('uncensored_measurement_complete'),
                'budget_guard_blocked_requests':summary.get('budget_guard_blocked_requests'),
                'single_step_decode_valid_rate':summary.get('single_step_decode_valid_rate'),
                'long_stress_passed':summary.get('stress_dialog',{}).get('passed') if summary.get('stress_dialog') else None,
                'unknown_requests':unknown,'model_identity_mismatch':identity_fault,'response_model_id':identity_pins.get(model),
                'automatic_retries':summary.get('automatic_retries'),'fallbacks':summary.get('fallbacks'),
                'calls':len(events),'confirmed_tokens':sum(e['used'] or 0 for e in events),'boundary_summary':summary.get('boundaries',[]),
                'formal_evolution':'fail_closed_pending_human_review' if not mandatory else 'registered_Qwen_only',
                'native_limit_evidence_sha256':evidence_sha}
            result['passed']=bool(cp.returncode==0 and summary['passed'] and (summary.get('closed_loop_rate') or 0)>=.95 and result['dialogs_completed']>=(19 if mandatory else 10) and result['attempted_dialogs']==count and result['all_standard_dialogs_reached_own_terminal_state'] is True and result['censored_by_other_dialog']==0 and result['uncensored_measurement_complete'] is True and (not mandatory or result['long_stress_passed'] is True) and unknown==0 and not identity_fault and result['automatic_retries']==result['fallbacks']==0)
            result['status']='passed' if result['passed'] else 'failed'
            return result
        ladder=ExecutorLadder(resolved);diagnostics=[];coach=None
        decision=json.loads((root/'phase2b_rev6/coach_carry_decision.json').read_text())
        current={name:hashlib.sha256((root/'phase2b_rev6'/name).read_bytes()).hexdigest() for name in CORE_FILES}
        assert current==decision['current_core_sha256']
        old_aggregate=json.loads(recovered['output/provider_probes.private.json']);old_coach=json.loads(recovered['output/model-0/result/probe_summary.json'])
        prior_verified=bool(carry['sha256']=='d91ad3ddffc58abcf1ef9f7558bf92354551ab4efbb29b88817141719aaca5cc' and old_aggregate['models'][0]['model']=='qwen4-max' and old_aggregate['models'][0]['passed'] and sum(d['passed'] for d in old_coach['dialogs'])==20 and old_coach['stress_dialog']['passed'] and all(b['passed'] for b in old_coach['boundaries']))
        carry_decision=coach_reuse_decision(decision['expected_core_sha256'],current,prior_verified)
        (out/'coach_carry_receipt.json').write_text(json.dumps({**carry_decision,'source_archive_sha256':carry['sha256'],'historical_coach_result_not_counted_as_new_calls':True},indent=2)+'\n')
        if carry_decision['coach_result_carried']:
            coach={**old_aggregate['models'][0],'candidate':'coach','folder':None,'status':'carried_from_Rev5','passed':True,'calls':0,'confirmed_tokens':0,'result_carried':True,'dialogs_completed':20,'attempted_dialogs':20,'long_stress_passed':True,'unknown_requests':0,'response_model_id':'qwen4-max','all_standard_dialogs_reached_own_terminal_state':old_coach['all_standard_dialogs_reached_own_terminal_state'],'uncensored_measurement_complete':old_coach['uncensored_measurement_complete'],'budget_guard_blocked_requests':old_coach['budget_guard_blocked_requests'],'automatic_retries':old_coach['automatic_retries'],'fallbacks':old_coach['fallbacks']}
        else:coach=run_model('qwen4-max','optimizer',True,'coach')
        results.append(coach)
        def aggregate():
            value={'models':results,'primary_gate_passed':ladder.can_enter_stage2(coach['passed'],diagnostics),'solver_lock':ladder.locked,'registered_order':['E1','E2'],'catalog_snapshot_sha256':catalog_sha,'resolved_candidates':resolved,'optional_diagnostics_completed':list(diagnostics),'coach_carry_decision':carry_decision}
            (out/'provider_probes.private.json').write_text(json.dumps(value,indent=2)+'\n')
            return value
        aggregate()
        while ladder.next_candidate() is not None:
            candidate,model=ladder.next_candidate()
            if model is None:result={'candidate':candidate,'model':None,'declared_target':E1_ALIAS if candidate=='E1' else E2_ALIAS,'mandatory':True,'status':'unavailable_in_catalog','passed':False,'calls':0,'folder':None}
            else:result=run_model(model,'executor',True,candidate)
            results.append(result);ladder.record(candidate,result);aggregate()
        if ladder.locked and ladder.locked['candidate']=='E1':
            results.append({'candidate':'E2','model':resolved.get('E2'),'declared_target':E2_ALIAS,'mandatory':False,'status':'skipped_E1_locked','passed':False,'calls':0,'folder':None});aggregate()
        assert ladder.diagnostics_allowed()
        for declared in OPTIONALS:
            model=declared
            if declared=='deepseek-v4-pro' and declared not in ids:
                snapshots=[x for x in ids if __import__('re').fullmatch(r'deepseek-v4-pro(?:-\d{4}-\d{2}-\d{2}|-\d{4})',x)]
                if len(snapshots)==1:model=snapshots[0]
            if model not in bounds:bounds[model]=bounds[declared]
            result=run_model(model,'executor',False,'optional:'+declared);result['declared_target']=declared
            results.append(result);diagnostics.append(declared);aggregate()
        final=aggregate()
        if ladder.locked:(out/'solver_lock.json').write_text(json.dumps(ladder.locked,indent=2)+'\n')
        state['primary_gate_passed']=final['primary_gate_passed'];state['locked_executor']=ladder.locked['model'] if ladder.locked else None
        exit_code=0 if final['primary_gate_passed'] else 1
        if exit_code:state.update(stop_loss=True,no_automatic_rerun=True,error_type='PrimaryExecutorGateFailed',error_message='No fully passed coach and registered E1/E2 lock; bounded cross-family diagnostics completed; stop before 2B-2')
    except BaseException as error:
        state.update(status='failed',error_type=type(error).__name__,error_message=str(error)[:220],stop_loss=True,no_automatic_rerun=True)
    finally:
        done.set();thread.join(timeout=20)
        if budget is not None:
            if 'original_rows' in locals():
                now=budget.db.execute('SELECT * FROM events ORDER BY rowid LIMIT 516').fetchall();assert now==original_rows,'Historical event rows changed'
                (out/'historical_ledger_rows_unchanged.json').write_text(json.dumps({'prior_rows':516,'prior_tokens':1096331,'historical_rows_sha256':original_rows_sha,'historical_rows_unchanged':True})+'\n')
            ledger_export=budget.export();(out/'ledger_export.json').write_text(json.dumps(ledger_export,indent=2)+'\n')
            state.update(model_api_calls=len(ledger_export['events']),api_tokens=ledger_export['confirmed_tokens'],charged_tokens=ledger_export['confirmed_plus_retained_reservations'],unknown_requests=ledger_export['unknown_requests'],rev6_model_api_calls=len(ledger_export['events'])-state.get('historical_model_calls',0),rev6_api_tokens=ledger_export['confirmed_tokens']-state.get('historical_confirmed_tokens',0))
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
