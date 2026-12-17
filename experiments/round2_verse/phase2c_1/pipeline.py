"""Seed-scoped controller for 1B rehearsal. No paid transport or automatic unlock."""
import ast
import shutil
from .history import plan, scope, PUBLIC
from .engine import resume, digest_tree, Remote
from .audit import security_audit
from .isolation import audit_text
from .policy import *
from .rounds import SEEDS


def check_h(root,protected,answers):
    digest_tree(root)
    allowed={'system_prompt.md','workflow.md','memory.md','tool_notes.md','harness_code/hooks.py'}
    for p in root.rglob('*'):
        if p.is_dir():
            continue
        rel=p.relative_to(root).as_posix()
        if rel not in allowed and not (rel.startswith(('skills/','tool_notes/','middleware/','subagents/')) and rel.endswith('.md')):
            raise PermissionError('Unreviewed executor path')
        if p.stat().st_size>(65536 if p.suffix=='.py' else 32768):
            raise PermissionError('Oversized candidate')
        text=p.read_text()
        if p.suffix=='.py':
            ast.parse(text)
        alias='teacher_code/hooks.py' if p.suffix=='.py' else 'notes.md'
        if audit_text(alias,text,protected,answers) or any(v in rel for v in protected):
            raise PermissionError('Candidate security violation')


def clean_seed(source,target):
    if source.is_symlink():
        raise PermissionError('Invalid seed')
    if not target.exists():
        shutil.copytree(source,target,symlinks=True,ignore=shutil.ignore_patterns('.git'))
    expected=[p for p in source.rglob('*') if '.git' not in p.relative_to(source).parts]
    if len(expected)!=len(list(target.rglob('*'))):
        raise PermissionError('Seed membership changed')
    digest_tree(target)
    for p in expected:
        q=target/p.relative_to(source)
        if p.is_symlink() or not q.exists() or p.is_dir()!=q.is_dir() or (p.stat().st_mode&0o777)!=(q.stat().st_mode&0o777):
            raise PermissionError('Seed type or mode drift')
        if p.is_file() and digest(p.read_bytes())!=digest(q.read_bytes()):
            raise PermissionError('Seed bytes changed')
    return target


class ScopedRoles:
    """Keep the model-facing training capability separate from validation."""
    offline=True

    def __init__(self,roles,train,validation,protected,answers):
        if getattr(roles,'offline',None) is not True:
            raise PermissionError('Offline fixtures only')
        self.adapter=roles
        self.initialize=roles.initialize
        self.train=frozenset(train)
        self.validation=frozenset(validation)
        self.protected,self.answers=protected,answers

    def grader(self,case,scheduler):
        if case not in self.validation:
            raise PermissionError('Not a shared validation case')
        return self.adapter.grader(case,scheduler)

    def invoke(self,role,**kw):
        if role not in MODELS or kw['model']!=MODELS[role]:
            raise PermissionError('Role policy mismatch')
        if role=='executor' and kw['case'] not in self.validation|self.train:
            raise PermissionError('Outside this seed')
        if role=='optimizer':
            execute=kw['executor']
            h,g=kw['h'],kw['g']
            before=digest_tree(g)
            def training(case,candidate):
                if case not in self.train or candidate!=h:
                    raise PermissionError('Unscoped training replay')
                check_h(h,self.protected,self.answers)
                return execute(case,h)
            kw['executor']=training
            output=self.adapter.invoke(role,**kw)
            check_h(h,self.protected,self.answers)
            if digest_tree(g)!=before:
                raise PermissionError('Optimizer modified the outer asset')
            return output
        return self.adapter.invoke(role,**kw)


def rehearse(root,seed,h0,g0,score,roles,remote,capacity,interval,*,test_ids=(),banned_answers=()):
    verify(read(PUBLIC/'authorization.json'))
    if seed not in SEEDS or not getattr(roles,'offline',False):
        raise PermissionError('Source protocol locked')
    rows,split,_=plan()
    root=Path(root)/f'seed-{seed}'
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    h=clean_seed(Path(h0),root/'h0')
    g=clean_seed(Path(g0),root/'g0')
    train=split['seeds'][str(seed)]
    val=split['validation']
    protected=tuple(val+split['final_validation'])+tuple(test_ids)
    check_h(h,protected,banned_answers)
    if security_audit(g,validation_ids=protected,banned_answers=banned_answers):
        raise PermissionError('Unsafe initial coach')
    scoped=ScopedRoles(roles,train,val,protected,banned_answers)
    return resume(root/'commits',seed,split,h,g,score,scoped,remote,capacity,interval,
                  test_ids=test_ids,banned_answers=banned_answers)
