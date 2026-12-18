"""ROCK gateway client for the trusted Nebula worker."""

from datetime import datetime
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import http.client

if __package__:
    AUTH=dict(lifetime_grace_seconds=30,lifetime_poll_seconds=3,cleanup_seconds=180)
else:
    from policy import AUTH


class ReadFailure(RuntimeError):
    # Only explicit, host-generated read operations can catch and retry this.
    def __init__(self,reason):
        super().__init__(reason)
        self.reason=reason


def read_only(operation,on_retry=None):
    for i in range(4):
        try:
            return operation()
        except ReadFailure as error:
            if i==3:raise
            if on_retry:on_retry(error,i+1)
            time.sleep((.25,.5,1.)[i])


class TransientStartup(RuntimeError):
    """Transport failure during submission or pre-running status polling."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def label(value):
    text = str(value or '').lower()
    return text if re.fullmatch('[a-z_][a-z0-9_-]{0,39}', text) else None


def observed_seconds(value):
    if isinstance(value, int) or isinstance(value, float) and math.isfinite(value):
        return value
    return None


def valid_lifetime(value, requested=4200):
    """ROCK can renew auto_stop_time relative to the original start time."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 3600 <= value <= 86400)


def disk_size(value):
    """Normalize reported rootfs units. Keep missing status distinct from requested disk."""
    if value is None:
        return None
    size = re.sub(r'\.0+(?=[a-z]|$)', '', str(value).strip().lower().replace(' ', ''))
    if size in ('20', '20g', '20gi', '20gb', '20gib', '20480m', '20480mi', '20480mib', '21474836480'):
        return '20g'
    return size if re.fullmatch(r'[0-9]{1,15}(?:[gm]i?b?)?', size) else 'unrecognized'


class RockAPI:
    BASE = 'https://xrl.alibaba-inc.com/apis/envs/sandbox/v1/'
    PROJECT = 'my_project'
    TERMINAL = {'stopped', 'deleted', 'failed', 'expired'}

    def __init__(self, key, user_id, cluster='vpc-sg-a', *, min_start_interval=8.0):
        if not key or not str(user_id).isdigit():
            raise ValueError('Missing scoped ROCK project credential or operator ID')
        if cluster != 'vpc-sg-a' or min_start_interval < 0.1:
            raise PermissionError('Unapproved cluster or pacing')
        self.lock = threading.RLock()
        self.start_lock = threading.Lock()
        self.min_start_interval = min_start_interval
        self.last_start = None
        self.stop_errors = []
        self.start_times = {}
        self.first_reply = {}
        self.limits = set()
        self.pull_limits = set()
        self.images = {}
        self.all_experiments = []
        self.startup_attempts = []
        self.created = {}
        self.submitted = set()
        self.observations = {}
        self.key, self.user_id = key, str(user_id)
        self.diagnostic=threading.local()
        self.headers = {'XRL-Authorization': 'Bearer ' + key, 'X-Cluster': cluster,
                        'X-User-Id': self.user_id, 'ROUTE-KEY': uuid.uuid4().hex}

    def _request(self, endpoint, data=None, *, headers=None, timeout=20, query=None):
        if endpoint in ('actions/search','get_status'):
            return read_only(lambda:self._once(endpoint,data,headers=headers,timeout=timeout,query=query))
        return self._once(endpoint,data,headers=headers,timeout=timeout,query=query)

    def _once(self, endpoint, data=None, *, headers=None, timeout=20, query=None):
        self.diagnostic.fields={}
        url = self.BASE + endpoint + ('?' + urllib.parse.urlencode(query) if query else '')
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(url, body, {
            'Content-Type': 'application/json', 'Accept': 'application/json', **(headers or self.headers),
        })
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
            with opener.open(request, timeout=timeout) as response:
                request_id=response.headers.get('x-request-id') or response.headers.get('eagleeye-traceid')
                self.diagnostic.fields={'http':response.status}
                if request_id:
                    import hashlib
                    self.diagnostic.fields['request_id_sha256']=hashlib.sha256(request_id.encode()).hexdigest()
                payload = response.read(16 * 1024**2 + 1)
            if len(payload) > 16 * 1024**2:
                raise RuntimeError('ROCK response over local collection limit')
            doc = json.loads(payload)
        except PermissionError:
            raise
        except urllib.error.HTTPError as error:
            self.diagnostic.fields={'http':error.code}
            if error.code == 429:
                raise RuntimeError('ROCK HTTP 429') from None
            if error.code in (401, 403):
                raise PermissionError('ROCK access denied') from None
            if 400 <= error.code < 500 and error.code not in (408, 429):
                raise ValueError('ROCK rejected request') from None
            raise ReadFailure('http_'+str(error.code)) from None
        except (OSError, ValueError, http.client.HTTPException):
            raise ReadFailure('transport_or_json') from None
        if not isinstance(doc,dict):raise ReadFailure('invalid_response')
        code=str(doc.get('code',''))
        if re.fullmatch(r'[0-9]{1,8}',code):self.diagnostic.fields['business_code']=code
        detail=' '.join(str(doc.get(k,'')) for k in ('code','status','message','error','error_msg','msg')).lower()
        search_success = endpoint == 'actions/search' and isinstance(doc.get('result'), dict) and 'total' in doc['result']
        if not search_success and doc.get('status') != 'Success' and doc.get('code') not in (0, '0'):
            if code in ('401','403') or re.search(r'forbidden|unauthorized|permission|access.denied|invalid.*key|\b40[13]\b',detail):
                raise PermissionError('ROCK access denied')
            if any(x in detail for x in ('429','ratelimit','rate limit','too many requests','throttl')):
                raise RuntimeError('ROCK HTTP 429')
            raise ReadFailure('application_error')
        return doc.get('result', doc.get('data'))

    def list_active(self, experiment):
        results = []
        page = 1
        while True:
            info = self._request('actions/search',
                                 {'experimentId': experiment, 'pageNum': page, 'pageSize': 20,
                                  'status': ['RUNNING', 'PENDING']},
                                 query={'projectName': self.PROJECT, 'key': self.key},
                                 headers={'x-oneconsole-buc-empid': self.user_id, 'XRL-Authorization': self.headers['XRL-Authorization']})
            rows = info['list'] if 'list' in info else info['sandboxes'] if 'sandboxes' in info else info['items']
            total = info['total'] if 'total' in info else info['pagination']['total']
            if any(row['namespace'] != self.PROJECT or row['experimentId'] != experiment for row in rows):
                raise PermissionError('ROCK search returned a different experiment or project')
            results.extend(rows)
            if len(results) == total:
                return results
            if len(results) > total or not rows or page >= 25:
                raise RuntimeError('ROCK search paging is inconsistent')
            page += 1

    def status(self, sid, *, timeout=20):
        result = self._request('get_status', timeout=timeout, query={'sandbox_id': sid, 'include_all_states': 'true'})

        def field(*names, default=None):
            return next((result[k] for k in names if k in result), default)

        metadata = field('metadata') or {}
        spec = field('spec', 'config') or {}
        lifetime = field('auto_clear_seconds', 'autoClearSeconds')
        if lifetime is None:
            lifetime = spec.get('auto_clear_seconds', spec.get('autoClearSeconds'))
        if lifetime is None:
            minutes = field('auto_clear_time_minutes', 'autoClearTimeMinutes')
            if minutes is not None:
                lifetime = minutes * 60
        if lifetime is None and result.get('auto_stop_time') and result.get('start_time'):
            stop_time = datetime.fromisoformat(result['auto_stop_time'].replace('Z', '+00:00'))
            start_time = datetime.fromisoformat(result['start_time'].replace('Z', '+00:00'))
            lifetime = (stop_time - start_time).total_seconds()
        disk = field('disk_limit_rootfs', 'diskLimitRootfs') or field('disk', default=spec.get('disk'))
        stages = metadata.get('stages') or {}
        stages = {label(k): label(v.get('status')) for k, v in stages.items()
                  if label(k) and isinstance(v, dict)} if isinstance(stages, dict) else {}
        return {'sandboxId': field('sandbox_id', 'sandboxId', default=sid),
                'namespace': field('namespace', default=metadata.get('namespace')),
                'experimentId': field('experiment_id', 'experimentId', default=metadata.get('experimentId')),
                'image': field('image', default=spec.get('image')),
                'state': str(field('state', default='')).lower(),
                'isAlive': field('is_alive', 'isAlive', 'alive', default=False),
                'auto_clear_seconds': observed_seconds(lifetime), 'disk': disk_size(disk),
                'runtime_digest_exposed': any(result.get(name) for name in ('imageDigest', 'imageId', 'image_digest')),
                'stages': stages, 'pull_status': stages.get('image_pull'),
                'pull_rate_limited': any(token in str(metadata).lower() for token in
                                         ('toomanyrequests', 'rate limit', '429 too many'))}

    def start(self, experiment, image, lifetime, *, start_timeout=420, poll_interval=7):
        if lifetime != 4200:
            raise PermissionError('Unapproved auto-clear interval')
        with self.lock:
            if experiment in self.all_experiments:
                raise PermissionError('Experiment reuse is forbidden')
            self.all_experiments.append(experiment)
            self.images[experiment] = image
        if self.list_active(experiment):
            raise PermissionError('New ROCK experiment is not empty')
        data = {'image': image, 'auto_clear_time': lifetime // 60, 'auto_clear_time_minutes': lifetime // 60,
                'auto_delete_seconds': 0, 'startup_timeout': min(720, max(300, int(start_timeout))), 'memory': '4g', 'cpus': 2,
                'image_os': 'linux', 'use_kata_runtime': False, 'disk': '20g'}
        headers = {**self.headers, 'X-Experiment-Id': experiment}
        # Serialize submissions only. Queuing for a turn does not consume startup time.
        with self.start_lock:
            if self.last_start is not None:
                delay = self.last_start + self.min_start_interval - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
            with self.lock:
                self.submitted.add(experiment)
                self.observations[experiment] = dict(disk_requested=data['disk'])
                began = self.last_start = self.start_times[experiment] = time.monotonic()
            try:
                result = self._request('start_async', data, headers=headers, timeout=min(20, start_timeout))
            except RuntimeError as exc:
                if '429' in str(exc):
                    self.limits.add(experiment)
                    raise
                raise TransientStartup('start_async') from exc
            finally:
                self.first_reply[experiment] = time.monotonic()-began
        sid = (result.get('sandboxId') or result.get('sandbox_id')) if isinstance(result, dict) else None
        if not isinstance(sid, str) or not sid:
            raise TransientStartup('start_async')
        with self.lock:
            if sid in self.created.values():
                raise PermissionError('ROCK reused a sandbox')
            self.created[experiment] = sid
        deadline = began + start_timeout
        grace = None
        polls = 0
        status = None
        while True:
            remaining = (deadline if grace is None else grace) - time.monotonic()
            if remaining <= 0:
                if grace is not None:
                    return status  # verify_live must reject the missing lifetime.
                break
            if grace is not None:
                polls += 1
            try:
                current = self.status(sid, timeout=min(20, remaining))
            except RuntimeError as exc:
                if '429' in str(exc):
                    self.limits.add(experiment)
                    raise
                raise TransientStartup('status') from exc
            now = time.monotonic()
            if now > deadline or (grace is not None and now > grace):
                if grace is not None:
                    return status
                break
            status = current
            elapsed = now - began
            with self.lock:
                if status.get('pull_rate_limited'):
                    self.pull_limits.add(experiment)
                self.observations[experiment] = dict(
                    state=label(status['state']), isAlive=status['isAlive'] is True,
                    disk_requested=data['disk'], disk_observed=status.get('disk'),
                    auto_clear_seconds=observed_seconds(status.get('auto_clear_seconds')),
                    pull_status=label(status.get('pull_status')),
                    pull_rate_limited=status.get('pull_rate_limited') is True,
                    lifetime_repolls=polls, stages=status.get('stages', {}), elapsed_seconds=round(elapsed, 3))
            if (status['sandboxId'] != sid or status['namespace'] != self.PROJECT
                    or status['experimentId'] != experiment or status['image'] != image):
                raise PermissionError('ROCK startup identity mismatch')
            if status['state'] == 'running' and status['isAlive'] is True:
                if status.get('auto_clear_seconds') is not None:
                    return status
                if grace is None:
                    grace = min(deadline, now + AUTH['lifetime_grace_seconds'])
                time.sleep(min(AUTH['lifetime_poll_seconds'], max(0, grace - time.monotonic())))
                continue
            if grace is not None and status['state'] not in self.TERMINAL:
                raise PermissionError('ROCK lost liveness during lifetime verification')
            if status['state'] in self.TERMINAL:
                raise RuntimeError('ROCK instance reached terminal state before startup')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(poll_interval, remaining))
        raise TimeoutError('ROCK start window exhausted')

    def execute(self, sid, command, *, timeout):
        return self._request('execute', {'sandbox_id': sid, 'command': ['sh', '-c', command],
                                         'timeout': timeout + 20}, timeout=timeout + 30)

    def write_text(self, sid, path, content):
        self._request('write_file', {'sandbox_id': sid, 'path': path, 'content': content, 'encoding': 'utf-8'})

    def close_experiment(self, experiment, sid=None):
        with self.lock:
            if experiment not in self.submitted:
                raise PermissionError('Never stop an experiment that failed the empty-scope check')
            sid = sid or self.created.get(experiment)
            if self.created.get(experiment) != sid:
                raise PermissionError('Unexpected ROCK stop target')
        deadline = time.monotonic() + AUTH['cleanup_seconds']
        consecutive_empty = 0
        while time.monotonic() < deadline:
            rows = self.list_active(experiment)
            active = {row['sandboxId'] for row in rows}
            if sid is None and active:
                # Lost start response. Bind only a unique, independently verified match.
                if len(active) != 1:
                    raise PermissionError('Ambiguous ROCK recovery')
                candidate, = active
                state = self.status(candidate)
                if (state['sandboxId'] != candidate or state['namespace'] != self.PROJECT
                        or state['experimentId'] != experiment or state['image'] != self.images[experiment]):
                    raise PermissionError('Unverified ROCK recovery')
                with self.lock:
                    if candidate in self.created.values():
                        raise PermissionError('ROCK identity already bound')
                    sid = self.created[experiment] = candidate
            if sid is not None:
                if active - {sid}:
                    raise PermissionError('Unexpected additional ROCK identity')
                state = self.status(sid)
                if state['sandboxId'] != sid or state['namespace'] != self.PROJECT or state['experimentId'] != experiment:
                    raise PermissionError('ROCK stop scope mismatch')
                if state['state'] not in self.TERMINAL or state['isAlive']:
                    active.add(sid)
            if not active:
                consecutive_empty += 1
                if consecutive_empty == 2:
                    return
            else:
                consecutive_empty = 0
                for item in active:
                    try:
                        self._request('stop', {'sandbox_id': item})
                    except RuntimeError as error:
                        if '429' in str(error):raise
                        # A lost acknowledgement can mean the instance already stopped.
                        # Re-read authoritative state before any further scoped stop.
                        with self.lock:
                            self.stop_errors.append(type(error).__name__)
            time.sleep(min(4, max(0, deadline - time.monotonic())))
        raise RuntimeError('ROCK cleanup did not reach verified zero')
