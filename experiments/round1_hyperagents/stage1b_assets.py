"""Static asset attribution only: never import or execute an evolved module."""
import ast
from pathlib import Path,PurePosixPath
import json


def semantic(data,name):
    if data is None:return None
    text=data.decode('utf-8')
    if name.endswith('.py'):
        node=ast.parse(text)
        for part in ast.walk(node):
            body=getattr(part,'body',None)
            if isinstance(body,list) and body and isinstance(body[0],ast.Expr) and isinstance(body[0].value,ast.Constant) and isinstance(body[0].value.value,str):
                part.body=body[1:]
        return ast.dump(node,include_attributes=False)
    if name.endswith('.json'):return json.dumps(json.loads(text),sort_keys=True)
    return text.strip()


def dependency_closures(tree):
    files=set(tree);modules={}
    for name in files:
        if name.endswith('.py'):
            module=name[:-3].replace('/','.')
            if module.endswith('.__init__'):module=module[:-9]
            modules[module]=name
    edges={name:set() for name in files};dynamic=[]
    for name,(data,mode) in tree.items():
        if not name.endswith('.py'):continue
        node=ast.parse(data.decode());package=name.rsplit('/',1)[0].replace('/','.') if '/' in name else ''
        def add_module(value):
            parts=value.split('.')
            for end in range(1,len(parts)+1):
                module='.'.join(parts[:end])
                if module in modules:edges[name].add(modules[module])
        for part in ast.walk(node):
            if isinstance(part,ast.Import):
                for alias in part.names:add_module(alias.name)
            elif isinstance(part,ast.ImportFrom):
                base=part.module or ''
                if part.level:
                    prefix=package.split('.') if package else []
                    base='.'.join(prefix[:len(prefix)-part.level+1]+([base] if base else []))
                add_module(base)
                for alias in part.names:add_module(base+'.'+alias.name)
            elif isinstance(part,ast.Call):
                func=part.func
                callee=func.attr if isinstance(func,ast.Attribute) else func.id if isinstance(func,ast.Name) else ''
                if callee in ('import_module','__import__'):
                    if part.args and isinstance(part.args[0],ast.Constant) and isinstance(part.args[0].value,str):add_module(part.args[0].value)
                    else:dynamic.append(name)
                if callee in ('open','Path','read_text','read_bytes','read_file','load_file'):
                    for arg in part.args:
                        if isinstance(arg,ast.Constant) and isinstance(arg.value,str):
                            path=arg.value.removeprefix('/workspace/').removeprefix('/initial/').removeprefix('./')
                            if path in files:edges[name].add(path)
    def closure(root):
        reached=set();pending=[root]
        while pending:
            name=pending.pop()
            if name in reached:continue
            reached.add(name);pending.extend(edges.get(name,()))
        return reached
    return closure('task_agent.py'),closure('meta_agent.py'),sorted(set(dynamic))


def classify(baseline,candidate):
    task,meta,dynamic=dependency_closures(candidate)
    changed=sorted(n for n in baseline.keys()|candidate.keys() if baseline.get(n)!=candidate.get(n))
    groups={'task_side':[],'meta_side':[],'shared_runtime':[]};meaningful_meta=[];uncertain=[]
    for name in changed:
        if name=='task_agent.py':group='task_side'
        elif name=='meta_agent.py':group='meta_side'
        elif PurePosixPath(name).parts[0] in ('utils','agent'):group='shared_runtime'
        elif name in meta and name not in task:group='meta_side'
        elif name in task and name not in meta:group='task_side'
        else:
            group='shared_runtime'
            if name not in meta and name not in task:uncertain.append(name)
        groups[group].append(name)
        explicit_meta=name=='meta_agent.py' or (name in meta and name not in task)
        before=baseline.get(name);after=candidate.get(name)
        if explicit_meta and semantic(before[0] if before else None,name)!=semantic(after[0] if after else None,name):
            meaningful_meta.append(name)
    assert sorted(sum(groups.values(),[]))==changed
    return {'groups':groups,'changed_files':changed,'explicit_meta_semantic_files':meaningful_meta,
            'eligible_explicit_meta_change':bool(meaningful_meta),'unattributed_auxiliary_files':uncertain,
            'dynamic_import_modules':dynamic,'shared_runtime_only_is_not_meta_self_modification':True}
