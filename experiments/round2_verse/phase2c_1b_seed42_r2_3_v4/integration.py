"""Wire ACKs before signing a NEW staged bundle. Never modify an archived run."""
from pathlib import Path
from ..phase2c_1b_seed42_r2_3_v3.cloud_ack import TOOL_SHA,require
from ..phase2c_1b_seed42_r2_3_v2 import control as old

def sign_ack_paths(s,cfg,prefix,ttl=86400):
    require(prefix.startswith(old.SCOPE.rstrip('/').rsplit('/',1)[0]+'/'+Path(__file__).parent.name+'/'))
    require('..' not in prefix.split('/') and prefix.endswith('/') and 0<ttl<=86400)
    tool=old.SCOPE.split('phase2c_1b_seed42')[0]+'phase2b/storage-tools/'+TOOL_SHA+'/ossutil64'
    cfg['tool_get']=s.sign_url('GET',tool,ttl)
    require(set(cfg['grades'])=={f's{i:03d}' for i in range(80)} and set(cfg['rounds'])==set(old.LABELS))
    def point(spec,key,ack):
        headers={'Content-Type':'application/octet-stream','x-oss-forbid-overwrite':'true'}
        spec.update(get=s.sign_url('GET',prefix+key,ttl),put=s.sign_url('PUT',prefix+key,ttl,headers=headers),
                    ack=s.sign_url('GET',prefix+ack,ttl),ack_put=s.sign_url('PUT',prefix+ack,ttl,headers=headers))
    for slot,spec in cfg['grades'].items():
        point(spec,'grades/'+slot+'.bin','grade-acks/'+slot+'.json')
    for label,spec in cfg['rounds'].items():
        key='checkpoints/'+label+'/evidence.tar.gz'
        point(spec,key,key+'.ack')

def wire(bundle):
    bundle=bundle.resolve()
    require(bundle.is_relative_to(old.WORK.with_name(Path(__file__).parent.name).resolve()))
    require(not (bundle/'source-manifest.json').exists())
    for name in ('backend.py','evolve.py','checkpoints.py'):
        f=bundle/name
        require(not f.is_symlink() and f.is_file() and f.read_bytes()==(old.LOCAL/name).read_bytes())
    with (bundle/'cloud_ack.py').open('xb') as f:
        f.write((old.LOCAL.with_name('phase2c_1b_seed42_r2_3_v3')/'cloud_ack.py').read_bytes())
    old.replace(bundle/'backend.py','from checkpoints import grade_ack','from cloud_ack import grade_ack')
    old.replace(bundle/'backend.py','lambda k,data:grade_ack(spec,data)',
                "lambda k,data:grade_ack(dict(spec,images=[env.image]),data)")
    old.replace(bundle/'evolve.py','from checkpoints import inspect,LABELS,changes,commit',
                'from checkpoints import inspect,LABELS,changes\nfrom cloud_ack import commit')
    old.replace(bundle/'evolve.py','def run(root,out,cfg,progress):',"""def run(root,out,cfg,progress):
    import tempfile
    from cloud_ack import install
    with tempfile.TemporaryDirectory() as tmp:
        tool=install(cfg['tool_get'],tmp)
        for spec in [*cfg['grades'].values(),*cfg['rounds'].values()]:
            spec['tool']=str(tool)
        from bridge import start
        return start(root,out,cfg,progress)

def legacy_preflight_fixture(root,out,cfg,progress):""")

    from .audit_rule import patch
    patch(bundle/'isolation.py')
    old.replace(bundle/'transactions.py','if restored != (round_number==1):',
        "if restored != (round_number <= getattr(runtime,'restored_rounds',1)):")
    old.replace(bundle/'transactions.py','Exactly R1 must already exist','Wrong checkpoint prefix')
