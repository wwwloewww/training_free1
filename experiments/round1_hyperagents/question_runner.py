"""One isolated TaskAgent process per item; only trusted host sees its call cap."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import resource
import sys
import threading
from solver_runner import Bridge
from sdk_transport import configure_sdk


def main():
    resource.setrlimit(resource.RLIMIT_CPU,(300,300))
    resource.setrlimit(resource.RLIMIT_AS,(6*1024**3,6*1024**3))
    resource.setrlimit(resource.RLIMIT_NPROC,(512,512))
    resource.setrlimit(resource.RLIMIT_NOFILE,(256,256))
    resource.setrlimit(resource.RLIMIT_FSIZE,(32*1024**2,32*1024**2))
    Path('/tmp/agent-home').mkdir(exist_ok=True);os.environ['HOME']='/tmp/agent-home'
    config=json.loads(Path('/input/item.json').read_text())
    for name,expected in config['source_hashes'].items():
        assert hashlib.sha256((Path('/initial')/name).read_bytes()).hexdigest()==expected,name
    class Server(http.server.ThreadingHTTPServer):
        request_queue_size=128
        daemon_threads=True
    server=Server(('127.0.0.1',8080),Bridge)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    sys.path.insert(0,'/initial');configure_sdk()
    result={'id':config['item']['id'],'prediction':None,'status':'actor_error'}
    try:
        from task_agent import TaskAgent
        agent=TaskAgent(model='openai/solver_qwen',chat_history_file='/output/trace.md')
        returned=agent.forward(config['item']['inputs'])
        if not isinstance(returned,tuple) or len(returned)!=2:raise ValueError('TaskAgent return contract')
        result.update(prediction=returned[0],status='completed')
        # Validate JSON serializability without coercing predictions to labels.
        json.dumps(result)
    except BaseException as error:
        result.update(prediction=None,status='actor_error',error_type=type(error).__name__)
    finally:
        Path('/output/result.json').write_text(json.dumps(result));server.shutdown()


if __name__=='__main__':main()
