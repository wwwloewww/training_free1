"""Fixed generic coach; diagnostics contain training failures only."""
import json
from pathlib import Path
import random

PROMPT = '''Improve the task implementation using the supplied diagnostics.
Read the historical aggregate scores and parent relationships, then the current
parent source and up to five sampled training failures below. First identify a
shared cause of failure, then make a minimal code change, then run local syntax
and import checks. Preserve the required output contract. Use the available
tools to edit only /workspace/task_agent.py. Do not edit any other file.
The outer process evaluates the candidate on held-out validation examples and
decides its eligibility. Do not access validation examples or sealed data.
'''


def parent_history(history, parent_id):
    """Selector IDs are numeric; evaluated node directories use a gen prefix."""
    if parent_id == 'initial':
        return Path(history) / 'initial'
    if not str(parent_id).isdigit():
        raise ValueError('Invalid parent generation ID')
    return Path(history) / ('gen' + str(parent_id))


def run(config):
    from agent.llm_withtools import chat_with_agent
    from utils.thread_logger import ThreadLoggerManager
    history = Path(config['history_root'])
    summaries = {}
    for folder in sorted(history.iterdir()):
        if folder.is_dir():
            summaries[folder.name] = {p.name: json.loads(p.read_text())
                                     for p in sorted(folder.glob('*_summary.json'))}
    parent = config['parent_id']
    parent_dir = parent_history(history, parent)
    failures = json.loads((parent_dir / 'train_failures.json').read_text())
    selected = random.Random(42).sample(failures, min(5, len(failures)))
    traces = {}
    import hashlib
    for item in selected:
        name = hashlib.sha256(item['id'].encode()).hexdigest() + '.md'
        path = parent_dir / 'train_failure_traces' / name
        if path.exists():
            traces[item['id']] = path.read_text()
    diagnostics = {'aggregate_scores':summaries,
                   'lineage':json.loads((history / 'lineage.json').read_text()),
                   'parent_source':Path('/workspace/task_agent.py').read_text(),
                   'sampled_training_failures':selected, 'training_failure_traces':traces}
    Path('/output/meta.md').write_text('')
    logger = ThreadLoggerManager(log_file='/output/meta.md')
    chat_with_agent(PROMPT + '\n' + json.dumps(diagnostics), model='openai/coach_qwen',
                    msg_history=[], logging=logger.log, tools_available='all', max_tool_calls=40)
