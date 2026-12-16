"""ROCK gateway client for the trusted Nebula worker."""

from datetime import datetime
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def label(value):
    text = str(value or '').lower()
    return text if re.fullmatch('[a-z_][a-z0-9_-]{0,39}', text) else None


class RockAPI:
    BASE = 'https://xrl.alibaba-inc.com/apis/envs/sandbox/v1/'
    PROJECT = 'my_project'
    TERMINAL = {'stopped', 'deleted', 'failed', 'expired'}

    def __init__(self, key, user_id, cluster='vpc-sg-a'):
        if not key or not str(user_id).isdigit():
            raise ValueError('Missing scoped ROCK project credential or operator ID')
        self.lock = threading.RLock()
        self.all_experiments = []
        self.startup_attempts = []
        self.created = {}
        self.submitted = set()
        self.observations = {}
        self.key, self.user_id = key, str(user_id)
        self.headers = {'XRL-Authorization': 'Bearer ' + key, 'X-Cluster': cluster,
                        'X-User-Id': self.user_id, 'ROUTE-KEY': uuid.uuid4().hex}

    def _request(self, endpoint, data=None, *, headers=None, timeout=20, query=None):
        url = self.BASE + endpoint + ('?' + urllib.parse.urlencode(query) if query else '')
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(url, body, {
            'Content-Type': 'application/json', 'Accept': 'application/json', **(headers or self.headers),
        })
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
            with opener.open(request, timeout=timeout) as response:
                payload = response.read(16 * 1024**2 + 1)
            if len(payload) > 16 * 1024**2:
                raise RuntimeError('ROCK response over local collection limit')
            doc = json.loads(payload)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f'ROCK {endpoint} HTTP {error.code}') from None
        except (OSError, ValueError):
            raise RuntimeError(f'ROCK {endpoint} transport or JSON error') from None
        search_success = endpoint == 'actions/search' and isinstance(doc.get('result'), dict) and 'total' in doc['result']
        if not search_success and doc.get('status') != 'Success' and doc.get('code') not in (0, '0'):
            raise RuntimeError(f'ROCK {endpoint} application error')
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

    def status(self, sid):
        result = self._request('get_status', query={'sandbox_id': sid, 'include_all_states': 'true'})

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
            lifetime = int((stop_time - start_time).total_seconds())
        stages = metadata.get('stages') or {}
        stages = {label(k): label(v.get('status')) for k, v in stages.items()
                  if label(k) and isinstance(v, dict)} if isinstance(stages, dict) else {}
        return {'sandboxId': field('sandbox_id', 'sandboxId', default=sid),
                'namespace': field('namespace', default=metadata.get('namespace')),
                'experimentId': field('experiment_id', 'experimentId', default=metadata.get('experimentId')),
                'image': field('image', default=spec.get('image')),
                'state': str(field('state', default='')).lower(),
                'isAlive': field('is_alive', 'isAlive', 'alive', default=False),
                'auto_clear_seconds': lifetime,
                'runtime_digest_exposed': any(result.get(name) for name in ('imageDigest', 'imageId', 'image_digest')),
                'stages': stages, 'pull_status': stages.get('image_pull'),
                'pull_rate_limited': any(token in str(metadata).lower() for token in
                                         ('toomanyrequests', 'rate limit', '429 too many'))}

    def start(self, experiment, image, lifetime, *, start_timeout=360, poll_interval=7):
        with self.lock:
            if experiment in self.all_experiments:
                raise PermissionError('Experiment reuse is forbidden')
            self.all_experiments.append(experiment)
        began = time.monotonic()
        if self.list_active(experiment):
            raise PermissionError('New ROCK experiment is not empty')
        data = {'image': image, 'auto_clear_time': lifetime // 60, 'auto_clear_time_minutes': lifetime // 60,
                'auto_delete_seconds': 0, 'startup_timeout': min(720, max(360, int(start_timeout))), 'memory': '4g', 'cpus': 2,
                'image_os': 'linux', 'use_kata_runtime': False, 'disk': '50g'}
        headers = {**self.headers, 'X-Experiment-Id': experiment}
        with self.lock:
            self.submitted.add(experiment)
        result = self._request('start_async', data, headers=headers)
        sid = result.get('sandboxId') or result.get('sandbox_id')
        if not sid:
            raise RuntimeError('ROCK start did not return a sandbox identity')
        with self.lock:
            self.created[experiment] = sid
        deadline = began + start_timeout
        while True:
            status = self.status(sid)
            elapsed = time.monotonic() - began
            with self.lock:
                self.observations[experiment] = dict(
                    state=label(status['state']), isAlive=status['isAlive'] is True,
                    pull_status=label(status.get('pull_status')),
                    pull_rate_limited=status.get('pull_rate_limited') is True,
                    stages=status.get('stages', {}), elapsed_seconds=round(elapsed, 3))
            if (status['sandboxId'] != sid or status['namespace'] != self.PROJECT
                    or status['experimentId'] != experiment or status['image'] != image):
                raise PermissionError('ROCK startup identity mismatch')
            if status['state'] == 'running' and status['isAlive'] is True:
                return status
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
        deadline = time.monotonic() + 120
        consecutive_empty = 0
        while time.monotonic() < deadline:
            rows = self.list_active(experiment)
            active = {row['sandboxId'] for row in rows}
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
                    self._request('stop', {'sandbox_id': item})
            time.sleep(4)
        raise RuntimeError('ROCK cleanup did not reach verified zero')
