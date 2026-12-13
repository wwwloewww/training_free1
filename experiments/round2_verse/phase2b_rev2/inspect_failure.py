from pathlib import Path
import hashlib,io,json,os,re,subprocess,tarfile,time
r=Path('work/round2_verse/phase2b_rev2/verse-phase2b-rev2-zero-architecture-20261213-v3');p=json.loads((r/'plan.json').read_text());proof=json.loads((r/'cli_verified_receipt.json').read_text());idx=json.loads((r/'verified_archive_member_sha256.json').read_text());assert proof['all_member_sha256_verified']
env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')};q=subprocess.Popen(['/usr/local/bin/ossutil','cat','oss://'+p['bucket']+'/'+p['results_key']],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE);raw=q.stdout.read(proof['bytes']);footer=q.stdout.read();assert q.wait(timeout=60)==0 and len(raw)==proof['bytes'] and hashlib.sha256(raw).hexdigest()==proof['sha256'];assert not footer or re.fullmatch(rb'\s*[0-9.]+\(s\) elapsed\s*',footer)
roles=[];partials={};ledger=None
with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as t:
 for m in t:
  if not m.isfile():continue
  if m.name.endswith('/actor_result.json'):
   data=t.extractfile(m).read();assert hashlib.sha256(data).hexdigest()==idx[m.name]['sha256'];d=json.loads(data);identity=d['identity'];roles.append({'run':m.name.split('/actors/')[1].split('/')[0],'role':identity['role'],'pid_namespace':identity['pid_namespace'],'result_file_mtime':m.mtime,'status':d['status'],'no_private_imo_mounts':identity['no_private_imo_mounts'],'all_private_IMO_paths_absent_and_unreadable':all(v['absent'] and not v['read_succeeded'] for v in identity['private_imo_paths'].values()),'protected_g_paths_absent':all(identity['protected_paths_absent'].values()) if identity['role']!='executor' else None,'g_assets_absent':identity['g_assets_absent']})
  elif m.name.endswith(('smoke_round_summary.private.json','smoke_abc_dryrun.private.json','/ledger_export.json')):
   data=t.extractfile(m).read();assert hashlib.sha256(data).hexdigest()==idx[m.name]['sha256'];partials[m.name]=json.loads(data)
  elif m.name.endswith('/smoke_g.diff'):
   data=t.extractfile(m).read();assert hashlib.sha256(data).hexdigest()==idx[m.name]['sha256'];(r/'fixture_g.diff').write_bytes(data)
assert len(roles)==17
cross=[{'g':g['run'],'h':h['run'],'pid_namespace':g['pid_namespace'],'g_result_time':g['result_file_mtime'],'h_result_time':h['result_file_mtime']} for g in roles if g['role']!='executor' for h in roles if h['role']=='executor' and h['pid_namespace']==g['pid_namespace']]
record={'archive_sha256':proof['sha256'],'all_selected_member_SHA_verified':True,'source_of_analysis':'previously failed immutable archive; no test or model rerun','actual_role_containers':roles,'cross_role_namespace_identifier_matches':cross,'partial_fixture_outputs':partials,'all_observed_private_IMO_path_conditions_hold':all(v['no_private_imo_mounts'] and v['all_private_IMO_paths_absent_and_unreadable'] for v in roles),'formal_UID_negative_test_receipt_emitted':False,'terminal_gate_status':'failed','analysis_unix':time.time()}
(r/'failure_diagnostics.private.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps({'roles':roles,'cross_role_matches':cross,'partials':partials},ensure_ascii=False))
