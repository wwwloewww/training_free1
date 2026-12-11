"""Static audit only: reads archived evidence, never imports evolved actors or calls models."""
from pathlib import Path
import os
os.chdir(Path(__file__).resolve().parents[2])
from pathlib import Path
import json,os,subprocess,hashlib,tarfile
r=Path('work/stage1b_v2/approved');p=json.loads((r/'plan.json').read_text());d=json.loads((r/'live_progress.json').read_text());term=json.loads((r/'terminal_status.json').read_text());env={k:v for k,v in os.environ.items() if k.lower() not in ('https_proxy','http_proxy','all_proxy')}
def scan(key,rec,name):
 f=r/'readback'/name;q=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+p['bucket']+'/'+key,str(f),'-f','--retry-times','2','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,text=True,timeout=300)
 assert q.returncode==0 and hashlib.sha256(f.read_bytes()).hexdigest()==rec['sha256']
 hashes={};manifest=None;state=None;modes={}
 with tarfile.open(f,'r|gz') as t:
  for m in t:
   assert m.isfile() and m.name.startswith('output/') and '..' not in Path(m.name).parts
   raw=t.extractfile(m).read()
   if m.name=='output/ARCHIVE_SHA256.json':manifest=json.loads(raw);continue
   hashes[m.name]={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)};modes[m.name]=m.mode
   if m.name=='output/seed_state.json':state=json.loads(raw)
 assert hashes==manifest;f.unlink();return hashes,modes,state
records={}
for seed in ('s1','s2','s3'):
 checkpoint=next(x for x in d['checkpoints'][seed] if x['generation']==15);final=term['seed_artifacts'][seed]
 a,am,astate=scan(p['checkpoint_keys'][seed][15],checkpoint,seed+'-pair-checkpoint.tar.gz')
 b,bm,bstate=scan(p['seed_results_keys'][seed],final,seed+'-pair-final.tar.gz')
 changed=sorted(k for k in set(a)|set(b) if a.get(k)!=b.get(k) or am.get(k)!=bm.get(k))
 assert set(changed)<= {'output/seed_state.json','output/checkpoint_ack.json'},changed
 assert bstate==d['seeds'][seed] and bstate['status']=='completed_15_generations' and bstate['phase']=='seed_finished'
 assert astate['admissions']==bstate['admissions'] and astate['gen0']==bstate['gen0']
 records[seed]={'checkpoint15_sha256':checkpoint['sha256'],'final_archive_sha256':final['sha256'],'only_finalization_metadata_changed':changed,'all_other_member_content_and_modes_identical':True,'final_state_matches_worker_summary':True,'all_archives_full_cli_and_member_sha_verified':True}
report={'seeds':records,'new_model_calls':0,'actor_code_executed_on_mac':False,'temporary_readbacks_deleted':True}
(r/'final_seed_checkpoint_pair_audit.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
