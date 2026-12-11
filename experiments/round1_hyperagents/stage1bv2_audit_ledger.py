"""Static audit only: reads archived evidence, never imports evolved actors or calls models."""
from pathlib import Path
import os
os.chdir(Path(__file__).resolve().parents[2])
from pathlib import Path
import json,os,subprocess,hashlib,tarfile,sqlite3,collections,csv,io
r=Path('work/stage1b_v2/approved');plan=json.loads((r/'plan.json').read_text());term=json.loads((r/'terminal_status.json').read_text())
assert term['terminal'] is True
rec=term['coordinator_snapshot'];cfg=json.loads((r/'sanitized_runtime_config.json').read_text())
env={k:v for k,v in os.environ.items() if k.lower() not in ('https_proxy','http_proxy','all_proxy')}
def cp(key,sha,name):
 f=r/'readback'/name
 q=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+plan['bucket']+'/'+key,str(f),'-f','--retry-times','2','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,text=True,timeout=300)
 assert q.returncode==0 and hashlib.sha256(f.read_bytes()).hexdigest()==sha
 return f
ref=json.loads((r/'frozen_source_reference_recovery.json').read_text());f=cp(ref['key'],ref['sha256'],'final-ledger-source-ref.tar.gz');csv.field_size_limit(32*1024**2);ids={}
with tarfile.open(f,'r:gz') as t:
 for split in ('train','val'):
  n='output/data/paper_review/source_'+split+'.csv';raw=t.extractfile(n).read();assert hashlib.sha256(raw).hexdigest()==ref['member_manifest'][n]['sha256']
  ids[split]={x['question_id'] for x in csv.DictReader(io.StringIO(raw.decode(),newline=''))}
f.unlink();assert len(ids['train'])==len(ids['val'])==50 and not ids['train']&ids['val']
models={'coach_meta':'qwen4-max','solver_task':'qwen3.6-plus-2026-04-02'}
def body_description(v):
 body=v['body'];role=v['role'];mapped=models[role];policy=next(iter(cfg['seeds'].values()))['model_policy'][mapped]
 error=None;normalized=None;bound=None;dups=0
 if set(body)-{'model','messages','max_tokens','max_completion_tokens','temperature','stream','n','enable_thinking'} or body.get('stream',False) or body.get('n',1)!=1:error='unsupported_api_fields'
 elif not isinstance(body.get('messages'),list) or not 1<=len(body['messages'])<=128:error='frozen_proxy_message_count_limit_128'
 else:
  messages=[]
  for msg in body['messages']:
   if 'text' in msg:
    if not isinstance(msg['text'],str) or msg.get('content')!=msg['text']:error='conflicting_legacy_text_content';break
    msg={k:x for k,x in msg.items() if k!='text'};dups+=1
   if set(msg)-{'role','content','name'} or not isinstance(msg.get('content'),str) or msg.get('role') not in ('system','user','assistant','tool'):error='invalid_plain_text_message';break
   messages.append(msg)
  normalized={**body,'messages':messages}
  if error is None:
   if body.get('model')!=('coach_qwen' if role=='coach_meta' else 'solver_qwen'):error='unmapped_routing_alias'
   elif 'enable_thinking' in body and body['enable_thinking']!=policy['enable_thinking']:error='thinking_policy_mismatch'
   elif 'max_tokens' in body and 'max_completion_tokens' in body:error='ambiguous_output_limit'
   elif type(body.get('max_tokens',body.get('max_completion_tokens',16384))) is not int or not 0<body.get('max_tokens',body.get('max_completion_tokens',16384))<=16384:error='output_limit_outside_protocol'
  if error is None:
   normalized={**normalized,'enable_thinking':policy['enable_thinking']}
   if 'max_tokens' not in body and 'max_completion_tokens' not in body:normalized['max_tokens']=16384
   normalized['temperature']=policy['temperature']
   limits={'qwen4-max':(983616,0),'qwen3.6-plus-2026-04-02':(991808,81920)};inp,thought=limits[mapped];out=normalized.get('max_tokens',normalized.get('max_completion_tokens',16384))
   wire=len(json.dumps({**normalized,'model':mapped},ensure_ascii=True).encode());upper=min(inp,wire+4096+1024*len(messages))+thought+out
   bound=max(300000,min(inp+thought+out,upper))
   if len(json.dumps(normalized).encode())>8000000:error='request_size_limit'
   elif not 0<bound<=2000000:error='invalid_dynamic_bound'
 return {'role':role,'context':v['context'],'run_id':v['run_id'],'seed':v['seed'],'requested_model':v.get('requested_model'),'routing_alias':body.get('model'),'incoming_body_sha256':hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest(),'normalized_body_sha256':hashlib.sha256(json.dumps(normalized,sort_keys=True).encode()).hexdigest() if error is None else None,'native_first_guard':error,'messages_count':len(body.get('messages',[])) if isinstance(body.get('messages'),list) else None,'independently_recomputed_reservation':bound,'duplicate_legacy_text_fields_removed':dups}
f=cp(plan['coordinator_snapshot_keys'][rec['sequence']],rec['sha256'],'final-coordinator-audit.tar.gz')
hashes={};manifest=None;exports={};dbs={};events={};requests={};responses={};journals={};host=None;failures=collections.Counter()
with tarfile.open(f,'r|gz') as t:
 for m in t:
  assert m.isfile() and m.name.startswith('output/') and '..' not in Path(m.name).parts
  raw=t.extractfile(m).read()
  if m.name=='output/ARCHIVE_SHA256.json':manifest=json.loads(raw);continue
  hashes[m.name]={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
  parts=m.name.split('/')
  if m.name=='output/host_summary.json':host=json.loads(raw);continue
  name=parts[1]
  if name not in ('s1','s2','s3','smoke'):continue
  if parts[2:] == ['ledger_export.json']:exports[name]=json.loads(raw)
  elif parts[2:] == ['ledger.sqlite']:dbs[name]=raw
  elif parts[2:] == ['events.jsonl']:events[name]=[json.loads(x) for x in raw.splitlines()]
  elif len(parts)==4 and parts[2]=='requests':requests[(name,Path(m.name).stem)]=body_description(json.loads(raw))
  elif len(parts)==4 and parts[2]=='responses':
   v=json.loads(raw);responses[(name,Path(m.name).stem)]={'status':v['status'],'accounting':v.get('accounting'),'usage':v.get('payload',{}).get('usage'),'error_code':v.get('payload',{}).get('error',{}).get('code')}
  elif len(parts)==4 and parts[2]=='response_journal':
   v=json.loads(raw);rsp=v['response'];journals[(name,Path(m.name).stem)]={'usage':rsp['usage'],'details':v['details'],'model':rsp.get('model')}
  elif len(parts)>=4 and parts[2]=='http_failures':failures[name]+=1
assert hashes==manifest and host['active']==0 and host['stage1c_authorized'] is False and host['verse_remote_api_authorized'] is False
f.unlink()
def metrics(rows):
 known=[x for x in rows if x['state']=='settled'];unknown=[x for x in rows if x['state']!='settled'];cached=[x for x in known if type(x.get('cached_tokens')) is int]
 input_known=sum(x['prompt_tokens'] for x in known);output_known=sum(x['output_tokens'] for x in known);total=sum(x['used'] for x in known)
 latency=[x['latency_ms'] for x in known if type(x.get('latency_ms')) in (int,float)]
 return {'requests':len(rows),'settled_requests':len(known),'unknown_requests':len(unknown),'input_tokens':input_known if not unknown else None,'input_tokens_known':input_known,'output_tokens':output_known if not unknown else None,'output_tokens_known':output_known,'confirmed_tokens':total,'unknown_reserved_tokens':sum(x['reserved'] for x in unknown),'charged_upper_tokens':total+sum(x['reserved'] for x in unknown),'cached_input_tokens':sum(x['cached_tokens'] for x in cached) if len(cached)==len(rows) else None,'cached_input_tokens_known':sum(x['cached_tokens'] for x in cached),'noncached_equivalent_tokens':sum(x['used']-x['cached_tokens'] for x in cached) if len(cached)==len(rows) else None,'noncached_equivalent_tokens_known':sum(x['used']-x['cached_tokens'] for x in cached),'cache_field_request_coverage':len(cached)/len(rows) if rows else None,'cache_known_request_count':len(cached),'cache_hit_ratio':sum(x['cached_tokens'] for x in cached)/input_known if len(cached)==len(rows) and input_known else None,'cache_hit_ratio_on_reported_requests':sum(x['cached_tokens'] for x in cached)/sum(x['prompt_tokens'] for x in cached) if cached and sum(x['prompt_tokens'] for x in cached) else None,'api_service_seconds_known':sum(latency)/1000,'api_service_seconds':sum(latency)/1000 if len(latency)==len(rows) else None,'returned_models':dict(collections.Counter(x.get('returned_model') for x in known)),'requested_models':dict(collections.Counter(x.get('original_model') for x in rows))}
summaries={};all_rids=set();question_calls=collections.Counter();unpaid=[];max_pending_by_seed={}
for name,rows in exports.items():
 dbpath=r/'readback'/(name+'-verified-final-ledger.sqlite');dbpath.write_bytes(dbs[name])
 try:
  db=sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro&immutable=1',uri=True);budget=db.execute('SELECT budget FROM settings').fetchone()[0]
  sql=[dict(request_id=x[0],state=x[1],reserved=x[2],used=x[3],**json.loads(x[4])) for x in db.execute('SELECT id,state,reserved,used,metadata FROM events ORDER BY rowid')];db.close();assert sql==rows and budget==80000000
 finally:dbpath.unlink()
 ridmap={x['request_id']:x for x in rows};assert len(ridmap)==len(rows) and not set(ridmap)&all_rids;all_rids.update(ridmap)
 for row in rows:
  assert row['stage']=='1B' and row['role'] in models and row['mapped_model']==models[row['role']] and row['thinking_enabled'] is True and row['temperature']==0
  assert row['upstream_read_timeout_seconds']==600 and row['upstream_stream_wall_seconds']==3600 and not row.get('replacement_of')
  slot=row['rpc_slot'].split(':');assert slot[0]==name;key=(name,slot[1]);req=requests[key];rsp=responses[key]
  assert req['native_first_guard'] is None and req['role']==row['role'] and req['incoming_body_sha256']==row['request_sha256'] and req['normalized_body_sha256']==row['normalized_request_sha256']
  assert req['independently_recomputed_reservation']==row['reserved']==row['reservation_bound_tokens'] and req['duplicate_legacy_text_fields_removed']==row['duplicate_legacy_text_fields_removed']
  assert req['context']=={k:row[k] for k in req['context']} and req['seed']==row['seed']
  assert row['run_id']==req['run_id'] and row['routing_alias']==req['routing_alias'] and row['original_model']==(req['requested_model'] or req['routing_alias'])
  assert rsp['accounting']['request_id']==row['request_id'] and rsp['accounting']['state']==row['state'] and rsp['accounting']['reserved']==row['reserved']
  if name!='smoke':
   assert req['seed']==cfg['seeds'][name]['seed'] and req['run_id'].startswith(cfg['seeds'][name]['run_id']+'-')
   assert 0<=row['generation_id']<=15
   if row['role']=='solver_task':
    split='val' if row['split']=='val' else 'train';assert row['split'] in ('train','val','screen') and row['question_id'] in ids[split]
    question_calls[(name,row['generation_id'],row['question_id'])]+=1
   else:assert 1<=row['generation_id']<=15 and row['split']=='coach' and row.get('question_id') is None
  else:assert req['seed']==0 and req['run_id'].startswith(cfg['run_id']+'-smoke-')
  if row['state']=='settled':
   j=journals[(name,row['request_id'])];u=row['usage'];assert j['usage']==rsp['usage']==rsp['accounting']['usage']==u
   assert j['model']==row['returned_model']==models[row['role']] and all(row.get(k)==v for k,v in j['details'].items())
   assert row['used']==row['total_tokens']==u['total_tokens']==u['prompt_tokens']+u['completion_tokens'] and row['used']<=row['reserved']
   assert row['prompt_tokens']==u['prompt_tokens'] and row['output_tokens']==u['completion_tokens']
   assert row.get('cached_tokens')==(u.get('prompt_tokens_details') or {}).get('cached_tokens') and rsp['status']==200
   cache=row.get('cached_tokens');assert cache is None or type(cache) is int and 0<=cache<=row['prompt_tokens']
   assert row.get('noncached_equivalent_tokens')==(None if cache is None else row['used']-cache)
  else:assert row['used'] is None
 charge=0;peak=0;states={};pending=0;max_pending=0;unknown_events=0
 for e in events[name]:
  rid=e.get('request_id')
  if e['event']=='reserved':
   assert rid in ridmap and rid not in states and e['reserved_tokens']==ridmap[rid]['reserved']
   states[rid]='pending';charge+=e['reserved_tokens'];pending+=1
  elif e['event']=='settled':
   assert states[rid]=='pending' and ridmap[rid]['state']=='settled'
   charge+=e['total_tokens']-ridmap[rid]['reserved'];states[rid]='settled';pending-=1
  elif e['event']=='unknown_or_failed':unknown_events+=1
  else:raise AssertionError('Unexpected fresh-run ledger event: '+e['event'])
  peak=max(peak,charge);max_pending=max(max_pending,pending);assert 0<=charge<=budget
 assert set(states)==set(ridmap) and all(states[x['request_id']]==x['state'] for x in rows)
 total=metrics(rows);assert charge==total['charged_upper_tokens']
 assert host['seeds'][name]=={'requests':len(rows),'settled':total['settled_requests'],'unknown':total['unknown_requests'],'confirmed':total['confirmed_tokens'],'unknown_reserved':total['unknown_reserved_tokens'],'charged_upper':total['charged_upper_tokens']}
 if name=='smoke':assert len(rows)==1 and peak<=300000 and total['confirmed_tokens']==43
 summaries[name]={'budget_setting':budget,'liability_cap':300000 if name=='smoke' else 80000000,'max_charged_upper_seen':peak,'max_pending_ledger_reservations':max_pending,'unknown_or_failed_event_count':unknown_events,'http_failure_record_count':failures[name],'totals':total,'roles':{role:metrics([x for x in rows if x['role']==role]) for role in ('coach_meta','solver_task','grader_eval')},'generation_roles':{str(g):{role:metrics([x for x in rows if x.get('generation_id')==g and x['role']==role]) for role in ('coach_meta','solver_task','grader_eval')} for g in sorted({x['generation_id'] for x in rows})}}
maxcalls=max(question_calls.values(),default=0);assert maxcalls<=8
assert set(requests)==set(responses)
paid_slots={(name,x['rpc_slot'].split(':')[1]) for name,rows in exports.items() for x in rows}
for key,req in requests.items():
 if key in paid_slots:continue
 rsp=responses[key];assert not rsp['accounting'] and rsp['status'] in (400,429,502)
 unpaid.append({'name':key[0],'generation':req['context']['generation_id'],'role':req['role'],'requested_model':req['requested_model'],'status':rsp['status'],'error_code':rsp['error_code'],'native_first_guard':req['native_first_guard'],'messages_count':req['messages_count'],'incoming_body_sha256':req['incoming_body_sha256'],'request_reservation_bound_if_valid':req['independently_recomputed_reservation'],'no_ledger_reservation':True})
formal=sum(summaries[k]['totals']['confirmed_tokens'] for k in ('s1','s2','s3'));unknown=sum(summaries[k]['totals']['unknown_requests'] for k in ('s1','s2','s3'));upper=sum(summaries[k]['totals']['charged_upper_tokens'] for k in ('s1','s2','s3'));assert upper<=240000000
report={'coordinator_snapshot_sequence':rec['sequence'],'coordinator_snapshot_sha256':rec['sha256'],'whole_archive_and_all_member_sha_verified':True,'all_four_sqlite_exports_match':True,'all_paid_requests_journals_responses_and_usage_reconciled':True,'all_request_sha_model_thinking_temperature_timeout_and_reservation_bindings_checked':True,'all_ledger_exposure_prefixes_within_hard_budget':True,'all_paid_contexts_within_authorized_source_scope':True,'maximum_paid_solver_calls_per_question':maxcalls,'formal_confirmed_tokens':formal,'formal_unknown_requests':unknown,'formal_charged_upper_tokens':upper,'smoke_confirmed_tokens':summaries['smoke']['totals']['confirmed_tokens'],'formal_zero_unknown_target_met':unknown==0,'host_active_rpc_peak_including_rate_wait':host['maximum_active_calls'],'host_final_active':host['active'],'seeds':summaries,'unpaid_host_rejections':unpaid,'stage1c_authorized':False,'verse_remote_api_authorized':False,'new_model_calls_for_audit':0,'actor_code_executed_on_mac':False,'temporary_readbacks_deleted':True}
(r/'final_coordinator_audit.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k not in ('seeds','unpaid_host_rejections')}))
