"""Extract only project markers; never persist platform environment logs."""
import argparse
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--task-id', required=True)
    args = parser.parse_args()
    if not args.task_id.isalnum():
        raise ValueError('Invalid task ID')
    env = {k:v for k,v in os.environ.items() if k.lower() not in ('http_proxy','https_proxy','all_proxy')}
    result = subprocess.run(['nebula-cli', 'task', 'logs', args.task_id, '--tail', '150'],
                            env=env, capture_output=True, text=True, timeout=50)
    records = []
    for line in result.stdout.splitlines():
        for marker in ('STAGE1A_ROOTLESS ', 'STAGE1A_CPU_PREFLIGHT '):
            if line.startswith(marker):
                records.append(json.loads(line[len(marker):]))
    target = Path('work/nebula') / args.task_id
    target.mkdir(parents=True, exist_ok=True)
    (target / 'project_markers.json').write_text(json.dumps(records, indent=2))
    print(json.dumps([{'label':r.get('label',r.get('stage')), 'exit_code':r.get('exit_code'),
                       'error':r.get('error'), 'stderr_tail':r.get('stderr_tail','')[-800:]} for r in records]))


if __name__ == '__main__':
    main()
