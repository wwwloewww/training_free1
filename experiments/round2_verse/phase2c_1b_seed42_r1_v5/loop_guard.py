"""Per-episode state only. Embedded verbatim into the isolated executor."""
import json

MAX_CONSECUTIVE_IDENTICAL_TOOL_CALLS = 2
MAX_TOTAL_IDENTICAL_TOOL_CALLS = 5
LOOP_END = 'episode ended: local repetitive tool-call loop cap hit'


class LoopGuard:
    def __init__(self):
        self.previous = None
        self.consecutive_same_count = 0
        self.total_same_counts = {}

    def observe(self, name, args):
        if name == 'submit':
            return None
        sig = name, json.dumps(args, sort_keys=True, separators=(',', ':'))
        self.consecutive_same_count = self.consecutive_same_count + 1 if sig == self.previous else 1
        self.previous = sig
        total = self.total_same_counts[sig] = self.total_same_counts.get(sig, 0) + 1
        if (self.consecutive_same_count >= MAX_CONSECUTIVE_IDENTICAL_TOOL_CALLS
                or total >= MAX_TOTAL_IDENTICAL_TOOL_CALLS):
            return dict(kind='repetitive_tool_loop_cap', consecutive=self.consecutive_same_count, total=total)


def check_messages(messages):
    guard = LoopGuard()
    for message in messages:
        if message['role'] == 'assistant':
            for call in message.get('tool_calls') or ():
                f = call['function']
                if guard.observe(f['name'], json.loads(f['arguments'])):
                    raise PermissionError('Executor tool repetition limit before reservation')
