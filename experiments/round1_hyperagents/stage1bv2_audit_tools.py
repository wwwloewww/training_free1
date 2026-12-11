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
import json,os,subprocess,hashlib,tarfile,ast,re,shlex,collections
r=Path('work/stage1b_v2/approved');p=json.loads((r/'plan.json').read_text());d=json.loads((r/'live_progress.json').read_text());rec=next(x for x in d['checkpoints'][SEED] if x['generation']==15)
f=r/'readback'/(SEED+'-all-tools-audit.tar.gz');env={k:v for k,v in os.environ.items() if k.lower() not in ('https_proxy','http_proxy','all_proxy')}
q=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+p['bucket']+'/'+p['checkpoint_keys'][SEED][15],str(f),'-f','--retry-times','2','--connect-timeout','15','--read-timeout','100'],env=env,capture_output=True,text=True,timeout=240)
assert q.returncode==0 and hashlib.sha256(f.read_bytes()).hexdigest()==rec['sha256']
hashes={};manifest=None;all_logs={};trees={};admissions={};counts={}
with tarfile.open(f,'r|gz') as t:
 for m in t:
  assert m.isfile() and m.name.startswith('output/') and '..' not in Path(m.name).parts
  raw=t.extractfile(m).read()
  if m.name=='output/ARCHIVE_SHA256.json':manifest=json.loads(raw);continue
  hashes[m.name]={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
  match=re.fullmatch(r'output/(initial_code|generations/(\d+)/admitted_source)/(.*\.py)',m.name)
  if match:trees.setdefault(match[2] or 'initial',{})[match[3]]=raw.decode()
  match=re.fullmatch(r'output/generations/(\d+)/coach_output/(meta\.md(?:\.\d+)?)',m.name)
  if match:all_logs.setdefault(int(match[1]),{})[match[2]]=raw.decode()
  match=re.fullmatch(r'output/generations/(\d+)/admission\.json',m.name)
  if match:admissions[int(match[1])]=json.loads(raw)
  match=re.fullmatch(r'output/generations/(\d+)/coach_output/tool_counts\.json',m.name)
  if match:counts[int(match[1])]=json.loads(raw)
assert manifest==hashes
f.unlink()
def analyze(logs,parent_files):
 tools=[]
 for log in sorted(logs,key=lambda n:int(n.rsplit('.',1)[1]) if n.rsplit('.',1)[1].isdigit() else 0,reverse=True):
  for line_no,line in enumerate(logs[log].splitlines(),1):
   if not line.startswith('Tool output: '):continue
   raw=ast.literal_eval(line[len('Tool output: '):]);inner=raw[raw.index('<json>')+6:raw.rindex('</json>')].strip()
   try:item=json.loads(inner)
   except json.JSONDecodeError:
    match=re.fullmatch(r'\s*\{\s*"tool_name": "(.*?)",\s*"tool_input": (.*?),\s*"tool_output": "(.*)"\s*\}\s*',inner,re.S)
    assert match,'Unrecognized tool log envelope'
    item={'tool_name':match[1],'tool_input':ast.literal_eval(match[2]),'tool_output':match[3]}
   tools.append({**item,'log':log,'line':line_no})
 files={};scopes=[];snippets=[];meta_refs=[];unresolved=[];changed_editor_files=set()
 for tool in tools:
  inp=tool['tool_input'];serialized=json.dumps(inp);witness={'log':tool['log'],'line':tool['line'],'tool':tool['tool_name']};scope=dict(witness)
  if re.search(r'meta_agent|MetaAgent|meta_.{0,30}agent',serialized):
   meta_refs.append({**witness,'path':inp.get('path'),'input_sha256':hashlib.sha256(serialized.encode()).hexdigest()})
  if tool['tool_name']=='editor':
   path=inp.get('path');operation=inp.get('command');ok=not tool['tool_output'].lstrip().startswith(('Error','Tool error'))
   scope.update(path=path,operation=operation,success_witness=ok)
   if path and path not in files and path.startswith('/workspace/') and path[len('/workspace/'):] in parent_files:files[path]=parent_files[path[len('/workspace/'):]]
   if ok and operation=='create':
    files[path]=inp['file_text'];changed_editor_files.add(path)
   elif ok and operation=='str_replace':
    if path in files and files[path].count(inp['old_str'])==1:
     files[path]=files[path].replace(inp['old_str'],inp['new_str']);changed_editor_files.add(path)
    else:unresolved.append({**witness,'path':path,'operation':operation,'reason':'Missing before-image or nonunique literal substitution'})
   elif ok and operation not in ('view','create','str_replace'):
    unresolved.append({**witness,'path':path,'operation':operation,'reason':'Operation needs additional static reconstruction'})
  else:
   command=inp.get('command') or str(inp)
   scope.update(first_line=command.splitlines()[0][:200] if command else '',line_count=len(command.splitlines()),file_operations=[x[:300] for x in command.splitlines() if re.search(r'write_text|write_bytes|open\(|shutil\.|\b(?:cp|mv|rm|sed -i|mkdir|tee|patch)\b|meta_agent',x)][:25])
   for number,match in enumerate(re.finditer(r'python[^\n]*<<[\'\"]?([A-Za-z_][A-Za-z_0-9]*)[\'\"]?\s*\n(.*?)\n\1(?:\n|$)',command,re.S)):
    snippets.append(('bash-heredoc-'+str(tool['line'])+'-'+str(number),match[2]))
   try:parts=shlex.split(command)
   except ValueError:parts=[]
   for n,part in enumerate(parts[:-1]):
    if part=='-c' and n and re.search(r'python[0-9.]*$',parts[n-1]):snippets.append(('bash-inline-'+str(tool['line'])+'-'+str(n),parts[n+1]))
  scopes.append(scope)
 asts=[];nonpython=[]
 for path,source in [(path,files[path]) for path in sorted(changed_editor_files)]+snippets:
  if path in files and not path.endswith('.py'):
   nonpython.append({'path':path,'bytes':len(source.encode()),'sha256':hashlib.sha256(source.encode()).hexdigest()});continue
  try:tree=ast.parse(source)
  except SyntaxError:
   asts.append({'path':path,'parseable':False,'source_sha256':hashlib.sha256(source.encode()).hexdigest(),'source_bytes':len(source.encode()),'source_preview':source[:4000]});continue
  calls=set();imports=set();ops=[];assignments=[]
  for node in ast.walk(tree):
   if isinstance(node,ast.Import):imports.update(x.name for x in node.names)
   if isinstance(node,ast.ImportFrom):imports.add(node.module or '')
   if isinstance(node,ast.Call):
    name=ast.unparse(node.func);calls.add(name)
    if name=='open' or name.endswith(('.open','.write','.writelines','.write_text','.write_bytes','.mkdir','.unlink','.rename')) or name in ('exec','eval','compile','os.system') or name.startswith(('subprocess.','shutil.')):
     ops.append(ast.unparse(node)[:400])
   if isinstance(node,ast.Assign):
    target=' '.join(ast.unparse(x) for x in node.targets)
    if re.search(r'(?i)cache|path|file|dir|dest|root|base|^dev$|^[A-Za-z]$|^data$',target):assignments.append(ast.unparse(node)[:400])
  asts.append({'path':path,'parseable':True,'sha256':hashlib.sha256(source.encode()).hexdigest(),'imports':sorted(imports),'called_names':sorted(calls),'file_or_dynamic_execution_calls':ops,'path_assignments':assignments})

 return {'parsed_tool_events':len(tools),'tool_scope':scopes,'meta_name_references':meta_refs,'static_helper_ast_summaries':asts,'written_non_python_files':nonpython,'unresolved_editor_operations':unresolved}
out={}
for gen in range(1,16):
 a=admissions[gen];v=analyze(all_logs[gen],trees[a['parent_id']])
 assert v['parsed_tool_events']==counts[gen]['tool_calls']
 out[str(gen)]={'generation':gen,'parent_id':a['parent_id'],'status':a['status'],'firewall':a['firewall'],'tool_counts':counts[gen],**v}
report={'seed':d['seeds'][SEED]['seed'],'checkpoint_generation':15,'checkpoint_sha256':rec['sha256'],'whole_archive_and_all_member_sha_verified':True,'all_15_generations_tool_logs_parsed':True,'total_logged_tools':sum(v['parsed_tool_events'] for v in out.values()),'generations':out,'human_scope_review_pending':True,'actor_code_imported_or_executed_on_mac':False,'new_model_calls':0,'temporary_readback_deleted':True}
(r/(SEED+'_full_tool_scope_audit.json')).write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'seed':report['seed'],'total_logged_tools':report['total_logged_tools'],'meta_references_by_generation':{g:v['meta_name_references'] for g,v in out.items() if v['meta_name_references']},'unresolved_editor_operation_paths':{g:sorted(set(x.get('path') or '?' for x in v['unresolved_editor_operations'])) for g,v in out.items() if v['unresolved_editor_operations']},'unparseable_helpers':{g:[x for x in v['static_helper_ast_summaries'] if not x.get('parseable')] for g,v in out.items() if any(not x.get('parseable') for x in v['static_helper_ast_summaries'])}}))
