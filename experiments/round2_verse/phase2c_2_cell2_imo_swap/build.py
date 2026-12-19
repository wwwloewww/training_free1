"""Build the allow-listed Linux payload from the verified Rev12 snapshot."""
from pins import *
import sys,subprocess
D=Path(__file__).resolve().parent
ROOT=D.parents[2]
sys.path.insert(0,str(ROOT))
from experiments.round2_verse.phase2c_1b_seed42_r2_3_v4.audit_rule import patch
P=ROOT/'results/round2_verse'/NAME
P=P/'resume'
T=Path('/private/tmp/imo-resume-7285649')
B=T/'bundle'
SOURCE=ROOT/'work/round2_verse/phase2b_rev12/verse-rev12-zero-v1/bundle'
V=D.parent/'phase2c_1b_seed42_r2_3_v2'
def baseline():
    for ref in ['HEAD','origin/main']:
        assert subprocess.check_output(['git','rev-parse',ref]).decode().strip()==BASE
    old=P.parent.parent/'phase2c_1b_seed42_r1_3_forensics'
    assert sha((old/'delivery_archive.json').read_bytes())==PRIOR
    assert read(old/'g_evolution_anatomy.json')['hooks'][3]['rule_bytes']==2231
    assert sha((T/'r3.gz').read_bytes())==ARCHIVE
    assert sha((T/'old.gz').read_bytes())==read(P.parent/'delivery_archive.json')['sha256']=='0420fac610e0e4622ffad0706ef27bfd3bdf559077840767ebf3b23937c09bc7'
    with tarfile.open(T/'old.gz') as prior:
        status=json.load(prior.extractfile('last-heartbeat.json'))
        assert status['api_tokens']==673844+OBSERVED_G0 and status['model_api_calls']==109
        assert status['substage_tokens'][ARM[0]]==OBSERVED_G0 and status['unknown_requests']==0
    for k,h in read(D/'pins.json').items():
        p=P.parent.parent/'phase2b_rev12'/k if k in ('generic_coach.txt','frozen-s0-imo-manifest.json') else SOURCE/k
        assert sha(p.read_bytes())==h,k
        if k.startswith(PK+'/'):assert sha((D.parent/k).read_bytes())==h
    assert (SOURCE/PK/'imo_domain.py').read_bytes()==(D.parent/PK/'imo_domain.py').read_bytes()
def replace(path,a,b):
    text=path.read_text()
    assert text.count(a)==1,a
    path.write_text(text.replace(a,b))
def build():
    baseline()
    assert not (T/'intent.json').exists()
    write(P/'authorization.json',AUTH)
    b=B
    if b.exists():shutil.rmtree(b)
    b.mkdir()
    old=os.umask(0o022)
    try:
        files='cluster.json setup_rootless.py engine_ns.py containers-stage1a.conf Dockerfile.offline evidence.py isolation.py frontend_bridge.py abc.schema.json neutral_optimizer_contract.txt imo_input_restore_plan.json infra/proxy/request_bounds.py patched/verse/__init__.py patched/verse/workspace.py patched/verse/evolution/hooks_runtime.py'.split()
        files+=[PK+'/'+n+'.py' for n in '__init__ budget broker codec codec_core native_streaming model_policy gate_policy rev12_actor rev12_coordinator rev12_domains visibility rev9_probes rpc pid_isolation runtime g_loader imo_domain restore_imo_inputs credential_envelope'.split()]
        files+=[PK+'/micro_prompt_contracts.json']
        for k in set(files)|set(read(D/'pins.json')):
            src=P.parent.parent/'phase2b_rev12'/k if k in ('generic_coach.txt','frozen-s0-imo-manifest.json') else SOURCE/k
            (b/k).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(src,b/k)
        for p in [D/'pins.json',P/'authorization.json',V/'lifetimes.py',V/'trace_view.py',V.parent/'phase2c_1b_seed42_r2_3_v3/cloud_ack.py']+list(D.glob('*.py')):
            if p.name not in ('check_transport.py','control.py','build.py','collect.py','test_swap.py','pytest_local.py'):shutil.copyfile(p,b/p.name)
        check(b)
        hashes=coaches(b,T/'r3.gz',b/'coaches')
        write(b/'trees.json',hashes)
        patch(b/'isolation.py')
        setup=b/'setup_rootless.py'
        replace(setup,"'--isolation=chroot','--network=host'","'--isolation=oci','--network=none'")
        marker="        info=json.loads(pod('nonroot_engine_info'"
        replace(setup,marker,"""        conf=ROOT/'containers-stage1a.conf'
        assert not conf.is_symlink()
        conf.chmod(0o644)
        summary['engine_config_mode']=format(conf.stat().st_mode & 0o777,'04o')
        call('engine_config_readable',['runuser','-u',username,'--','test','-r',str(conf)])
"""+marker)
        replace(b/'phase2b_rev8_resume/runtime.py',"'HF_HUB_OFFLINE=1'", "'T2E_EPISODE_WALL_S=3300','-e','HF_HUB_OFFLINE=1'")
        actor=b/'phase2b_rev8_resume/rev12_actor.py'
        coord=actor.with_name('rev12_coordinator.py')
        replace(actor,'def main():','def main():\n    started_ns=time.monotonic_ns()')
        helper="""def persist_start(folder,identity,started):
    data={k:identity[k] for k in ('role','uid','pid','visible_pids','pid_namespace')}
    data['container_started_monotonic_ns']=started
    temp=folder/'actor_start.tmp'
    with temp.open('x') as f:
        json.dump(data,f)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(folder/'actor_start.json')

"""
        replace(actor,'def main():',helper+'def main():')
        marker="    result={'identity':identity"
        replace(actor,marker,"    persist_start(Path('/output'),identity,started_ns)\n"+marker)
        last="        Path('/output/actor_result.json').write_text"
        replace(actor,last,"""        times=dict(container_started_monotonic_ns=started_ns,container_exited_monotonic_ns=time.monotonic_ns())
        identity.update(times)
        result.update(times)
"""+last)
        save="                self.records.append(record)"
        replace(coord,save,"""                record.update(host_started_monotonic_ns=lifecycle['started_monotonic_ns'],
                              host_exited_monotonic_ns=lifecycle['exited_monotonic_ns'])
                start_file=output/'actor_start.json'
                record['start_receipt']=json.loads(start_file.read_text()) if start_file.is_file() else None
                for field in ('container_started_monotonic_ns','container_exited_monotonic_ns'):
                    record[field]=result.get(field) if result else None
"""+save)
        replace(coord,"if domain=='imo_grading' and harness is not None:raise PermissionError('IMO requires its isolated neutral S0')","if role=='executor' and domain!='imo_grading':raise PermissionError('IMO required')")
        replace(coord,"if domain=='imo_grading' and body['system_prompt']!=IMO_BASE_PROMPT:", "if harness is None and body['system_prompt']!=IMO_BASE_PROMPT:")
        replace(coord,"domain=episode.get('domain') if role=='executor' else 'swe'","domain='imo_grading'")
        replace(coord,"role_code=self.imo_role_code if domain=='imo_grading'","role_code=self.imo_role_code if role=='executor'")
        replace(coord,"maximum=8 if","maximum=1 if")
        replace(actor,"    response=request_messages(ALIASES['executor']", """    if episode.get('executor_hooks_source'):
        from verse.evolution.hooks_runtime import load_hooks
        episode['system_prompt']=load_hooks(episode['executor_hooks_source'],max_chars=65536).system_prompt(episode['system_prompt'])
    response=request_messages(ALIASES['executor']""")
        replace(actor,"    tools=episode['tools'];messages=","    assert hashlib.sha256(system.encode()).hexdigest()==episode['wired_sha']\n    tools=episode['tools'];messages=")
        replace(actor,"    if tool == 'validation_aggregate':","    if tool in ('validation_aggregate','training_replay','training_fix_probe','training_ablate','training_substitute'):")
        replace(actor,"    result={'identity':identity","    assert identity['private_domain_module_absent'] and not Path('/domains').exists()\n    if role=='optimizer':assert os.statvfs('/workspace/g').f_flag & os.ST_RDONLY\n    result={'identity':identity")
        for p in b.rglob('*.py'):compile(p.read_text(),str(p),'exec')
    finally:os.umask(old)
if __name__=='__main__':build()
