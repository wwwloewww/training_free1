"""Package Rev2 with contract-only seed, fixed splits and two bounded smokes."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from infra.oss import sign

from experiments.round1_hyperagents.prepare_micro_artifact import SELECTOR_HEADER, SELECTOR_FOOTER
from experiments.round1_hyperagents.rev2_probe import POLICY
from experiments.round1_hyperagents.contract_seed import CONTRACT_DIRECTORY

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'experiments/round1_hyperagents'
SHA = '59a68f672dfb92c74aeb7e61535d776fb36e172d'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--resume-plan', type=Path)
    parser.add_argument('--textbook-only', action='store_true',
                        help='Recheck fixed coach after an infrastructure fix; retain the prior five-generation run')
    args = parser.parse_args()
    assert not args.textbook_only or args.resume_plan, 'A recheck must identify its retained prior run'
    subprocess.run([sys.executable, '-m', 'experiments.round1_hyperagents.contract_seed'], check=True)
    plan_path = ROOT / 'work/baseline_plans' / args.run_id / 'plan.json'
    if plan_path.exists():
        assert not (plan_path.parent / 'task.json').exists(), 'Never refresh a submitted bundle'
    else:
        subprocess.run([sys.executable, '-m', 'experiments.round1_hyperagents.prepare_baseline_bundle',
                        '--run-id', args.run_id, '--slots', '1024'], check=True)
    plan = json.loads(plan_path.read_text())
    target = Path(plan['bundle'])
    # Nebula prioritizes the packaged cluster file over worker_* CLI flags.
    (target/'cluster.json').write_text(json.dumps({'worker':{'cpu':1200,'gpu':0,'memory':24576}}))
    shutil.rmtree(target / 's0')
    shutil.copytree(ROOT / CONTRACT_DIRECTORY, target / 's0')
    shutil.copyfile(ROOT / 'results/round1/stage1a_rev2/s0_contract_manifest.json', target / 's0-manifest.json')
    shutil.copyfile(SOURCE / 'rev2_worker.py', target / 'rev2_worker.py')
    shutil.copyfile(SOURCE / 'baseline_worker.py', target / 'baseline_worker.py')
    shutil.copyfile(SOURCE / 'solver_runner.py', target / 'solver_runner.py')
    shutil.copyfile(SOURCE / 'rpc_gateway.py', target / 'rpc_gateway.py')
    shutil.copyfile(SOURCE / 'sdk_transport.py', target / 'sdk_transport.py')
    shutil.copyfile(SOURCE / 'baseline_resume.py', target / 'baseline_resume.py')
    shutil.copyfile(SOURCE / 'sdk_transport_probe.py', target / 'sdk_transport_probe.py')
    meta = subprocess.check_output(['git', '-C', str(ROOT / 'external/HyperAgents'), 'show', SHA + ':meta_agent.py'])
    original = subprocess.check_output(['git', '-C', str(ROOT / 'external/HyperAgents'), 'show', SHA + ':utils/gl_utils.py'], text=True)
    node = next(n for n in ast.parse(original).body if isinstance(n, ast.FunctionDef) and n.name == 'select_parent')
    selector = ast.get_source_segment(original, node)
    for name, generations in (('textbook_assets', 2), ('evolution_assets', 5)):
        directory = target / name
        directory.mkdir(exist_ok=True)
        for source in ('micro_driver.py', 'coach_runner.py', 'solver_runner.py', 'rpc_gateway.py',
                       'firewall.py', 'edit_policy.py', 'textbook_coach.py', 'eval_access_watch.py',
                       'validate_candidate.py', 'tool_limits.py', 'sdk_transport.py'):
            shutil.copyfile(SOURCE / source, directory / source)
        (directory / 'official_meta_agent.py').write_bytes(meta)
        (directory / 'selector.py').write_text(SELECTOR_HEADER + '\n' + selector + '\n' + SELECTOR_FOOTER)
        manifest = {'stage':'1A', 'revision':'Stage1A-Rev2', 'generations':generations, 'samples':5,
                    'seed':42, 'official_meta_sha256':hashlib.sha256(meta).hexdigest(),
                    'selector_function_sha256':hashlib.sha256(selector.encode()).hexdigest(),
                    'files':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir() if p.name != 'manifest.json'}}
        (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    private = target / 'private-rpc.json'
    config = json.loads(private.read_text())
    aliases = {'solver_qwen':'qwen3.6-plus-2026-04-02', 'solver_glm':'glm-5',
               'solver_deepseek':'deepseek-v4-pro', 'solver_cross':'glm-5', 'coach_qwen':'qwen4-max'}
    config.update(aliases=aliases, revision='Stage1A-Rev2', model_policy=POLICY, case_concurrency=6,
                  solver_threads_by_alias={'solver_qwen':16,'solver_glm':8,'solver_deepseek':4})
    config['micro_arms'] = ['I_textbook'] if args.textbook_only else ['I_textbook','I_0']
    if args.resume_plan:
        previous = json.loads(args.resume_plan.read_text())
        receipt = json.loads((args.resume_plan.parent/'retrieved/collection_receipt.json').read_text())
        assert receipt['sha256_verified'] is True
        reference = {'source_run_id':previous['run_id'], 'source_task_id':json.loads((args.resume_plan.parent/'task.json').read_text())['task_id'],
                     'sha256':receipt['archive_sha256']}
        config['baseline_reference'] = {**reference,'get':sign('GET',previous['results_key'])}
        plan['baseline_reference'] = reference
        recovered = args.resume_plan.parent/'recovered_rpc_predictions.json'
        assert recovered.exists(), 'Prepare verified late-response recovery first'
        shutil.copyfile(recovered,target/'recovered_rpc_predictions.json')
    private.write_text(json.dumps(config))
    private.chmod(0o600)
    plan.update(aliases=aliases, revision='Stage1A-Rev2', model_policy=POLICY,
                solver_candidates=['solver_qwen', 'solver_glm', 'solver_deepseek'],
                textbook_generations=2, micro_generations=0 if args.textbook_only else 5,
                micro_arms=config['micro_arms'])
    plan['resource_profile'] = {'worker_cpu':12, 'worker_memory_mb':24576, 'gpu':0,
                               'case_concurrency':6, 'proxy_max_concurrency':32,
                               'qwen_solver_threads_per_case':16,'reservation_tokens_per_request':1200000}
    plan_path.write_text(json.dumps(plan, indent=2))
    manifest = {'run_id':args.run_id, 'revision':'Stage1A-Rev2', 'upstream_commit':SHA,
                'files':{p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in sorted(target.rglob('*')) if p.is_file() and
                         not p.name.startswith('private-') and p.name != 'source-manifest.json'}}
    (target / 'source-manifest.json').write_text(json.dumps(manifest, indent=2))
    print(json.dumps({'plan':str(plan_path), 'bundle':str(target), 'stage':'1A', 'revision':'Rev2',
                      'solver_candidates':3, 'baseline_predictions_requested':0 if args.textbook_only else 300,
                      'textbook_generations':2, 'micro_generations':plan['micro_generations'], 'gpu':0}))


if __name__ == '__main__':
    main()
