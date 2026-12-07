"""Trusted CPU syntax/import/constructor smoke, no API or secrets available."""
import ast
import json
from pathlib import Path
import resource
import sys

resource.setrlimit(resource.RLIMIT_CPU,(30,30))
resource.setrlimit(resource.RLIMIT_AS,(6*1024**3,6*1024**3))
for path in Path('/candidate').rglob('*.py'):
    if '.git' not in path.parts:
        ast.parse(path.read_text())
for path in Path('/candidate').rglob('*.json'):
    if '.git' not in path.parts:
        json.loads(path.read_text())
sys.path.insert(0,'/candidate')
from task_agent import TaskAgent
from meta_agent import MetaAgent
TaskAgent(model='openai/solver_qwen',chat_history_file='/tmp/task-smoke.md')
MetaAgent(model='openai/coach_qwen',chat_history_file='/tmp/meta-smoke.md')
print('CANDIDATE_IMPORT_AND_CONSTRUCTOR_OK')
