"""OSS CLI retrieval, cross-channel hash verification, compact public summary."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--task-id',required=True)
    args = parser.parse_args()
    if not args.task_id.isalnum():
        raise ValueError('Invalid task ID')
    plan = json.loads(args.plan.read_text())
    root = Path('work/nebula') / args.task_id
    root.mkdir(parents=True,exist_ok=True)
    (root/'source_plan.json').write_text(json.dumps(plan,indent=2))
    dest = root / 'worker_report.json'
    result = subprocess.run(['ossutil','cp',plan['report_object'],str(dest)],
                            capture_output=True,text=True,timeout=120)
    if result.returncode:
        raise RuntimeError('Worker report OSS retrieval failed; report may not yet exist')
    markers = json.loads((root/'project_markers.json').read_text())
    expected = next(r['sha256'] for r in markers if r.get('label') == 'report_upload')
    actual = hashlib.sha256(dest.read_bytes()).hexdigest()
    assert actual == expected, 'Worker report hash mismatch'
    report = json.loads(dest.read_text())
    checks = {r['label']:{'exit_code':r.get('exit_code'),'error':r.get('error')}
              for r in report['records'] if 'label' in r}
    passed = all(checks.get(k,{}).get('exit_code') == 0 for k in
                 ('load_cpu_base','build_cpu_image','cpu_image_runtime'))
    public = {'stage':'1A','status':'cpu_environment_diagnostic', 'acceptance_passed':False,
              'cpu_image_build_and_runtime_passed':passed, 'report_sha256':actual,
              'oss_cli_roundtrip_verified':True,'gpu_requested':0,'worker_cpu_requested':4,
              'checks':checks,'remaining':'production proxy firewall integration, headroom and micro-smoke'}
    if report.get('source_manifest'):
        public['source_manifest'] = report['source_manifest']
    Path('results/round1/stage1a_smoke/cpu_environment.json').write_text(json.dumps(public,indent=2))
    print(json.dumps(public))


if __name__ == '__main__':
    main()
