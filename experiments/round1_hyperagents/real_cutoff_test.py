"""Real-provider HTTP hard-cutoff test using a tiny, measured request budget."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
import urllib.error
import urllib.request
from infra.proxy.ledger import Ledger
from infra.proxy.service import Proxy, load_api, serve


def main(output=Path('results/round1/stage1a_smoke/hard_cutoff.json')):
    proxy = Proxy(*load_api())
    source_hashes = {name:hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in
                     ('infra/proxy/service.py','infra/proxy/streaming.py','infra/proxy/ledger.py','experiments/round1_hyperagents/real_cutoff_test.py')}
    run_id = 'cutoff-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
    body = {'model':'qwen3.6-plus-2026-04-02','messages':[{'role':'user','content':'Reply with OK only.'}],
            'max_tokens':1,'enable_thinking':False,'temperature':0}
    intro = proxy.dispatch(body,'solver_task',run_id+'-measure')
    prompt = intro['usage']['prompt_tokens']
    assert intro['usage']['completion_tokens'] <= 1
    bound = prompt + 1
    budget = 2 * bound
    root = Path('work/cutoff') / run_id
    root.mkdir(parents=True,exist_ok=False)
    child = Ledger(str(root/'ledger.sqlite'),budget,check_same_thread=False)
    server = serve(proxy,'solver_task',run_id,child,bound)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    completed, terminal, steps = [],None,0
    started = time.monotonic()
    try:
        for steps in range(1,11):
            request = urllib.request.Request(f'http://127.0.0.1:{server.server_port}/v1/chat/completions',
                       data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
            try:
                with opener.open(request,timeout=600) as response:
                    result = json.load(response)
                completed.append(result['usage'])
            except urllib.error.HTTPError as e:
                error = json.load(e)
                if e.code == 429 and error['error']['code'] == 'hard_token_budget_exhausted':
                    terminal = error['error']['code']
                    break
                raise
        charged = sum(x['total_tokens'] for x in completed)
        passed = terminal == 'hard_token_budget_exhausted' and charged == budget and len(completed) == 2 and steps == 3
        report = {'stage':'1A','status':'real_provider_http_cutoff','acceptance_passed':passed,
                  'source_sha256':source_hashes,
                  'run_id':run_id,'model':body['model'],'HARD_TOKEN_BUDGET':budget,
                  'budget_rule':'two copies of measured fixed prompt plus provider max_tokens=1, non-thinking',
                  'completed_requests':len(completed),'scheduler_steps':steps,'scheduler_terminal':terminal,
                  'actual_total_tokens':charged,'usage':completed,'ledger':child.export(),
                  'elapsed_seconds':round(time.monotonic()-started,3),
                  'completed_usage_records_saved':len(completed), 'retries_after_exhaustion':0}
        output.write_text(json.dumps(report,indent=2))
        print(json.dumps({k:v for k,v in report.items() if k not in ('ledger','usage')}))
        if not passed:
            raise SystemExit(1)
    finally:
        server.shutdown()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=Path('results/round1/stage1a_smoke/hard_cutoff.json'))
    main(parser.parse_args().output)
