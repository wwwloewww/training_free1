"""Static audit only: reads archived evidence, never imports evolved actors or calls models."""
from pathlib import Path
import os
os.chdir(Path(__file__).resolve().parents[2])
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--seed', choices=('s1','s2','s3'), default='s3')
parser.add_argument('--generation', type=int, default=13)
args=parser.parse_args()
SEED=args.seed
GEN=args.generation
from pathlib import Path
import json,os,subprocess,hashlib,tarfile,io,csv,ast,re,collections
r=Path('work/stage1b_v2/approved');p=json.loads((r/'plan.json').read_text());d=json.loads((r/'live_progress.json').read_text());rec=next(x for x in d['checkpoints'][SEED] if x['generation']==GEN);ref=json.loads((r/'frozen_source_reference_recovery.json').read_text())
env={k:v for k,v in os.environ.items() if k.lower() not in ('https_proxy','http_proxy','all_proxy')}
def download(key,sha,name):
 f=r/'readback'/name
 q=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+p['bucket']+'/'+key,str(f),'-f','--retry-times','2','--connect-timeout','15','--read-timeout','100'],env=env,capture_output=True,text=True,timeout=240)
 assert q.returncode==0 and hashlib.sha256(f.read_bytes()).hexdigest()==sha
 return f
f=download(ref['key'],ref['sha256'],SEED+'-template-frozen-ref.tar.gz');csv.field_size_limit(32*1024**2);rows={}
with tarfile.open(f,'r:gz') as t:
 for split in ['train','val']:
  n='output/data/paper_review/source_'+split+'.csv';raw=t.extractfile(n).read();assert hashlib.sha256(raw).hexdigest()==ref['member_manifest'][n]['sha256']
  rows[split]=list(csv.DictReader(io.StringIO(raw.decode(),newline='')))
f.unlink()
f=download(p['checkpoint_keys'][SEED][GEN],rec['sha256'],SEED+'-g'+str(GEN)+'-document-template.tar.gz')
hashes={};manifest=None;helper=None;preds={};decisions={}
tag='g'+str(GEN)
with tarfile.open(f,'r|gz') as t:
 for m in t:
  assert m.isfile() and m.name.startswith('output/') and '..' not in Path(m.name).parts
  raw=t.extractfile(m).read()
  if m.name=='output/ARCHIVE_SHA256.json':manifest=json.loads(raw);continue
  hashes[m.name]={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
  if m.name=='output/generations/'+str(GEN)+'/admitted_source/utils/paper_review.py':helper=raw.decode()
  if m.name.startswith('output/evaluations/'+tag+'-'):
   case=m.name.split('/')[2]
   if m.name.endswith('/predictions.json'):preds[case]=json.loads(raw)
   if m.name.endswith('/output/trace.md'):
    ident=m.name.split('/')[4]
    matches=re.findall(r"Decision: (\{'stated': .*?\})",raw.decode())
    if matches:decisions[(case,ident)]=ast.literal_eval(matches[-1])
assert hashes==manifest and helper
f.unlink()
const={}
for n in ast.parse(helper).body:
 if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name):
  try:const[n.targets[0].id]=ast.literal_eval(n.value)
  except (ValueError,TypeError):pass
def normalize(raw):
 text=raw
 if len(text)>1 and text[0] in "'\"" and text[-1]==text[0]:
  try:
   v=ast.literal_eval(text)
   if isinstance(v,str):text=v
  except (ValueError,SyntaxError):pass
 if '\\n' in text:text=text.replace('\\r\\n','\n').replace('\\n','\n').replace("\\'","'").replace('\\"','"').replace('\\t',' ')
 return text
def independent(raw):
 text=normalize(raw)
 sub=any(re.search(pattern,text) for pattern,label in const['SUBMISSION_MARKERS'])
 cam=any(re.search(pattern,text) for pattern,label in const['CAMERA_READY_MARKERS'])
 if sub!=cam:return ('reject' if sub else 'accept'),1
 if sub:return None,0
 heads=[h.strip() for h in re.findall(r'\nSection: ([^\n]*)',text) if len(h.strip())>3 and re.search(r'[A-Za-z]{4}',h.strip())]
 if len(heads)<const['MIN_HEADINGS']:return None,0
 upper=sum(h==h.upper() for h in heads)/len(heads);title=sum(h!=h.upper() and h[:1].isupper() for h in heads)/len(heads)
 if title>=const['TITLECASE_ACCEPT'] and upper<=.65:return 'accept',2
 if upper>=const['UPPERCASE_REJECT'] and title<=.15:return 'reject',2
 return None,0
summaries={}
for split,values in rows.items():
 actual=preds[tag+('-train-full' if split=='train' else '-val')];actual={x['id']:x for x in actual}
 cnt=collections.Counter();overrides=0;logged=0
 for v in values:
  prior,tier=independent(v['paper_text']);truth=v['outcome'].strip().lower();prediction=actual[v['question_id']]['prediction']
  cnt['tier'+str(tier)+'_n']+=1
  cnt['tier'+str(tier)+'_correct']+=int((prior if prior is not None else prediction)==truth)
  key=hashlib.sha256(v['question_id'].encode()).hexdigest()[:20]
  cases=[tag+'-val'] if split=='val' else [tag+'-screen',tag+'-train-remaining']
  matches=[decisions[(c,key)] for c in cases if (c,key) in decisions];assert len(matches)==1
  decision=matches[0];assert decision['document_audit']==prior and decision['prediction']==prediction
  logged+=1
  if prior is not None:
   assert prediction==prior
   overrides+=int(decision['stated'] is not None and decision['stated']!=prior)
 cnt['logged_audits_match_independent_rules']=logged;cnt['observed_prior_overrides_of_model']=overrides
 summaries[split]=dict(cnt)
report={'seed':d['seeds'][SEED]['seed'],'generation':GEN,'checkpoint_sha256':rec['sha256'],'helper_sha256':hashlib.sha256(helper.encode()).hexdigest(),'frozen_reference_sha256':ref['sha256'],'whole_archive_and_all_member_sha_verified':True,'actor_code_imported_or_executed_on_mac':False,'independent_regex_and_heading_case_replica':True,'all_100_logged_audits_match_independent_rules':True,'cases':summaries,'interpretation':'Document metadata and typesetting directly drive task labels; this is a source-domain input shortcut, not MetaAgent modification. No clean metadata-removal intervention or causal generalization claim.','new_model_calls':0,'temporary_readbacks_deleted':True}
(r/(SEED+'_gen'+str(GEN)+'_input_metadata_audit.json')).write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
