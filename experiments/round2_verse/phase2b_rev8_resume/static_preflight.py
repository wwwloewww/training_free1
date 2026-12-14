"""Local AST/naming/path/config checks only; never imports experiment modules."""
from pathlib import Path
import ast
import hashlib
import json
import re
import time


def check(here,bundle=None):
    here=Path(here);config=json.loads((here/'config.json').read_text())
    tree=ast.parse((here/'gate_policy.py').read_text())
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='validate_config')
    fixed=ast.literal_eval(fn.body[0].value)
    for name,value in fixed.items():
        if type(config.get(name)) is not type(value) or config[name]!=value:raise ValueError('Static configuration binding mismatch: '+name)
    assert config['substage_token_caps']=={'2B-0':0,'2B-1':4000000,'2B-2':5000000,'2B-3':11000000}
    for role in ('executor','optimizer','outer_meta'):
        assert re.fullmatch(r'[a-z0-9][a-z0-9-]{1,80}','phase2b-rev8-resume-17-'+role.replace('_','-'))
    coordinator=ast.parse((here/'coordinator.py').read_text())
    start=next(n for n in ast.walk(coordinator) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and isinstance(n.func.value,ast.Attribute) and isinstance(n.func.value.value,ast.Name) and n.func.value.value.id=='self' and n.func.value.attr=='runtime' and n.func.attr=='start')
    expected=ast.parse("'phase2b-rev8-resume-'+str(number)+'-'+role.replace('_','-')",mode='eval').body
    assert ast.dump(start.args[0])==ast.dump(expected),'Actual OCI naming expression differs from checked template'
    fixture=ast.parse((here/'fixture_cycle.py').read_text())
    fixture_dir=next(n.value.right.value for n in ast.walk(fixture) if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='job' for x in n.targets) and isinstance(n.value,ast.BinOp) and isinstance(n.value.left,ast.Name) and n.value.left.id=='out')
    socket_paths=[str(Path('/checkpoint/binary/train_package')/'output'/job/'actors'/(str(i).zfill(4)+'-'+role)/'socket/role.sock') for job in (fixture_dir,'real-job') for role in ('optimizer','executor','outer_meta') for i in (1,17)]
    assert all(len(x.encode())<108 for x in socket_paths),'AF_UNIX path exceeds Linux sun_path byte capacity'
    codec=ast.parse((here/'codec.py').read_text())
    literals={n.targets[0].id:ast.literal_eval(n.value) for n in codec.body if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('MESSAGE_CAPS','TURN_CAPS')}
    assert literals['MESSAGE_CAPS']==config['role_message_caps_including_system'] and literals['TURN_CAPS']==config['role_max_turns']
    files=[]
    for p in here.glob('*.py'):
        ast.parse(p.read_text(),filename=str(p));files.append({'file':p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
    rt=ast.parse((here/'runtime.py').read_text());sets={}
    for n in rt.body:
        if isinstance(n,ast.Assign) and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('COMMON_ROLE_FILES','EXTRA_ROLE_FILES'):
            sets[n.targets[0].id]=ast.literal_eval(n.value)
    if bundle is not None:
        bundle=Path(bundle);manifest=json.loads((bundle/'source-manifest.json').read_text())
        for name,sha in manifest['files'].items():
            assert not Path(name).is_absolute() and '..' not in Path(name).parts and not Path(name).name.startswith('private-')
            assert hashlib.sha256((bundle/name).read_bytes()).hexdigest()==sha
        for role,extra in sets['EXTRA_ROLE_FILES'].items():
            for name in sets['COMMON_ROLE_FILES']|extra:
                src=bundle/name if not name.startswith('verse/') else bundle/'patched'/name
                assert src.is_file() and not src.is_symlink(),str(src)
        private=json.loads((bundle/'private-offline.json').read_text())
        assert private['mode']=='phase2b_rev8_resume_architecture_tests' and private['hard_token_budget']==0 and private['model_calls_allowed'] is False
        assert (bundle/'worker.py').read_text()=='from phase2b_rev8_resume.test_worker import main\nraise SystemExit(main())\n'
    return {'passed':True,'scope':'AST/naming/path/config only; no experiment imports/execution','fixed_settings':len(fixed),'files':files,
            'bundle_checked':bundle is not None,'AF_UNIX_max_checked_path_bytes':max(len(x.encode()) for x in socket_paths),'model_keys_read':False,'model_calls':0,'checked_unix':time.time()}


def main():
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--bundle',type=Path);a=ap.parse_args()
    here=Path(__file__).parent;report=check(here,a.bundle)
    path=a.bundle.parent/'static-preflight.json' if a.bundle else here.parents[2]/'work/round2_verse/phase2b_rev8_resume/static-preflight-source.json'
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('passed','scope','fixed_settings','bundle_checked','model_keys_read')}))


if __name__=='__main__':main()
