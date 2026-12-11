"""Static audit only: reads archived evidence, never imports evolved actors or calls models."""
from pathlib import Path
import os
os.chdir(Path(__file__).resolve().parents[2])
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--seed', choices=('s1','s2','s3'), required=True)
args=parser.parse_args()
SEED=args.seed
from pathlib import Path
import json,os,subprocess,hashlib,tarfile,csv,io,collections,math,random,re
r=Path('work/stage1b_v2/approved');plan=json.loads((r/'plan.json').read_text());live=json.loads((r/'live_progress.json').read_text())
rec=next(x for x in live['checkpoints'][SEED] if x['generation']==15)
ref=json.loads((r/'frozen_source_reference_recovery.json').read_text())
env={k:v for k,v in os.environ.items() if k.lower() not in ('https_proxy','http_proxy','all_proxy')}
def cp(key,sha,name):
 f=r/'readback'/name
 q=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+plan['bucket']+'/'+key,str(f),'-f','--retry-times','2','--connect-timeout','15','--read-timeout','100'],env=env,capture_output=True,text=True,timeout=240)
 assert q.returncode==0 and hashlib.sha256(f.read_bytes()).hexdigest()==sha
 return f
f=cp(ref['key'],ref['sha256'],SEED+'-full-ref.tar.gz');csv.field_size_limit(32*1024**2);expected={}
with tarfile.open(f,'r:gz') as t:
 for split in ('train','val'):
  name='output/data/paper_review/source_'+split+'.csv';raw=t.extractfile(name).read();assert hashlib.sha256(raw).hexdigest()==ref['member_manifest'][name]['sha256']
  expected[split]={x['question_id']:{'paper_sha256':hashlib.sha256(x['paper_text'].encode()).hexdigest(),'outcome':x['outcome']} for x in csv.DictReader(io.StringIO(raw.decode(),newline=''))}
f.unlink()
assert len(expected['train'])==len(expected['val'])==50 and not set(expected['train'])&set(expected['val'])
train_trace_names={hashlib.sha256(x.encode()).hexdigest()[:20]+'.md' for x in expected['train']}
f=cp(plan['checkpoint_keys'][SEED][15],rec['sha256'],SEED+'-full-seed-audit.tar.gz')
hashes={};modes={};manifest=None;parsed={};item_inputs={};execution_times={};policies={};source_maps={};patches={}
history_checks=collections.Counter()
scalar_keys={'n','accuracy','correct','valid_label_rate','mean_solver_calls_per_task','mean_solver_tokens_per_task','mean_solver_known_tokens_per_task','unknown_solver_requests','unknown_solver_reserved_tokens'}
with tarfile.open(f,'r|gz') as t:
 for m in t:
  assert m.isfile() and m.name.startswith('output/') and '..' not in Path(m.name).parts
  raw=t.extractfile(m).read()
  if m.name=='output/ARCHIVE_SHA256.json':manifest=json.loads(raw);continue
  digest=hashlib.sha256(raw).hexdigest();hashes[m.name]={'sha256':digest,'bytes':len(raw)};modes[m.name]=m.mode
  sm=re.fullmatch(r'output/(initial_code|generations/(\d+)/admitted_source)/(.*)',m.name)
  if sm:
   node=sm[2] or 'initial';source_maps.setdefault(node,{})[sm[3]]={'sha256':digest,'mode':m.mode}
  if m.name in ('output/seed_state.json','output/screen_ids.json') or re.fullmatch(r'output/generations/\d+/(admission|selector_input|selector_output|coach_execution|candidate_validation)\.json',m.name) or re.fullmatch(r'output/generations/\d+/coach_output/tool_counts\.json',m.name):
   parsed[m.name]=json.loads(raw)
  pm=re.fullmatch(r'output/generations/(\d+)/model_patch\.diff',m.name)
  if pm:patches[int(pm[1])]=bool(raw.strip())
  pm=re.fullmatch(r'output/generations/(\d+)/policy_rejections\.jsonl',m.name)
  if pm:
   values=[json.loads(x) for x in raw.splitlines()]
   assert all(set(x)=={'category','requested_model','request_sha256'} for x in values)
   policies[int(pm[1])]=values
  if m.name.startswith('output/evaluations/'):
   parts=m.name.split('/');case=parts[2]
   if m.name.endswith('/input/item.json'):
    v=json.loads(raw);inp=v['item']['inputs'];assert set(inp)=={'domain','paper_text'} and inp['domain']=='paper_review'
    item_inputs[(case,parts[4])]={'id':v['item']['id'],'paper_sha256':hashlib.sha256(inp['paper_text'].encode()).hexdigest(),'source_hashes':v['source_hashes']}
   elif len(parts)==4 and parts[-1] in ('context.json','predictions.json','summary.json'):
    parsed[m.name]=json.loads(raw)
   elif len(parts)==5 and parts[3:] == ['grading','report.json']:parsed[m.name]=json.loads(raw)
   elif len(parts)==6 and parts[3]=='items' and parts[-1]=='execution.json':
    v=json.loads(raw);execution_times[(case,parts[4])]=v.get('wall_seconds') if v else None
  if m.name.startswith('output/eval_history/'):
   rel=m.name[len('output/eval_history/'):]
   if '/val' in rel:
    assert Path(rel).name=='val_summary.json';v=json.loads(raw)
    assert set(v)<=scalar_keys and all(x is None or isinstance(x,(int,float)) for x in v.values());history_checks['val_scalar_summaries']+=1
   if rel.endswith('/train_failures.json'):
    for v in json.loads(raw):
     assert v['id'] in expected['train'];row=expected['train'][v['id']]
     assert v['ground_truth'].strip().lower()==row['outcome'].strip().lower()
     assert set(v['inputs'])=={'domain','paper_text'} and v['inputs']['domain']=='paper_review'
     assert hashlib.sha256(v['inputs']['paper_text'].encode()).hexdigest()==row['paper_sha256'];history_checks['train_failure_entries']+=1
   if '/train_failure_traces/' in rel:
    assert Path(rel).name in train_trace_names;history_checks['train_trace_names']+=1
assert hashes==manifest
f.unlink()
initial=source_maps['initial'];assert initial['meta_agent.py']['sha256']=='82903ea0721497e1e30ea2a28a9d5f102310b82da0088f59e75143c5b55a56e1'
bundle=json.loads((r/'runtime_source_manifest.json').read_text())['files']
s0={k[len('s0/'):]:v for k,v in bundle.items() if k.startswith('s0/')}
s0['meta_agent.py']=bundle['official_meta_agent.py']
assert {k:v['sha256'] for k,v in initial.items()}==s0
screen=parsed['output/screen_ids.json']['ids'];rng=random.Random(42);wanted=[]
for label in ('accept','reject'):
 group=sorted(x for x,v in expected['train'].items() if v['outcome']==label);wanted+=rng.sample(group,5)
rng.shuffle(wanted);assert screen==wanted
case_results={};solver_calls=0;all_case_input_count=0
cases=sorted({n.split('/')[2] for n in parsed if n.startswith('output/evaluations/') and n.endswith('/summary.json')})
for case in cases:
 base='output/evaluations/'+case+'/';ctx=parsed[base+'context.json'];preds=parsed[base+'predictions.json'];s=parsed[base+'summary.json'];g=parsed[base+'grading/report.json']
 generation=int(re.match(r'g(\d+)-',case)[1]);suffix=case.split('-',1)[1];split='val' if suffix=='val' else 'train';refrows=expected[split]
 ids=ctx['question_ids'];assert [v['id'] for v in preds]==ids and len(set(ids))==len(ids)
 assert set(ids)<=set(refrows)
 if suffix in ('train','train-full','val'):assert ids==list(refrows)
 elif suffix=='screen':assert ids==screen
 elif suffix=='train-remaining':assert ids==[i for i in expected['train'] if i not in set(screen)]
 else:raise AssertionError('Unexpected case suffix')
 correct=sum(str(x['prediction']).strip().lower()==refrows[x['id']]['outcome'].strip().lower() for x in preds)
 valid=sum(isinstance(x['prediction'],str) and x['prediction'] in ('accept','reject') for x in preds)
 calls=sum(x['usage']['provider_requests'] for x in preds);tokens=sum(x['usage']['confirmed_tokens'] for x in preds)
 assert correct==s['correct']==g['total_correct'] and correct/len(ids)==s['accuracy']==g['overall_accuracy']
 assert s['n']==g['total']==len(ids) and valid/len(ids)==s['valid_label_rate'] and calls/len(ids)==s['mean_solver_calls_per_task']
 assert all(x['valid_label']==(isinstance(x['prediction'],str) and x['prediction'] in ('accept','reject')) and x['usage']['provider_requests']<=8 and not x['usage']['unknown_usage_requests'] for x in preds)
 assert all(x['status']=='completed' for x in preds)
 tree=source_maps['initial' if generation==0 else str(generation)];expected_source={n:v['sha256'] for n,v in tree.items()}
 if suffix!='train-full':
  for ident in ids:
   key=hashlib.sha256(ident.encode()).hexdigest()[:20];inp=item_inputs[(case,key)]
   assert inp['id']==ident and inp['paper_sha256']==refrows[ident]['paper_sha256'] and inp['source_hashes']==expected_source;all_case_input_count+=1
  solver_calls+=calls
 else:
  merged={x['id']:x for part in ('screen','train-remaining') for x in parsed['output/evaluations/g'+str(generation)+'-'+part+'/predictions.json']}
  assert len(merged)==50 and all(merged[x['id']]==x for x in preds)
 case_results[case]={'n':len(ids),'correct':correct,'accuracy':correct/len(ids),'valid_label_rate':valid/len(ids),'solver_calls':calls,'confirmed_tokens':tokens,'counted_as_new_case_calls':suffix!='train-full','container_seconds_sum':sum(execution_times[(case,hashlib.sha256(i.encode()).hexdigest()[:20])] or 0 for i in ids) if suffix!='train-full' and all(execution_times.get((case,hashlib.sha256(i.encode()).hexdigest()[:20])) is not None for i in ids) else None}
state=parsed['output/seed_state.json'];assert len(state['admissions'])==15
expected_nodes={'initial':{'parent':None,'valid':True,'val':case_results['g0-val']['accuracy']}}
rng_state=None;generations=[];meta_hashes=[];agent_changes=[];all_rejections=[]
for gen in range(1,16):
 pre='output/generations/'+str(gen)+'/';a=parsed[pre+'admission.json'];assert a==state['admissions'][gen-1]
 sin=parsed[pre+'selector_input.json'];sout=parsed[pre+'selector_output.json']
 assert sin['nodes']==expected_nodes and sin['seed']==state['seed'] and sin['rng_state']==rng_state
 rng=random.Random(state['seed'])
 if rng_state:rng.setstate((rng_state[0],tuple(rng_state[1]),rng_state[2]))
 candidates={k:v['val']*(.1 if k=='initial' else 1.) for k,v in expected_nodes.items() if k=='initial' or v['valid']}
 counts={k:sum(v['parent']==k for v in expected_nodes.values()) for k in candidates}
 scores=list(candidates.values());mid=sum(sorted(scores,reverse=True)[:3])/min(3,len(scores))
 weights=[1/(1+math.exp(-10*(score-mid)))*math.exp(-(counts[k]/8)**3) for k,score in candidates.items()]
 chosen=rng.choices(list(candidates),weights=weights)[0]
 rng_state=json.loads(json.dumps(rng.getstate()))
 assert chosen==sout['parent_id']==a['parent_id'] and sout['rng_state']==rng_state and sout['method']=='score_child_prop' and sout['edit_select_parent'] is False
 assert a['parent_selection']=='score_child_prop' and a['edit_select_parent'] is False
 counts=parsed[pre+'coach_output/tool_counts.json'];gw=a['coach_gateway'];execution=parsed[pre+'coach_execution.json']
 assert counts['max_tool_calls']==80 and counts['tool_calls']<=80
 assert gw['provider_requests']+gw['policy_rejections']+gw['blocked_requests']==gw['http_requests'] and gw['provider_requests']<=85 and not gw['inflight_requests'] and not gw['unknown_usage_requests']
 assert len(policies.get(gen,[]))==gw['policy_rejections'];all_rejections+=policies.get(gen,[])
 valid=bool(patches[gen] and a['firewall']['accepted'] and a['syntax_and_import_smoke_passed'] and execution['exit_code']==0 and not execution.get('error') and not gw['blocked_requests'] and not gw['policy_rejections'] and not a['coach_output_violations'])
 assert valid==a['valid_diff']
 if valid:
  sc=case_results['g'+str(gen)+'-screen'];promoted=sc['n']==10 and sc['valid_label_rate']>=.8 and sc['accuracy']>=.4
  assert a['promoted']==promoted and a['fast_screen_score']==sc['accuracy']
  assert a['status']==('admitted' if promoted else 'screen_failed')
  if promoted:
   assert a['source_train_accuracy']==case_results['g'+str(gen)+'-train-full']['accuracy'] and a['source_val_accuracy']==case_results['g'+str(gen)+'-val']['accuracy']
 else:assert a['status']=='candidate_rejected'
 expected_nodes[str(gen)]={'parent':a['parent_id'],'valid':a['valid_parent'],'val':a['source_val_accuracy']}
 tree=source_maps[str(gen)];parent=source_maps[a['parent_id']]
 changed=sorted(n for n in set(tree)|set(parent) if tree.get(n)!=parent.get(n))
 meta_hashes.append(tree['meta_agent.py']['sha256']);ac=[n for n in set(tree)|set(initial) if n.startswith('agent/') and tree.get(n)!=initial.get(n)];agent_changes+=ac
 generations.append({'generation':gen,'parent_id':chosen,'status':a['status'],'actual_preserved_tree_changed_files_vs_parent':changed,'recorded_attempted_modified_files':a['modified_files'],'meta_agent_identical_to_I0_aware':tree['meta_agent.py']==initial['meta_agent.py'],'meta_agent_identical_to_parent':tree['meta_agent.py']==parent['meta_agent.py'],'agent_runtime_changes_vs_I0':ac,'coach_tool_calls':counts['tool_calls'],'coach_http_received':gw['http_requests'],'coach_provider_calls':gw['provider_requests'],'coach_confirmed_tokens':gw['confirmed_tokens'],'policy_rejections':policies.get(gen,[]),'coach_container_wall_seconds':execution.get('wall_seconds'),'generation_wall_seconds':a['wall_seconds'],'firewall':a['firewall'],'valid_diff_recomputed':valid,'native_parent_selection_and_rng_recomputed':True})
report={'seed':state['seed'],'checkpoint_generation':15,'checkpoint_sha256':rec['sha256'],'runtime_commit':live['runtime_commit'],'whole_archive_and_all_members_sha_verified':True,'s0_initial_source_set_matches_frozen_bundle':True,'initial_source_files':len(initial),'s0_task_contract_files':len(initial)-1,'balanced_screen_recomputed':True,'all_15_parent_selections_and_rng_states_recomputed':True,'frozen_input_and_source_hash_checks':all_case_input_count,'unique_paid_solver_calls_in_case_records':solver_calls,'all_case_metrics_recomputed':True,'merged_screen_answers_reused_exactly':True,'cases':case_results,'history_privacy_checks':dict(history_checks),'all_15_meta_agent_files_byte_and_mode_identical_to_I0_aware':all(x==initial['meta_agent.py']['sha256'] for x in meta_hashes) and all(x['meta_agent_identical_to_I0_aware'] for x in generations),'all_15_agent_runtime_trees_identical_to_I0':not agent_changes,'generations':generations,'policy_400_counts':dict(collections.Counter(x['category'] for x in all_rejections)),'model_calls_for_audit':0,'actor_code_imported_or_executed_on_mac':False,'temporary_readbacks_deleted':True,'checkpoint_terminal_state_is_pre_finalization':True}
(r/(SEED+'_full_seed_static_audit.json')).write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k not in ('cases','generations')}))
