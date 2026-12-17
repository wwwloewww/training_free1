"""Native executor dispatch with one monotonic request schedule across both stages."""

from hashlib import sha256
import json
from pathlib import Path
import threading
import time
import traceback
import re
import urllib.error
import urllib.parse
import urllib.request

if __package__:
    from ..phase2b_rev8_resume.broker import Phase2BBroker
    from ..phase2b_rev8_resume.codec import ALIASES, MESSAGE_CAPS
    from ..phase2b_rev8_resume.codec_core import validate_wire
    from ..phase2b_rev8_resume.native_streaming import collect_sse
    from .probe_ledger import BudgetStop
    from .policy import AUTH, STAGE, MODEL
    from .rock_api import NoRedirect
else:
    from phase2b_rev8_resume.broker import Phase2BBroker
    from phase2b_rev8_resume.codec import ALIASES, MESSAGE_CAPS
    from phase2b_rev8_resume.codec_core import validate_wire
    from phase2b_rev8_resume.native_streaming import collect_sse
    from probe_ledger import BudgetStop
    from policy import AUTH, STAGE, MODEL
    from rock_api import NoRedirect

NATIVE_LIMITS = {MODEL: (1_048_576, 204_800, AUTH['reservation_floor'])}


def input_ceiling(body):
    maximum_input, extra_reasoning, floor = NATIVE_LIMITS[body['model']]
    # Calibrated with default JSON spacing. The compact payload is hashed separately.
    wire_bytes = len(json.dumps(body, ensure_ascii=True).encode())
    input_upper = (wire_bytes + 1) // 2 + 2048 + 64 * len(body['messages'])
    if input_upper > maximum_input:
        raise ValueError('Request exceeds the documented input ceiling')
    return input_upper


def request_bound(body):
    _, extra_reasoning, floor = NATIVE_LIMITS[body['model']]
    return max(floor, input_ceiling(body) + extra_reasoning + body['max_tokens'] + 10)


class TemperatureRejected(Exception):
    """Only the audited initial HTTP 400 can produce this transition."""


def rejection(error, secret):
    try:
        doc = json.loads(error.read(8192))
        msg = doc.get('error', doc)['message']
    except (ValueError, KeyError, AttributeError, TypeError, OSError):
        return 'unrecognized error'
    if not isinstance(msg, str) or secret in msg:
        return 'redacted'
    msg = re.sub(r'[\r\n]+', ' ', msg).strip()
    if (not re.fullmatch(r"""[\w .,()[\]'":=<>!-]{1,175}""", msg)
            or re.search(r'[\w-]{25,}|sk-|bearer|authorization|prompt|messages|api.key', msg, re.I)):
        return 'redacted'
    return msg


def temperature_constraint(message):
    if re.search(r'max_tokens|top_p|tools|stream_options|unsupported enable_thinking|not activated|未开通|'
                 r'not enabled|insufficient quota|access denied|rate limit', message, re.I):
        return False
    return bool(re.search(
        r'\btemperature\b.{0,45}(?:must|requires?|only|not supported|should|range|fixed|固定|仅支持)'
        r'|(?:requires?|only supports?|invalid|unsupported).{0,24}\btemperature\b'
        r'|\btemperature\b.{0,16}(?:is invalid|is not allowed)', message, re.I))


def validate_native(req, expected_max=4096):
    keys = {'messages', 'model', 'temperature', 'enable_thinking', 'max_tokens', 'tools',
            'tool_choice', 'stream', 'stream_options'}
    if (set(req) - keys or req['model'] != MODEL or req['stream'] is not True
            or req['stream_options'] != {'include_usage': True}
            or req['stream_options']['include_usage'] is not True
            or type(req['temperature']) not in (int, float) or req['temperature'] != 0
            or req['enable_thinking'] is not True or type(req['max_tokens']) is not int
            or expected_max not in (4096, 16384) or req['max_tokens'] != expected_max or not isinstance(req['messages'], list)
            or not 1 <= len(req['messages']) <= MESSAGE_CAPS['executor']):
        raise ValueError('Unexpected native parameters')
    tools = req['tools']
    if req.get('tool_choice', 'auto') != 'auto' or not isinstance(tools, list):
        raise ValueError('Unexpected tool configuration')
    for tool in tools:
        if (set(tool) != {'type', 'function'} or tool['type'] != 'function'
                or set(tool['function']) != {'name', 'description', 'parameters'}):
            raise ValueError('Unexpected tool definition')
    if len(tools) != 2 or {tool['function']['name'] for tool in tools} != {'bash', 'submit'}:
        raise PermissionError('Unexpected executor tools')


def diagnostic(error):
    """Never retain arguments, messages, wire data, URLs or absolute paths."""
    frames = traceback.extract_tb(error.__traceback__)
    trace = [f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in frames[-8:]]
    detail = dict(error_type=type(error).__name__, frames=[
        f for f in trace if re.fullmatch(r'[\w.]+:\d+:[\w<>]+', f) and len(f) <= 150])
    if type(error).__name__ == 'OperationalError' and str(error) in (
            'near ",": syntax error', 'near "(": syntax error', 'database is locked'):
        detail['sqlite_error'] = str(error)
    if isinstance(error, ModuleNotFoundError) and error.name == 'jsonschema':
        detail['missing_module'] = 'jsonschema'
    return detail


class ProbeBroker(Phase2BBroker):
    """Reuse capability issuance and lookup from the unchanged Phase 2B broker."""

    def __init__(self, ledger, *, stage, model, base_url, key, rawdir, approval,
                 api_concurrency_cap=AUTH['api_concurrency_cap']):
        if approval != {**AUTH, 'p0': 'passed'} or (stage, model) != (STAGE, MODEL):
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
        self.bindings = {'executor': model}
        if type(api_concurrency_cap) is not int or not 1 <= api_concurrency_cap <= AUTH['api_concurrency_cap']:
            raise ValueError('Invalid dispatch capacity')
        self.lock = threading.RLock()
        self.dispatch_slots = threading.BoundedSemaphore(api_concurrency_cap)
        self.episodes = {}
        self.sessions = {}
        self.drained = threading.Condition(self.lock)
        self.active_dispatches = 0
        self.sealed = False
        self.capabilities, self.counts = {}, {}
        self.real_provider_calls = self.fixture_provider_calls = 0
        self.rejections = []
        self.events = []
        self.failures = []
        self.budget_stopped = False
        previous = ledger.export()['events']
        # A second broker may inherit the waiver only from this run's settled preflight.
        self.upstream_temperature = 1.0 if (
            previous and previous[0].get('episode_id') == 'a-check' and previous[0]['used'] == 0
            and len(previous) == 6 and previous[1].get('episode_id') == 'a-waiver'
            and all(e['state'] == 'settled' and e['upstream_temperature'] == 1 for e in previous[1:])
        ) else 0

    output_limit = 4096

    def bind_session(self, episode_id, session):
        with self.lock:
            if episode_id in self.sessions:
                raise PermissionError('Duplicate task session')
            self.sessions[episode_id] = session

    def finish(self):
        # The frozen role server uses daemon request threads. Let any final
        # response settle before reading the ledger or closing SQLite.
        with self.drained:
            self.sealed = True
            self.drained.wait_for(lambda: self.active_dispatches == 0)

    def tag_capability(self, capability, episode_id):
        with self.lock:
            if capability not in self.capabilities or capability in self.episodes or not episode_id:
                raise PermissionError('Invalid episode binding')
            self.episodes[capability] = episode_id

    def halted(self):
        with self.lock:
            snap = self.budget.export()
            return self.budget_stopped or snap['stopped'] or any(
                e['state'] == 'unknown' for e in snap['events'])

    def dispatch(self, capability, body):
        with self.drained:
            if self.sealed:
                raise PermissionError('Dispatch closed')
            self.active_dispatches += 1
        try:
            return self._dispatch(capability, body)
        except Exception as error:
            if isinstance(error, TemperatureRejected):
                raise
            status = 402 if isinstance(error, BudgetStop) else (
                400 if isinstance(error, (PermissionError, ValueError, TypeError, KeyError)) else 503)
            with self.lock:
                self.budget_stopped |= status == 402
                self.failures.append(dict(**diagnostic(error), broker_HTTP_status=status,
                                          upstream_temperature=self.upstream_temperature,
                                          episode_id=self.episodes.get(capability),
                                          provider_HTTP_status=getattr(error, 'code', None)))
            raise
        finally:
            with self.drained:
                self.active_dispatches -= 1
                self.drained.notify_all()

    def _wait_for_start(self):
        # Called only under start_lock. Recheck after early wakeups. Idle time
        # never buys a burst and a failed HTTP request still consumes its slot.
        ledger = self.budget
        while ledger.last_start is not None:
            delay = AUTH['min_request_interval'] - (ledger.clock() - ledger.last_start)
            if delay <= 0:
                break
            ledger.sleep(delay)

    def _dispatch(self, capability, body):
        role = self.role_for(capability)
        if body.get('model') not in (ALIASES[role], 'openai/' + ALIASES[role]):
            raise PermissionError('Wrong role alias')
        if 'stream' in body or 'stream_options' in body:
            raise ValueError('Stream options controlled by broker')
        native = {**body, 'model': self.model, 'stream': True, 'stream_options': {'include_usage': True}}
        validate_native(native, self.output_limit)
        validate_wire(native['messages'], native['tools'], native.get('tool_choice', 'auto'))
        # Role-side validation above always requires zero. Only mutate the outbound copy.
        native['temperature'] = self.upstream_temperature
        input_bytes = json.dumps(native, ensure_ascii=True, separators=(',', ':')).encode()
        call = urllib.request.Request(self.endpoint, input_bytes, {
            'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json',
            'Connection': 'close',
        }, method='POST')
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        bound = request_bound(native)
        with self.dispatch_slots:
            with self.budget.start_lock:
                self._wait_for_start()
                # Recheck the budget and session after waiting, before reserving.
                entry = self._reserve(capability, native, input_bytes, bound)
                started = time.monotonic()
                entry['start_monotonic'] = self.budget.last_start = self.budget.clock()
            return self._send(opener, call, entry, started)

    def _reserve(self, capability, native, input_bytes, bound):
        with self.lock:
            if self.budget_stopped:
                raise BudgetStop('Provider stopped')
            episode = self.episodes.get(capability, sha256(capability.encode()).hexdigest())
            if self.counts[capability] >= self.capabilities[capability][1]:
                raise PermissionError('Native tool dialog reached its call limit')
            session = self.sessions.get(episode)
            if self.sessions and (session is None or not session.ready):
                raise PermissionError('No verified ROCK session for this episode')
            meta = dict(episode_id=episode, wire_sha256=sha256(input_bytes).hexdigest(), sdk_retries=0,
                        upstream_temperature=self.upstream_temperature,
                        temperature_waiver_used=self.upstream_temperature == 1)
            if episode.startswith('a-'):
                meta['preflight_bound'] = input_ceiling(native) + native['max_tokens'] + 10
            rid = self.budget.reserve(self.stage, 'executor', self.model, bound, meta)
            if session is not None:
                session.model_calls += 1
            self.counts[capability] += 1
            self.real_provider_calls += 1
        return dict(meta, id=rid, request=native, role='executor', automatic_retries=0)

    def _send(self, opener, call, entry, started):
        rid, episode, native = entry['id'], entry['episode_id'], entry['request']
        try:
            with opener.open(call, timeout=600) as response:
                entry['http_status'] = response.status
                if response.status != 200:
                    raise RuntimeError('Unexpected provider status')
                with (self.rawdir / (rid + '.sse')).open('xb') as stream:
                    def capture():
                        for line in response:
                            stream.write(line)
                            yield line
                    value = collect_sse(capture(), max_seconds=3600, started=started)
            entry['response'] = value
            with self.lock:
                self.budget.settle(rid, value['usage'])
                if value.get('model') != self.model:
                    self.budget_stopped = True
                    raise PermissionError('Provider response identity mismatch')
                if value['choices'][0]['finish_reason'] not in ('stop', 'tool_calls'):
                    self.budget_stopped = True
                    raise ValueError('Unexpected finish reason')
                if 'preflight_bound' in entry and (value['usage']['total_tokens'] > entry['preflight_bound']
                                                  or value['usage']['completion_tokens'] > native['max_tokens']):
                    self.budget_stopped = True
                    raise BudgetStop('Stage A usage exceeds micro bound')
            return value
        except BaseException as error:
            entry.update(error_type=type(error).__name__, http_status=getattr(error, 'code', entry.get('http_status')),
                         transport=getattr(error, 'transport', None))
            if isinstance(error, urllib.error.HTTPError):
                detail = entry['diagnostic'] = rejection(error, self.key)
                if (error.code == 400 and episode == 'a-check' and self.real_provider_calls == 1
                        and self.upstream_temperature == 0 and temperature_constraint(detail)):
                    entry['outcome'] = 'preflight_temp0_rejected_400'
                    self.budget.settle(rid, dict(prompt_tokens=0, completion_tokens=0, total_tokens=0))
                    self.upstream_temperature = 1.0
                    raise TemperatureRejected() from None
            with self.budget.lock:
                row = self.budget.db.execute('SELECT state FROM events WHERE id=?', (rid,)).fetchone()
                if row == ('pending',):
                    self.budget.unknown(rid, type(error).__name__)
            raise
        finally:
            entry['latency_seconds'] = time.monotonic() - started
            with self.lock:
                raw = self.rawdir / (rid + '.sse')
                if raw.exists():
                    entry['sse_sha256'] = sha256(raw.read_bytes()).hexdigest()
                self.events.append(entry)
                data = json.dumps(entry, ensure_ascii=False)
                if len(self.key) >= 16 and self.key in data:
                    self.budget_stopped = True
                    raise PermissionError('Unsafe provider evidence')
                (self.rawdir / (rid + '.json')).write_text(data + '\n')
