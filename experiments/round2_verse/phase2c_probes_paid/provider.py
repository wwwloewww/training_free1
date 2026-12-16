"""P1–P3 request guard over the frozen codec and stream parser."""

from hashlib import sha256
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from phase2b_rev8_resume.broker import Phase2BBroker
from phase2b_rev8_resume.codec import ALIASES, MESSAGE_CAPS, TURN_CAPS
from phase2b_rev8_resume.codec_core import validate_wire
from phase2b_rev8_resume.native_streaming import collect_sse
from probe_ledger import MODEL_LIMITS, ROLES
from rock_api import NoRedirect
from policy import AUTH, OUTPUT
from phase2b_rev8_resume.budget import BudgetStop

SOURCES = {
    'api': 'https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/',
    'MiniMax-M2.5': 'https://help.aliyun.com/zh/model-studio/minimax-m2-5',
    'glm-5': 'https://help.aliyun.com/zh/model-studio/glm-9',
    'deepseek-v4-pro': 'https://help.aliyun.com/zh/model-studio/deepseek-v4-pro',
}
# Whole documented context is an extra allowance when max_tokens is
# not established to include every reasoning token. DeepSeek explicitly
# includes reasoning and the final answer in max_tokens.
NATIVE_LIMITS = {
    'MiniMax-M2.5': (196_608, 204_800, 360_000),
    'glm-5': (169_984, 202_752, 360_000),
    'deepseek-v4-pro': (1_000_000, 0, 160_000),
}


def request_bound(body):
    maximum_input, extra_reasoning, floor = NATIVE_LIMITS[body['model']]
    # Conservative prior wire bound includes JSON escapes and service framing.
    input_upper = len(json.dumps(body, ensure_ascii=True).encode()) + 4096 + 1024 * len(body['messages'])
    if input_upper > maximum_input:
        raise ValueError('Request exceeds the documented input ceiling')
    return max(floor, input_upper + extra_reasoning + body['max_tokens'] + 10)


class ProbeBroker(Phase2BBroker):
    """Reuse capability issuance and lookup from the unchanged Phase 2B broker."""

    def __init__(self, ledger, *, stage, model, base_url, key, rawdir, approval):
        if approval != {**AUTH, 'p0': 'passed'} or not set(MODEL_LIMITS[stage]).issuperset({model}):
            raise PermissionError('The stage and exact probe model require a completed P0')
        url = urllib.parse.urlsplit(base_url)
        if (url.scheme != 'https' or not url.hostname or url.username or url.query or url.fragment
                or not url.hostname.endswith(('.aliyuncs.com', '.aliyun.com'))):
            raise PermissionError('Expected reviewed Bailian HTTPS endpoint')
        self.budget, self.stage, self.model = ledger, stage, model
        self.endpoint = base_url.rstrip('/') + '/chat/completions'
        self.key = key
        self.rawdir = Path(rawdir)
        self.rawdir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.bindings = {role: model for role in ROLES[stage]}
        self.lock = threading.RLock()
        self.serial_dispatch = threading.Lock()
        self.capabilities, self.counts = {}, {}
        self.real_provider_calls = self.fixture_provider_calls = 0
        self.rejections = []
        self.events = []
        self.failures = []
        self.budget_stopped = False
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def issue(self, role, http_cap=None):
        if self.stage == '2C-P1':
            http_cap = min(http_cap or 4, 4)
        return super().issue(role, http_cap)

    def dispatch(self, capability, body):
        try:
            return self._dispatch(capability, body)
        except Exception as error:
            status = 402 if isinstance(error, BudgetStop) else (
                400 if isinstance(error, (PermissionError, ValueError, TypeError, KeyError)) else 503)
            self.budget_stopped |= status == 402
            self.failures.append(dict(error_type=type(error).__name__, broker_HTTP_status=status,
                                      provider_HTTP_status=getattr(error, 'code', None)))
            raise

    def _dispatch(self, capability, body):
        role = self.role_for(capability)
        if body.get('model') not in (ALIASES[role], 'openai/' + ALIASES[role]):
            raise PermissionError('Wrong role alias')
        if (set(body) - {'messages','model','temperature','enable_thinking','max_tokens','tools','tool_choice'}
                or body.get('temperature') != 0 or body.get('enable_thinking') is not True):
            raise ValueError('Unexpected request or temperature/thinking setting')
        messages = body['messages']
        tools = body.get('tools', [])
        if not isinstance(messages, list) or not 1 <= len(messages) <= MESSAGE_CAPS[role]:
            raise ValueError('Role message cap exceeded')
        validate_wire(messages, tools, body.get('tool_choice', 'auto'))
        names = {tool['function']['name'] for tool in tools}
        if 'store_diff' in names or (self.stage == '2C-P2' and names) or (
                self.stage == '2C-P3' and names != {'bash', 'submit'}):
            raise PermissionError('Tool surface differs from phase authorization')
        output_limit = OUTPUT[self.stage][self.model] if self.stage in OUTPUT else body['max_tokens']
        if type(output_limit) is not int or not 1 <= output_limit <= 32768:
            raise ValueError('Unexpected completion limit')
        native = {**body, 'model': self.model, 'max_tokens': output_limit,
                  'stream': True, 'stream_options': {'include_usage': True}}
        if self.model == 'glm-5' and tools:
            native['tool_stream'] = True
        input_bytes = json.dumps(native, ensure_ascii=True, separators=(',', ':')).encode()
        with self.serial_dispatch:
            with self.lock:
                if self.counts[capability] >= self.capabilities[capability][1]:
                    raise PermissionError('Native tool dialog reached its call limit')
                rid = self.budget.reserve(self.stage, role, self.model, request_bound(native),
                                          {'wire_sha256': sha256(input_bytes).hexdigest(), 'sdk_retries': 0})
                self.counts[capability] += 1
                self.real_provider_calls += 1
            started = time.monotonic()
            entry = {'id': rid, 'request': native, 'role': role, 'automatic_retries': 0}
            try:
                call = urllib.request.Request(self.endpoint, input_bytes, {
                    'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json',
                    'Connection': 'close',
                }, method='POST')
                with self.opener.open(call, timeout=600) as response:
                    entry['http_status'] = response.status
                    def capture():
                        for line in response:
                            stream.write(line)
                            yield line
                    with (self.rawdir / (rid + '.sse')).open('xb') as stream:
                        value = collect_sse(capture(), max_seconds=3600, started=started)
                entry['response'] = value
                self.budget.settle(rid, value['usage'])
                if value.get('model') != self.model:
                    raise PermissionError('Provider response identity mismatch')
                return value
            except BaseException as error:
                entry.update(error_type=type(error).__name__, http_status=getattr(error, 'code', entry.get('http_status')),
                             transport=getattr(error, 'transport', None))
                row = self.budget.db.execute('SELECT state FROM events WHERE id=?', (rid,)).fetchone()
                if row == ('pending',):
                    self.budget.unknown(rid, type(error).__name__)
                raise
            finally:
                entry['latency_seconds'] = time.monotonic() - started
                self.events.append(entry)
                data = json.dumps(entry, ensure_ascii=False).replace(self.key, '[redacted]')
                (self.rawdir / (rid + '.json')).write_text(data + '\n')
