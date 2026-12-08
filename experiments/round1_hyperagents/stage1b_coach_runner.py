"""Official/evolved MetaAgent, unchanged prompt; never runs on the Mac."""
import http.server
import hashlib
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
    resume=config.get('coach_continuation')
    epoch=Path('/epoch_runtime') if resume else Path('/workspace')
    sys.path.insert(0,str(epoch));configure_sdk()
    counts={'tool_calls':resume['completed_tools'] if resume else 0,'blocked_tool_calls':0,'max_tool_calls':40}
    try:
        modules=[importlib.import_module('agent.tools.'+p.stem)
                 for p in (epoch/'agent/tools').glob('*.py') if p.name!='__init__.py']
        protect(modules,counts,40)
        if resume:
            from coach_continuation import first_response,restored_function,original_system_prompt
            import agent.llm_withtools as controller
            source=(epoch/'agent/llm_withtools.py').read_text()
            body=json.loads(Path('/input/coach_request.json').read_text())['body']
            response_fn=first_response(body,resume['body_sha256'],controller.get_response_from_llm)
            restored=restored_function(source,vars(controller),resume['completed_tools'],response_fn,
                system_prompt=original_system_prompt(body))
            # The official MetaAgent forward has no continuation after chat.
            def log(message):
                with Path('/output/meta.md').open('a') as file:file.write(str(message)+'\n')
            restored('',model='openai/coach_qwen',msg_history=[],logging=log,tools_available='all')
            Path('/output/continuation.json').write_text(json.dumps({'first_body_sha256':resume['body_sha256'],
                'system_prompt_sha256':hashlib.sha256(original_system_prompt(body).encode()).hexdigest(),
                'restored_tool_calls':resume['completed_tools'],'old_tools_reexecuted':0,'epoch_runtime':True}))
            return
        from meta_agent import MetaAgent
        agent=MetaAgent(model='openai/coach_qwen',chat_history_file='/output/meta.md')
        agent.forward(repo_path='/workspace',eval_path='/eval_history',iterations_left=config['iterations_left'])
    finally:
        Path('/output/tool_counts.json').write_text(json.dumps(counts));server.shutdown()


if __name__=='__main__':main()
