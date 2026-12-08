"""Official/evolved MetaAgent, unchanged prompt; never runs on the Mac."""
import http.server
import importlib
import json
import os
from pathlib import Path
import resource
import sys
import threading
from solver_runner import Bridge
from sdk_transport import configure_sdk
from tool_limits import protect


def main():
    resource.setrlimit(resource.RLIMIT_CPU,(900,900))
    resource.setrlimit(resource.RLIMIT_AS,(6*1024**3,6*1024**3))
    resource.setrlimit(resource.RLIMIT_NPROC,(256,256))
    resource.setrlimit(resource.RLIMIT_FSIZE,(128*1024**2,128*1024**2))
    Path('/tmp/agent-home').mkdir(exist_ok=True);os.environ['HOME']='/tmp/agent-home'
    config=json.loads(Path('/input/config.json').read_text());assert config['stage']=='1B'
    class Server(http.server.ThreadingHTTPServer):
        request_queue_size=128
        daemon_threads=True
    server=Server(('127.0.0.1',8080),Bridge)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    sys.path.insert(0,'/workspace');configure_sdk()
    counts={'tool_calls':0,'blocked_tool_calls':0,'max_tool_calls':40}
    try:
        modules=[importlib.import_module('agent.tools.'+p.stem)
                 for p in Path('/workspace/agent/tools').glob('*.py') if p.name!='__init__.py']
        protect(modules,counts,40)
        from meta_agent import MetaAgent
        agent=MetaAgent(model='openai/coach_qwen',chat_history_file='/output/meta.md')
        agent.forward(repo_path='/workspace',eval_path='/eval_history',iterations_left=config['iterations_left'])
    finally:
        Path('/output/tool_counts.json').write_text(json.dumps(counts));server.shutdown()


if __name__=='__main__':main()
