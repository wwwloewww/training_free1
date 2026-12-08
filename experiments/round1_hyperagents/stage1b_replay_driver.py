"""Nebula-only replay of already-paid exact responses; no Bailian path exists."""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import time
import urllib.request
if __package__:
    from .stage1b_rpc import transport
    from .stage1b_runtime import Runtime,read,write
else:
    from stage1b_rpc import transport
    from stage1b_runtime import Runtime,read,write


class ReplayRPC:
    def __init__(self,records):
        self.records=records;self.calls=set();self.lock=threading.Lock()
        self.failed=threading.Event();self.exhausted=threading.Event()
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self,body,role,run_id,context,requested_model):
        ident=context['question_id'];record=self.records[ident]
        assert role=='solver_task' and context['generation_id']==0 and context['split']=='train'
        assert hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()==record['body_sha256']
        with self.lock:
            assert ident not in self.calls,'Replay must not create a second model sample'
            self.calls.add(ident)
        def download():
            with self.opener.open(record['get'],timeout=60) as response:return json.load(response)
        value=transport(download)
        assert value['status']==200 and value['accounting']['state']=='settled'
        assert value['accounting']['request_id']==record['request_id']
        assert value['accounting']['usage']['total_tokens']==record['total_tokens']
        return value


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True);parser.add_argument('--name',required=True)
    args=parser.parse_args();root=args.root;cfg=read(root/'private-stage1b.json')['seeds'][args.name]
    records=read(root/('private-replay-'+args.name+'.json'))
    out=root/'output'/args.name;out.mkdir(parents=True)
    state={'stage':'1B','mode':'exact_response_replay_selftest','seed':cfg['seed'],'status':'running',
           'current_generation':0,'phase':'exact_cached_response_replay','model_generation_calls':0,'stage1c_started':False}
    write(out/'seed_state.json',state);started=time.monotonic();status=1
    try:
        source=out/'initial_code';shutil.copytree(root/'s0',source)
        shutil.copyfile(root/'official_meta_agent.py',source/'meta_agent.py')
        rpc=ReplayRPC(records);runtime=Runtime(root,out,cfg,rpc)
        indexed={r['question_id']:r for r in runtime.rows['train']};assert set(records)<=set(indexed)
        case=out/'replay';case.mkdir();predictions=[]
        with ThreadPoolExecutor(max_workers=cfg['question_concurrency']) as pool:
            futures=[pool.submit(runtime.question,source,indexed[ident],0,'train',case) for ident in records]
            for future in as_completed(futures):
                result=future.result();assert result['status']=='completed',result['status']
                expected=records[result['id']]
                if expected['has_original_prediction']:assert result['prediction']==expected['original_prediction']
                assert result['usage']['provider_requests']==1
                predictions.append(result)
        assert len(predictions)==len(records)==len(rpc.calls) and not rpc.failed.is_set()
        write(out/'replayed_predictions.json',predictions)
        state.update(status='replay_passed',replayed_responses=len(predictions),
            exact_body_hashes_matched=True,exact_cached_request_ids_matched=True,
            original_predictions_compared=sum(row['has_original_prediction'] for row in records.values()),
            original_token_usage_replayed=sum(row['total_tokens'] for row in records.values()),
            model_generation_calls=0);status=0
    except Exception as error:
        state.update(status='infrastructure_failed',error_type=type(error).__name__,error_message=str(error)[:200])
    finally:
        state['elapsed_seconds']=round(time.monotonic()-started,3);state['phase']='replay_finished'
        write(out/'seed_state.json',state)
    print(json.dumps(state),flush=True);return status


if __name__=='__main__':raise SystemExit(main())
