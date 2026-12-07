"""Trusted coach entry: unchanged MetaAgent source, common safety tool limit."""
import http.server
import importlib
import json
import os
from pathlib import Path
import resource
import sys
import threading
from solver_runner import Bridge
from tool_limits import protect
from sdk_transport import configure_sdk


def main():
    resource.setrlimit(resource.RLIMIT_CPU,(900,900))
    resource.setrlimit(resource.RLIMIT_AS,(6*1024**3,6*1024**3))
    resource.setrlimit(resource.RLIMIT_NPROC,(256,256))
    resource.setrlimit(resource.RLIMIT_FSIZE,(20*1024**2,20*1024**2))
    Path('/tmp/agent-home').mkdir(exist_ok=True)
    os.environ['HOME']='/tmp/agent-home'
    config=json.loads(Path('/input/config.json').read_text())
    assert config['stage']=='1A' and config['generations'] in (2, 5) and config['samples']==5
    assert config.get('coach_arm','I_0') in ('I_0','I_textbook')
    server=http.server.ThreadingHTTPServer(('127.0.0.1',8080),Bridge)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    sys.path.insert(0,'/workspace')
    configure_sdk()
    counts={'tool_calls':0,'blocked_tool_calls':0,'max_tool_calls':40}
    try:
        modules=[]
        for path in Path('/workspace/agent/tools').glob('*.py'):
            if path.name=='__init__.py':
                continue
            module=importlib.import_module('agent.tools.'+path.stem)
            modules.append(module)
        protect(modules,counts,40)
        if config.get('coach_arm') == 'I_textbook':
            from textbook_coach import run
            run(config)
        else:
            from meta_agent import MetaAgent
            agent=MetaAgent(model='openai/coach_qwen',chat_history_file='/output/meta.md')
            agent.forward(repo_path='/workspace',eval_path='/eval_history',iterations_left=config['iterations_left'])
    finally:
        Path('/output/tool_counts.json').write_text(json.dumps(counts))
        server.shutdown()


if __name__=='__main__':
    main()
