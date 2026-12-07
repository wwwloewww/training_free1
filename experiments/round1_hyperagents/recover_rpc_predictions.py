"""Recover unavailable baseline answers from paid, durable RPC responses only."""
import argparse
import ast
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess

from infra.oss import BUCKET


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--plan',type=Path,required=True)
    args=parser.parse_args();plan=json.loads(args.plan.read_text());bundle=Path(plan['bundle'])
    receipt=json.loads((args.plan.parent/'retrieved/collection_receipt.json').read_text())
    assert receipt['sha256_verified'] is True
    archive=args.plan.parent/'retrieved/results.tar.gz'
    assert hashlib.sha256(archive.read_bytes()).hexdigest()==receipt['archive_sha256']
    manifest=json.loads((bundle/'s0-manifest.json').read_text())
    for name,digest in manifest['files_sha256'].items():
        assert hashlib.sha256((bundle/'s0'/name).read_bytes()).hexdigest()==digest,name
    directory=args.plan.parent/'rpc_requests';directory.mkdir(exist_ok=True)
    result=subprocess.run(['ossutil','cp','oss://'+BUCKET+'/'+plan['rpc_prefix']+'requests/',
        str(directory)+'/', '-r','-f'],capture_output=True,text=True,timeout=180)
    if result.returncode:
        raise RuntimeError('Project RPC request retrieval failed')
    # Only execute the byte-verified pristine parser and contract seed, with
    # a fake chat function. No actor-generated code or API call runs on Mac.
    common=ast.parse((bundle/'s0/utils/common.py').read_text())
    extract=next(n for n in common.body if isinstance(n,ast.FunctionDef) and n.name=='extract_jsons')
    namespace={'json':json,'re':re,'AgentSystem':object}
    exec(compile(ast.Module(body=[extract],type_ignores=[]),'<frozen-parser>','exec'),namespace)
    captured=[]
    def capture(instruction,**kwargs):
        captured.append(instruction)
        return [{'text':'<json>{"response": null}</json>'}]
    namespace['chat_with_agent']=capture
    tree=ast.parse((bundle/'s0/task_agent.py').read_text())
    tree.body=[n for n in tree.body if not isinstance(n,(ast.Import,ast.ImportFrom))]
    exec(compile(tree,'<frozen-contract-seed>','exec'),namespace)
    cases=json.loads((args.plan.parent/'retrieved/output/headroom.json').read_text())['cases']
    index={};wanted=[]
    csv.field_size_limit(32*1024**2)
    for case in cases:
        if case['status']=='complete':continue
        domain,alias=case['domain'],case['alias'];wanted.append((domain,alias))
        file='paper_review/utils.py' if domain=='paper_review' else 'imo/grading_utils.py'
        spec=importlib.util.spec_from_file_location('frozen_formatter',bundle/'evaluator/domains'/file)
        formatter=importlib.util.module_from_spec(spec);spec.loader.exec_module(formatter)
        split='source_val' if domain=='paper_review' else 'val'
        with (bundle/'data'/domain/(split+'.csv')).open(newline='') as stream:
            rows=list(csv.DictReader(stream))
        for row in rows:
            captured.clear();agent=namespace['TaskAgent']();agent.model='openai/'+alias;agent.log=lambda *a:None
            agent.forward(formatter.format_input_dict(row))
            assert len(captured)==1
            key=(plan['run_id']+'-'+domain+'-'+alias,alias,'\n\n'+captured[0])
            assert key not in index,'Ambiguous frozen inputs cannot be recovered by prompt identity'
            index[key]=(domain,alias,row[formatter.QUESTION_ID])
    recovered={}
    for request in sorted(directory.rglob('*.json')):
        packet=json.loads(request.read_text());body=packet.get('body',{})
        messages=body.get('messages',[])
        if packet.get('role')!='solver_task' or len(messages)!=1 or messages[0].get('role')!='user':continue
        key=(packet.get('run_id'),body.get('model'),messages[0].get('content'))
        if key not in index:continue
        assert body.get('temperature',0)==0
        assert body.get('max_tokens',body.get('max_completion_tokens'))==16384
        assert body.get('stream',False) is False
        response=args.plan.parent/'coordinator/responses'/request.name
        if not response.exists():continue
        envelope=json.loads(response.read_text())
        if envelope['status']!=200 or not envelope['payload'].get('usage'):continue
        assert envelope['payload']['model']==plan['aliases'][body['model']]
        ident=index[key]
        if ident in recovered:continue  # first successful original attempt, never score-selected
        value='None'
        try:
            parsed=namespace['extract_jsons'](envelope['payload']['choices'][0]['message']['content'])
            if parsed and 'response' in parsed[-1]:value=parsed[-1]['response']
        except Exception:
            pass  # identical official TaskAgent fallback; keep model mistakes
        recovered[ident]={'id':ident[2],'prediction':value,'status':'completed',
            'recovered_from_rpc_slot':request.stem,'response_sha256':hashlib.sha256(response.read_bytes()).hexdigest(),
            'request_sha256':hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()}
    output={'source_run_id':plan['run_id'],'source_archive_sha256':receipt['archive_sha256'],
            'selection':'first successful durable response; completed worker answers always take precedence',
            'new_provider_calls':0,'cases':[{'domain':d,'alias':a,'predictions':[v for (domain,alias,_),v in recovered.items() if (domain,alias)==(d,a)]} for d,a in wanted]}
    destination=args.plan.parent/'recovered_rpc_predictions.json'
    destination.write_text(json.dumps(output,indent=2)+'\n')
    print(json.dumps({'source_run_id':plan['run_id'],'recovered_available_answers':len(recovered),
                      'new_provider_calls':0,'output':str(destination)}))


if __name__=='__main__':main()
