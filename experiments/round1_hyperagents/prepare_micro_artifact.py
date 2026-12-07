"""Package only a two-generation Stage1A driver and untouched upstream I0."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
from infra.oss import BUCKET, PREFIX, sign

ROOT=Path(__file__).resolve().parents[2]
SOURCE=ROOT/'experiments/round1_hyperagents'
SHA='59a68f672dfb92c74aeb7e61535d776fb36e172d'


SELECTOR_HEADER='''import json,math,random,sys
from pathlib import Path
import numpy as np
state=json.loads(Path(sys.argv[1]).read_text())
nodes=state['nodes']
rng=random.Random(42)
if state.get('rng_state'):
    value=state['rng_state']; rng.setstate((value[0],tuple(value[1]),value[2]))
random=rng
def is_starting_node(genid): return genid=='initial'
def get_node_metadata_key(output,genid,key): return nodes[genid]['valid']
def get_parent_genid(output,genid): return nodes[genid]['parent']
def get_domain_splits(domain): return ['train','val']
def get_saved_score(domain,output,genid,split='val',type='max'):
    score=nodes[genid]['val']
    return None if score is None else score*(0.1 if genid=='initial' else 1.0)
'''
SELECTOR_FOOTER='''
parent=select_parent(list(nodes),'.',['paper_review'],method='score_child_prop')
Path(sys.argv[2]).write_text(json.dumps({'parent_id':parent,'rng_state':rng.getstate(),
    'method':'score_child_prop','edit_select_parent':False}))
'''


def main():
    p=argparse.ArgumentParser(); p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--revision',default='r1'); args=p.parse_args()
    if not args.revision.replace('-','').isalnum(): raise ValueError('Invalid revision')
    plan=json.loads(args.plan.read_text())
    target=args.plan.parent/('micro-artifact-'+args.revision); target.mkdir(exist_ok=False)
    for name in ('micro_driver.py','coach_runner.py','solver_runner.py','rpc_gateway.py','firewall.py',
                 'eval_access_watch.py','validate_candidate.py','tool_limits.py','sdk_transport.py','edit_policy.py','textbook_coach.py'):
        shutil.copyfile(SOURCE/name,target/name)
    meta=subprocess.check_output(['git','-C',str(ROOT/'external/HyperAgents'),'show',SHA+':meta_agent.py'])
    (target/'official_meta_agent.py').write_bytes(meta)
    text=subprocess.check_output(['git','-C',str(ROOT/'external/HyperAgents'),'show',SHA+':utils/gl_utils.py'],text=True)
    node=next(n for n in ast.parse(text).body if isinstance(n,ast.FunctionDef) and n.name=='select_parent')
    selector=ast.get_source_segment(text,node)
    (target/'selector.py').write_text(SELECTOR_HEADER+'\n'+selector+'\n'+SELECTOR_FOOTER)
    manifest={'stage':'1A','generations':2,'samples':5,'seed':42,'upstream_commit':SHA,
              'official_meta_sha256':hashlib.sha256(meta).hexdigest(),
              'selector_function_sha256':hashlib.sha256(selector.encode()).hexdigest(),
              'files':{file.name:hashlib.sha256(file.read_bytes()).hexdigest() for file in target.iterdir()}}
    (target/'manifest.json').write_text(json.dumps(manifest,indent=2))
    archive=args.plan.parent/('micro-driver-'+args.revision+'.tar.gz')
    with tarfile.open(archive,'w:gz') as tar:
        for file in sorted(target.iterdir()): tar.add(file,arcname=file.name)
    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
    key=PREFIX+'assets/'+digest+'/stage1a-micro-driver.tar.gz'
    transfer={'asset_object':'oss://'+BUCKET+'/'+key,'asset_sha256':digest,
              'control':{'stage':'1A','action':'run_micro','generations':2,'samples':5,
                         'asset_sha256':digest,'asset_get':sign('GET',key)}}
    output=args.plan.parent/'private-micro-transfer.json'
    output.write_text(json.dumps(transfer)); output.chmod(0o600)
    print(json.dumps({'status':'prepared_not_dispatched','archive':str(archive),'sha256':digest,
                      'generations':2,'samples':5,'contains_long_lived_credentials':False}))


if __name__=='__main__': main()
