"""Small real-provider SSE probes, charged to the unchanged global ledger."""
from datetime import datetime, timezone
import json
from pathlib import Path
from infra.proxy.service import Proxy, load_api

POLICY = {model: {'enable_thinking': True, 'description': 'Rev2 fixed thinking enabled',
                 'reservation_tokens':1200000,
                 'stream_wall_seconds':3600,
                 'reservation_basis':'Official context/input <=1M. Qwen3.6: input991808+reasoning81920+answer16384=1090112. Qwen4/DeepSeek max_tokens caps reasoning+answer. GLM <=200K input plus131072 reasoning/output. 1.2M includes safety margin; no request limits or model parameters changed.'}
          for model in ('qwen4-max', 'qwen3.6-plus-2026-04-02', 'glm-5', 'deepseek-v4-pro')}


def main():
    proxy = Proxy(*load_api(), model_policy=POLICY)
    run = 'stage1a-rev2-stream-probe-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
    records = []
    for model in POLICY:
        try:
            result = proxy.dispatch({'model':model, 'messages':[{'role':'user','content':'Reply OK.'}],
                                     'max_tokens':256}, 'coach_meta' if model == 'qwen4-max' else 'solver_task', run)
            row = proxy.ledger.export()[-1]
            record = {'model':model, 'request_id':row['request_id'], 'usage':result['usage'],
                      'thinking_enabled':True, 'transport':result.get('_transport'),
                      'finish_reason':result['choices'][0]['finish_reason'],
                      'success':row['state'] == 'settled'}
        except Exception as error:
            record = {'model':model, 'success':False, 'error_type':type(error).__name__}
        records.append(record)
        output = Path('results/round1/stage1a_rev2/stream_probe.json')
        output.write_text(json.dumps({'run_id':run, 'models':records,
            'model_policy':POLICY, 'all_passed':len(records) == len(POLICY) and all(r['success'] for r in records)}, indent=2) + '\n')
        print(json.dumps(record), flush=True)
        if not record['success']:
            raise SystemExit('Stop before further probes: audit the failed request')


if __name__ == '__main__':
    main()
