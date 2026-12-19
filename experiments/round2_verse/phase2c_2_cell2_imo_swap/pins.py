"""Input trust anchors. The only checkpoint members read belong to the frozen teacher."""
from pathlib import Path
import json,hashlib,tarfile,os,shutil
NAME='phase2c_2_cell2_imo_swap'
BASE='7285649dd179e568e3fece6529499b9145fe8d1d'
PRIOR='e6c5e2699a14c23ae55bbcaee0d9d02876bc9018a53fef896bdf94651f57a760'
ARCHIVE='7d32dfb13ce3e5bc0fd21725528d40d677364270ed7d9f2b139fced735e849f1'
ARM=('G0_neutral','G3_swe_frozen','I_textbook_generic')
CAPS={'micro':50000,'S0':2500000,**dict.fromkeys(ARM,7000000)}
TOTAL=25000000
G0='3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d'
G3='7847de8802bf41664bdb533c3a3232d59880f97e2d31e324535ac4e4e3c33d14'
S0='3ff0b8b883ec64c45ee845bd8dbde937ade9f05db00a40f6e6818434647cd29d'
CSV=['b9fde082ac71974ebc922dcfe2df1aa5183ec9fce9ce8f3939f901f04852c53d','9db81376b07c47b1929df92f99ec2affe6469852be60a508a3a6c26d9854d251']
AUTH=dict(stage1c_authorized=False,verse_full_evolution_authorized=False,phase2c_1_evolution_authorized=False,phase2c_2_cell2_imo_swap_authorized=True,sealed_test_model_eval_authorized=False,seed=42,domain='imo_grading',arms=list(ARM),outer_meta=False,total=TOTAL,subcaps=CAPS)
PK='phase2b_rev8_resume'
def sha(b):return hashlib.sha256(b).hexdigest()
def read(p):return json.loads(Path(p).read_bytes())
def write(p,obj):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    tmp.replace(p)
def identity(root):
    return sha(json.dumps({str(p.relative_to(root)):[p.stat().st_mode&511,sha(p.read_bytes()) if p.is_file() else None] for p in root.rglob('*')},sort_keys=True).encode())
def check(root):
    for path,h in read(root/'pins.json').items():assert sha((root/path).read_bytes())==h,path
    assert read(root/'frozen-s0-imo-manifest.json')['tree_sha256']==S0
    plan=read(root/'imo_input_restore_plan.json')
    assert [v['archived_sha256'] for v in plan['allowed_members']]==CSV
    assert plan['source_archive']['sha256']=='4f68a140f6773354974df7f11e416b5db3e09ffc93f641bbb03912840c7efe3a'
    assert read(root/'authorization.json')==AUTH
def coaches(root,cp,dest):
    assert sha(cp.read_bytes())==ARCHIVE
    a,b,c=[dest/k for k in ARM]
    for d in (a,b,c):
        d.mkdir(parents=True);d.chmod(0o755)
    for k in ('teacher_code','skills'):
        (a/k).mkdir();(a/k).chmod(0o755)
    for k in ('notes.md','prompt.md','search.md','teacher_code/hooks.py'):
        (a/k).touch();(a/k).chmod(0o644)
    with tarfile.open(cp) as t:
        for m in t:
            if not m.name.startswith('state/g/'):continue
            rel=Path(m.name).relative_to('state/g')
            assert '..' not in rel.parts
            p=b/rel
            if m.isdir():p.mkdir()
            else:
                assert m.isfile()
                p.write_bytes(t.extractfile(m).read())
            p.chmod(m.mode)
    assert identity(a)==G0 and identity(b)==G3
    shutil.copytree(a,c,dirs_exist_ok=True)
    text=(root/'generic_coach.txt').read_text()
    assert len(text.encode())==329
    (c/'prompt.md').write_text(text)
    (c/'teacher_code/hooks.py').write_text('class Hooks(BaseHooks):\n    def system_prompt(self, base):\n        return base + '+repr(text)+'\n')
    return [identity(d) for d in (a,b,c)]
def make_seed(root,dest):
    from phase2b_rev8_resume.rev12_domains import IMO_BASE_PROMPT
    from isolation import tree_manifest
    spec=read(root/'frozen-s0-imo-manifest.json')
    dest.mkdir();dest.chmod(spec['root_mode'])
    for name,mode in spec['directories'].items():
        (dest/name).mkdir();(dest/name).chmod(mode)
    for k,v in spec['files'].items():
        (dest/k).write_text(IMO_BASE_PROMPT if k=='system_prompt.md' else '')
        (dest/k).chmod(v['mode'])
    assert tree_manifest(dest)==spec
    return spec
ORIGINAL=AUTH
# Missing final ledger. Keep the entire legacy G0 cap outside the new event table.
OLD_G0=ORIGINAL['subcaps'][ARM[0]]
OBSERVED_G0=104765
REMAINING=TOTAL-OLD_G0-673844
NEW_ARM_LIMIT=5775385
CAPS={**ORIGINAL['subcaps'],**dict.fromkeys(ARM,NEW_ARM_LIMIT)}
AUTH=dict(ORIGINAL,subcaps=CAPS,prior_g0_charge=OLD_G0,prior_g0_heartbeat=OBSERVED_G0,
          unverified_reserve=OLD_G0-OBSERVED_G0,prior_final_usage=None,
          restored_s0_calls=102,restored_tokens=673844,paid_resume_enabled=NEW_ARM_LIMIT>0)
