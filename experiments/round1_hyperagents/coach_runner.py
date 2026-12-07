"""Trusted coach entry: unchanged MetaAgent source, common safety tool limit."""
import functools
import http.server
import importlib
import json
import os
from pathlib import Path
import resource
import sys
import threading
from solver_runner import Bridge


def main():
    resource.setrlimit(resource.RLIMIT_CPU,(900,900))
    resource.setrlimit(resource.RLIMIT_AS,(6*1024**3,6*1024**3))
    resource.setrlimit(resource.RLIMIT_NPROC,(256,256))
    resource.setrlimit(resource.RLIMIT_FSIZE,(20*1024**2,20*1024**2))
    Path('/tmp/agent-home').mkdir(exist_ok=True)
    os.environ['HOME']='/tmp/agent-home'
    config=json.loads(Path('/input/config.json').read_text())
    assert config['stage']=='1A' and config['generations']==2 and config['samples']==5
    server=http.server.ThreadingHTTPServer(('127.0.0.1',8080),Bridge)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    sys.path.insert(0,'/workspace')
    counts={'tool_calls':0,'blocked_tool_calls':0,'max_tool_calls':40}
    try:
        for path in Path('/workspace/agent/tools').glob('*.py'):
            if path.name=='__init__.py':
                continue
            module=importlib.import_module('agent.tools.'+path.stem)
            original=module.tool_function
            def bounded(*args,_original=original,**kwargs):
                if counts['tool_calls']>=40:
                    counts['blocked_tool_calls']+=1
                    raise SystemExit('hard_tool_call_limit_exhausted')
                counts['tool_calls']+=1
                return _original(*args,**kwargs)
            module.tool_function=functools.wraps(original)(bounded)
        from meta_agent import MetaAgent
        agent=MetaAgent(model='openai/coach_qwen',chat_history_file='/output/meta.md')
        agent.forward(repo_path='/workspace',eval_path='/eval_history',iterations_left=config['iterations_left'])
    finally:
        Path('/output/tool_counts.json').write_text(json.dumps(counts))
        server.shutdown()


if __name__=='__main__':
    main()
