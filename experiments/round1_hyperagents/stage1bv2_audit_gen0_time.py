"""Static audit only: reads archived evidence, never imports evolved actors or calls models."""
from pathlib import Path
import os
os.chdir(Path(__file__).resolve().parents[2])
from pathlib import Path
import json,os,subprocess,hashlib,tarfile
r=Path('work/stage1b_v2/approved');p=json.loads((r/'plan.json').read_text());d=json.loads((r/'live_progress.json').read_text());out={}
env={k:v for k,v in os.environ.items() if k.lower() not in ('https_proxy','http_proxy','all_proxy')}
for seed in ('s1','s2','s3'):
 rec=next(x for x in d['checkpoints'][seed] if x['generation']==0);f=r/'readback'/(seed+'-g0-elapsed-audit.tar.gz')
 q=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+p['bucket']+'/'+p['checkpoint_keys'][seed][0],str(f),'-f','--retry-times','2','--connect-timeout','15','--read-timeout','100'],env=env,capture_output=True,text=True,timeout=240)
 assert q.returncode==0 and hashlib.sha256(f.read_bytes()).hexdigest()==rec['sha256']
 hashes={};manifest=None;state=None
 with tarfile.open(f,'r|gz') as t:
  for m in t:
   assert m.isfile() and m.name.startswith('output/') and '..' not in Path(m.name).parts
   raw=t.extractfile(m).read()
   if m.name=='output/ARCHIVE_SHA256.json':manifest=json.loads(raw);continue
   hashes[m.name]={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
   if m.name=='output/seed_state.json':state=json.loads(raw)
 assert hashes==manifest and state['phase']=='gen0_complete' and state['current_generation']==0 and state['seed']==d['seeds'][seed]['seed']
 assert state['gen0']==d['seeds'][seed]['gen0'] and state['elapsed_seconds']>0
 out[seed]={'seed':state['seed'],'checkpoint_sha256':rec['sha256'],'native_phase':state['phase'],'gen0_wall_seconds_before_checkpoint_ack':state['elapsed_seconds'],'whole_archive_and_all_members_sha_verified':True}
 f.unlink()
report={'seeds':out,'measurement_scope':'Native driver elapsed_seconds measured at gen0_complete, from its initialized timer through initial code preparation and 50train+50val evaluation/grading; excludes prior environment build and subsequent OSS acknowledgement wait.','new_model_calls':0,'actor_code_executed_on_mac':False,'temporary_readbacks_deleted':True}
(r/'gen0_elapsed_audit.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
