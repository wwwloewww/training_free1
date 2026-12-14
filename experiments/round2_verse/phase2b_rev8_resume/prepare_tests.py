"""Mac-safe zero-token architecture bundle builder; no experiment imports."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import shutil
import subprocess
import sys
from infra.oss import PREFIX, bucket


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run-id',required=True);args=parser.parse_args()
    if not args.run_id.startswith('verse-phase2b-rev8-resume-zero-architecture-'):raise ValueError('Distinct architecture run required')
    root=Path(__file__).resolve().parents[3];here=Path(__file__).parent;work=root/'work/round2_verse/phase2b_rev8_resume'
    subprocess.run([sys.executable,'-m','experiments.round2_verse.phase2b_rev8_resume.prepare_zero','--run-id',args.run_id],check=True)
    run=work/args.run_id;target=run/'bundle'
    # The untouched regression is already separately proven. This worker only
    # adds the new contracts and the actual complete fixture cycle.
    (target/'worker.py').write_text('from phase2b_rev8_resume.test_worker import main\nraise SystemExit(main())\n')
    shutil.copyfile(work/'imo_input_restore_plan.json',target/'imo_input_restore_plan.json')
    shutil.copyfile(root/'results/round1/stage1a_smoke/split_manifest.json',target/'frozen-imo-split-manifest.json')
    shutil.copyfile(root/'results/round2_verse/phase2a_preflight/s0_tree_manifest.json',target/'frozen-s0-manifest.json')
    shutil.copytree(work/'upstream-evaluator-sources',target/'pinned-evaluators')
    shutil.copytree(work/'upstream-choice-audit',target/'upstream-choice-audit')
    seed=work.parent/'phase2a/upstream/seed_wisdom'
    # Locate only the two already-pinned guide files, never execute the guides.
    choices=[p.parent for p in (work.parent/'phase2a/upstream').rglob('prompt.md')
             if hashlib.sha256(p.read_bytes()).hexdigest()=='d7a69cca821b5734dd4b4cb0a599cfe12f8cc6fcaf81107e655c7b554f19d08e']
    if len(choices)!=1:raise ValueError('Pinned seed guide directory is not uniquely identified')
    dest=target/'control-seed-wisdom';dest.mkdir()
    for name in ('prompt.md','search.md'):shutil.copyfile(choices[0]/name,dest/name)
    source=work.parent/'phase2a/upstream/verse/runtime/executor.py'
    subprocess.run([sys.executable,str(here/'build_native_actor.py'),'--source',str(source),
       '--source-sha256','49c53706dfac64b6b9d8042fbce6764d1047b45babfe0cf16599675bd4b226be',
       '--output',str(target/'phase2b_rev8_resume/native_executor.py')],check=True)
    private=target/'private-offline.json';config=json.loads(private.read_text());plan=json.loads((target/'imo_input_restore_plan.json').read_text())
    store=bucket();config['prepared_inputs_get']=store.sign_url('GET',plan['source_archive']['object_key'],7*86400)
    config['mode']='phase2b_rev8_resume_architecture_tests';config['new_test_gate_attempt']=True
    for source,name in [('future_swe_slice_plan.json','swe_slice_plan.json'),('future_swe_source_plan.json','swe_source_plan.json')]:shutil.copyfile(work/source,target/name)
    sources=json.loads((target/'swe_source_plan.json').read_text());case=json.loads((target/'swe_slice_plan.json').read_text())['validation10_case_ids'][0]
    config['image_get']={case:store.sign_url('GET',PREFIX+sources['cases'][case]['image_cache']['object_suffix'],7*86400)}
    private.write_text(json.dumps(config));private.chmod(0o600)
    for p in target.rglob('*.py'):ast.parse(p.read_text(),filename=str(p))
    manifest_path=target/'source-manifest.json';manifest=json.loads(manifest_path.read_text())
    manifest['files']={str(p.relative_to(target)):hashlib.sha256(p.read_bytes()).hexdigest() for p in target.rglob('*') if p.is_file() and not p.name.startswith('private-') and p.name!='source-manifest.json'}
    manifest['scope']='Explicitly authorized Rev8: all137 prior regressions plus13 cache/status/full-carry contracts and a real zero-token cached SWE image lifecycle; native tool stream/history/schema/reasoning fidelity, unchanged PID1/concurrent barriers and UID isolation, full fixture and S0 guards; SWE217 deferred, no prefetch'
    manifest_path.write_text(json.dumps(manifest,indent=2)+'\n')
    path=run/'plan.json';outer=json.loads(path.read_text());outer.update(stage='2B-0',mode=config['mode'],source_manifest=manifest,new_test_gate_attempt=True)
    path.write_text(json.dumps(outer,indent=2)+'\n')
    from .static_preflight import check
    report=check(target/'phase2b_rev8_resume',target)
    (run/'static-preflight.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'prepared':True,'run_id':args.run_id,'real_model_calls_authorized':False,'model_credentials_read':False,'gate_2b0_passed':False}))


if __name__=='__main__':main()
