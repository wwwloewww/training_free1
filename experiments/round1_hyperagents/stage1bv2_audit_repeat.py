"""Static audit only: reads archived evidence, never imports evolved actors or calls models."""
from pathlib import Path
import os
os.chdir(Path(__file__).resolve().parents[2])
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--seed', choices=('s1','s2','s3'), required=True)
parser.add_argument('--generation', type=int, required=True)
parser.add_argument('--parent', type=int, required=True)
args=parser.parse_args()
SEED=args.seed
GEN=args.generation
PARENT=args.parent
from pathlib import Path
import json,os,subprocess,hashlib,tarfile,collections
r=Path('work/stage1b_v2/approved');p=json.loads((r/'plan.json').read_text());d=json.loads((r/'live_progress.json').read_text());rec=next(x for x in d['checkpoints'][SEED] if x['generation']==GEN)['coordinator_snapshot']
f=r/'readback'/(SEED+'-g'+str(GEN)+'-repeat-request-coord.tar.gz')
env={k:v for k,v in os.environ.items() if k.lower() not in ('https_proxy','http_proxy','all_proxy')}
q=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+p['bucket']+'/'+p['coordinator_snapshot_keys'][rec['sequence']],str(f),'-f','--retry-times','2','--connect-timeout','15','--read-timeout','100'],env=env,capture_output=True,text=True,timeout=240)
assert q.returncode==0 and hashlib.sha256(f.read_bytes()).hexdigest()==rec['sha256']
hashes={};manifest=None;reqs={};rows=[]
with tarfile.open(f,'r|gz') as t:
 for m in t:
  assert m.isfile() and m.name.startswith('output/') and '..' not in Path(m.name).parts
  raw=t.extractfile(m).read()
  if m.name=='output/ARCHIVE_SHA256.json':manifest=json.loads(raw);continue
  hashes[m.name]={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
  if m.name=='output/'+SEED+'/ledger_export.json':rows=json.loads(raw)
  if m.name.startswith('output/'+SEED+'/requests/') and m.name.endswith('.json'):
   v=json.loads(raw)
   if v['role']=='solver_task' and v['context']['generation_id'] in (PARENT,GEN):
    reqs[SEED+':'+Path(m.name).stem]={'generation':v['context']['generation_id'],'id':v['context']['question_id'],'raw_body_sha256':hashlib.sha256(json.dumps(v['body'],sort_keys=True).encode()).hexdigest()}
assert manifest==hashes
f.unlink()
paired={PARENT:{},GEN:{}}
for row in rows:
 key=row.get('rpc_slot')
 if key not in reqs:continue
 v=reqs[key];assert row['state']=='settled' and row['role']=='solver_task'
 assert row['mapped_model']==row['returned_model']=='qwen3.6-plus-2026-04-02' and row['thinking_enabled'] is True and row['temperature']==0
 assert row['request_sha256']==v['raw_body_sha256']
 assert v['id'] not in paired[v['generation']]
 paired[v['generation']][v['id']]={'incoming_body_sha256':row['request_sha256'],'normalized_body_sha256':row['normalized_request_sha256'],'mapped_model':row['mapped_model'],'returned_model':row['returned_model'],'thinking_enabled':row['thinking_enabled'],'temperature':row['temperature']}
assert len(paired[PARENT])==len(paired[GEN])==100 and set(paired[PARENT])==set(paired[GEN])
incoming_equal=sum(paired[PARENT][i]['incoming_body_sha256']==paired[GEN][i]['incoming_body_sha256'] for i in paired[GEN])
normalized_equal=sum(paired[PARENT][i]['normalized_body_sha256']==paired[GEN][i]['normalized_body_sha256'] for i in paired[GEN])
report={'seed':d['seeds'][SEED]['seed'],'generation':GEN,'parent_generation':PARENT,'coordinator_snapshot_sequence':rec['sequence'],'coordinator_snapshot_sha256':rec['sha256'],'whole_archive_and_all_member_sha_verified':True,'paired_frozen_question_requests':100,'identical_incoming_body_sha256':incoming_equal,'identical_normalized_body_sha256':normalized_equal,'all_model_temperature_thinking_bindings_match':True,'all_paid_requests_settled':True,'no_new_model_calls':True,'actor_code_executed_on_mac':False,'temporary_readback_deleted':True,'interpretation':'Auxiliary-only source edit followed by reevaluation; any prediction differences cannot be attributed to changed TaskAgent/runtime code. Equal request hashes do not identify an underlying provider weight version or causal source of response variability.'}
(r/(SEED+'_gen'+str(GEN)+'_repeat_request_audit.json')).write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
