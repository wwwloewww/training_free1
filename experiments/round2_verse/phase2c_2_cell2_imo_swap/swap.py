"""Trusted orchestration only. The actors receive allow-listed role files."""
from pins import *
import re,sys,threading,difflib,concurrent.futures
from collections import Counter
from isolation import tree_manifest,audit_asset,fresh_s0
from phase2b_rev8_resume.rev12_coordinator import Coordinator,tools_for,build_role_code,audit_harness
from phase2b_rev8_resume.runtime import RoleRuntime
from phase2b_rev8_resume.visibility import PROBES,scalar_feedback
from phase2b_rev8_resume.rev9_probes import Rev9ProbeFirewall
from phase2b_rev8_resume.imo_domain import IMOGradingAdapter,POINTS,normalized_label
from verse.evolution.hooks_runtime import load_hooks,BaseHooks
from trace_view import compact_trace
from lifetimes import validate
from meter import totals
import checkpoint

def tree(p):return tree_manifest(p)['tree_sha256']
def system(root,arm):
    common=(root/'neutral_optimizer_contract.txt').read_text()+read(root/PK/'micro_prompt_contracts.json')['inner_interface']
    common=common.rstrip()+'\nDomain: IMO grading. The executor sees one public JSON task, has no tools and must emit just one allowed label. Only system_prompt is active for executable hooks. Training probes show expected_label and correctness. Validation returns only exact_label_accuracy, valid_label_rate and normalized_MAE. Optimize exact_label_accuracy. At most two validation_aggregate calls, one replay, one ablation and one substitution per round.\n'
    g=root/'coaches'/arm
    assert identity(g)==read(root/'trees.json')[ARM.index(arm)] and not audit_asset(g)
    src=(g/'teacher_code/hooks.py').read_text()
    wired=(load_hooks(src,max_chars=65536) if src else BaseHooks()).system_prompt(common)
    assert wired.startswith(common) and len(wired.encode())-len(common.encode())==(0,2231,329)[ARM.index(arm)]
    return common,wired
def signals(root,text):
    note=(root/'coaches'/ARM[1]/'notes.md').read_text()
    repos=re.findall(r'(\w+)\s+[a-f0-9]{3,}…',note)
    assert len(set(repos))==3
    terms=r'pytest|git\s+diff|\bbash\b|\bshell\b|/testbed|\bpatch\w*|turn\s+25|loop[_ -]cap|truncat\w*|\bswe\b|\brepo(?:sitory)?\b|(?P<source>\b(?:'+'|'.join(map(re.escape,repos))+r')\b)'
    matches=list(re.finditer(terms,text,re.I))
    n=sum(len(m[0].encode()) for m in matches)
    return dict(hits=len(matches),source_hits=sum(m['source'] is not None for m in matches),hit_bytes=n,total_bytes=len(text.encode()),share=n/max(1,len(text.encode())))
def edits(old,new):
    diff=[];added=[]
    for name in sorted(set(tree_manifest(old)['files'])|set(tree_manifest(new)['files'])):
        def lines(folder):return (folder/name).read_text().splitlines(True) if (folder/name).is_file() else []
        a,b=lines(old),lines(new)
        diff.extend(difflib.unified_diff(a,b,fromfile='before/'+name,tofile='after/'+name))
        for op,_,_,i,j in difflib.SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
            if op in ('insert','replace'):added.extend(b[i:j])
    return ''.join(diff),''.join(added)
def feedback(domain,k,raw):
    if domain.roles.get(k)!='imo_swap_train':raise PermissionError()
    label=normalized_label(raw);expected=normalized_label(domain.rows[k]['Reward'])
    return dict(raw_output=raw,normalized_label=label,valid=label in POINTS,correct=label==expected,expected_label=expected)
def legal(p):
    if p.is_symlink() or any(x.is_symlink() or '.git' in x.relative_to(p).parts or not (x.is_dir() or x.is_file()) for x in p.rglob('*')) or audit_harness(p):raise PermissionError('illegal candidate')
def candidate(p,d,name,args):
    legal(p);shutil.copytree(p,d)
    iv=args.get('intervention') or {}
    change=dict(args.get('edits') or {})
    if name=='training_substitute':change.update(iv.get('files',{}))
    if name=='training_ablate':change.update({k:'' for k in iv.get('paths',[])})
    for k,v in change.items():
        if not isinstance(v,str) or not isinstance(k,str) or not re.fullmatch(r'(?:[\w-]+/)*[\w-]+\.(?:md|py)',k):raise PermissionError('edit')
        (d/k).parent.mkdir(exist_ok=True,parents=True)
        (d/k).write_text(v)
    legal(d)
def delta(v,base):return {k:v[k]-base[k] for k in base}
def gate(v):return v['valid_label_rate']>=.95 and 0<v['exact_label_accuracy']<1

class Rails(Coordinator):
    def __init__(self,job,root,broker,seed,arm,domain,ids,stage):
        self.root=job;self.broker=broker;self.seed=seed;self.s0=tree_manifest(seed)
        assert tree(seed)==S0
        self.domain=domain;self.train,self.val=ids;self.stage=stage
        self.g=shutil.copytree(root/'coaches'/arm,job/'g')
        self.expected_g=tree_manifest(self.g)
        self.s0_by_domain={'imo_grading':(seed,self.s0)}
        self.proposal=job/'h'
        self.firewall=Rev9ProbeFirewall(*ids);self.probe_success=set();self.probes=[];self.submitted=False
        self.lock=threading.RLock();self.active_runs={};self.records=[];self.serial=0
        self.role_code={'optimizer':build_role_code(job,'optimizer',root,None)}
        self.imo_role_code=build_role_code(job,'executor',root,None,imo_only=True)
        self.host_pid_namespace=os.readlink('/proc/self/ns/pid')
        shutil.copyfile(root/'engine-config.json',job/'engine-config.json')
        self.runtime=RoleRuntime(job)
    def batch(self,keys,h,tag):
        def single(k):
            self.broker.guard()
            try:
                view=self.domain.public_task(k).serialize()
                value=self._actor('executor',dict(domain='imo_grading',task_view=view,wall_seconds=600),harness=h)
                assert value['turns']==1
                return value['answer']
            except BaseException as e:self.broker.stop(e);raise
        with concurrent.futures.ThreadPoolExecutor(6) as pool:pred=dict(zip(keys,pool.map(single,keys)))
        result=self.domain.grade_many(keys,pred)
        assert result['n']==len(keys) and result['grader_llm_calls']==0
        write(self.stage/(tag+'.json'),dict(keys=keys,raw=pred,grade=result,expected={k:self.domain.rows[k]['Reward'] for k in keys}))
        return scalar_feedback(self.domain.validation_feedback(result)),pred
    def _tool(self,role,name,args,episode):
        self.broker.guard()
        try:
            if role!='optimizer' or self.submitted:raise PermissionError()
            if name=='submit_proposal':
                legal(self.proposal)
                if args or not {'training_replay','training_fix_probe','validation_aggregate'}<=self.probe_success or tree(self.proposal) in (S0,self.parent):raise ValueError('nonempty candidate required')
                self.submitted=tree(self.proposal)
                return dict(accepted=True,candidate_tree_sha256=self.submitted)
            if name not in PROBES:raise PermissionError()
            if sum(x['name']==name for x in self.firewall.calls)>=self.firewall.LIMITS[name]:raise ValueError('quota')
            self.firewall.accept(name,args)
            tag='probe'+str(len(self.probes))
            d=self.stage/tag
            candidate(self.proposal,d,name,args)
            val=name=='validation_aggregate'
            keys=self.val if val else [args['task_id']]
            metrics,pred=self.batch(keys,d,tag)
            answer=metrics if val else feedback(self.domain,keys[0],pred[keys[0]])
            self.probes.append(dict(name=name,tree=tree(d),n=len(keys),metrics=metrics))
            self.probe_success.add(name)
            return answer
        except ValueError as e:
            if str(e) in ('quota','nonempty candidate required'):raise
            self.broker.stop(e);raise
        except BaseException as e:self.broker.stop(e);raise
    def optimize(self,root,arm,r,state):
        common,wired=system(root,arm)
        self.broker.wired=sha(wired.encode())
        self.parent=tree(self.proposal)
        body=dict(round=r,aggregate_history=state['history'],training_failures=state['examples'],training_task_ids=self.train)
        actor=self._actor('optimizer',dict(arm='I0_aware_verse',self_edit=False,wall_seconds=21600,system_prompt=common,wired_sha=self.broker.wired,user_prompt=json.dumps(body),tools=tools_for('optimizer')))
        self.broker.guard()
        assert self.submitted==tree(self.proposal) and actor['submitted']
        return ''.join(r['response'].get('reasoning_content') or '' for r in actor['records'])
def examples(domain,pred):
    result=[]
    for k,raw in pred.items():
        f=feedback(domain,k,raw)
        if not f['correct']:
            result.append(dict(task_id=k,task_view=domain.public_task(k).serialize(),error='wrong' if f['valid'] else 'invalid',trace=compact_trace([dict(role='assistant',content=raw)])))
        if len(result)==3:break
    return result

def step(co,root,arm,r,previous,state,seed):
    h=co.proposal;fresh_s0(previous,h,tree_manifest(previous))
    reason=co.optimize(root,arm,r,state) if r else ''
    legal(h)
    before=tree(h)
    diff,new=edits(previous,h)
    (co.stage/'candidate.diff').write_text(diff)
    shutil.copytree(h,co.stage/'candidate')
    tr,pred=co.batch(co.train,h if r else None,'formal_train')
    val,_=co.batch(co.val,h if r else None,'formal_validation')
    assert tree(h)==before and tree(seed)==S0 and tree_manifest(co.g)==co.expected_g
    accept=bool(r and val['exact_label_accuracy']>state['best']['exact_label_accuracy'])
    retained=shutil.copytree(h if accept or not r else previous,co.stage/'retained')
    if accept or not r:state.update(best=val,examples=examples(co.domain,pred))
    if not r:state['base']=val
    state['history'].append(dict(generation=r,training_aggregate=tr,validation_aggregate=val,retained=state['best'],admitted=accept))
    bleed=dict(new_h=signals(root,new),reasoning=signals(root,reason),invalid_labels=round((1-val['valid_label_rate'])*len(co.val)),valid_drop=val['valid_label_rate']<state['base']['valid_label_rate'])
    return dict(arm=arm if r else 'S0',generation=r,train=tr,validation=val,admitted=accept,retained=state['best'],delta=delta(val,state['base']),retained_delta=delta(state['best'],state['base']),probes=co.probes,
        validated_before_submit=any(x['tree']==before and x['name']=='validation_aggregate' for x in co.probes),candidate_tree=before,retained_tree=tree(retained),bleed=bleed)
