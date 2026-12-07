"""Stage 1A evidence gate. Missing evidence is never a pass."""
import argparse
import json
from pathlib import Path

REQUIRED = ('bailian_probe', 'firewall', 'hard_cutoff', 'headroom', 'split_freeze')


def evaluate(root):
    checks = {}
    for name in REQUIRED:
        path = root / (name + '.json')
        if not path.exists():
            checks[name] = {'passed': False, 'reason': 'missing_evidence'}
            continue
        data = json.loads(path.read_text())
        checks[name] = {'passed': data.get('acceptance_passed') is True,
                        'reason': data.get('status', 'unverified')}
    return {'stage': '1A', 'acceptance_passed': all(x['passed'] for x in checks.values()),
            'checks': checks, 'stage1b_authorized': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--results', type=Path, default=Path('results/round1/stage1a_smoke'))
    args = parser.parse_args()
    result = evaluate(args.results)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['acceptance_passed'] else 1)
