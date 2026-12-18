"""Trusted host side of the existing SWE task RPC contract."""

from contextlib import AbstractContextManager
from hashlib import sha256
import re
import time
import shlex
import threading
import uuid
import base64
import binascii
if __package__:from .rock_api import read_only,ReadFailure
else:from rock_api import read_only,ReadFailure
BLOCK=32768

if __package__:
    from .rock_api import label, RockAPI, TransientStartup, valid_lifetime, observed_seconds
else:
    from rock_api import label, RockAPI, TransientStartup, valid_lifetime, observed_seconds

_ISOLATE = ('unshare --net -- /bin/sh -c ' + shlex.quote(
    'set -eu; if command -v ip >/dev/null; then ip link set lo up; fi; '
    'exec setpriv --reuid=65534 --regid=65534 --clear-groups --bounding-set=-all '
    '--inh-caps=-all --ambient-caps=-all --no-new-privs env -i '
    'PATH=/opt/conda/envs/testbed/bin:/opt/miniconda3/envs/testbed/bin:/opt/conda/bin:/opt/miniconda3/bin:/usr/local/bin:/usr/bin:/bin HOME=/tmp/swe-home "$@"'
) + ' sh')
_PROBE = (
    'set -eu; test "$(id -u)" -eq 65534; test "$(id -g)" -eq 65534; '
    'test "$(id -G)" = 65534; cat /proc/self/status; cat /proc/net/route; '
    'test "$(awk -F: \'NR>2 {gsub(/ /,"",$1); print $1}\' /proc/net/dev)" = lo; '
    'test "$(awk \'NR>1 && NF {n++} END {print n+0}\' /proc/net/route)" = 0; echo lo'
)


class ROCKContainerSession(AbstractContextManager):
    """Bind a single immutable image and clean up its uniquely named sandbox."""

    def __init__(self, api, image, head, slots, *, auto_clear=4200, command_timeout=120, scrub_git=True,
                 max_start_attempts=5, start_timeout=420, purpose=None):
        if not re.fullmatch(r'[^\s@]+@sha256:[0-9a-f]{64}', image):
            raise ValueError('Expected an immutable image reference')
        if not re.fullmatch(r'[0-9a-f]{40}', head) or auto_clear < 3600:
            raise ValueError('Invalid expected HEAD or sandbox lifetime')
        self.api, self.image, self.head, self.slots = api, image, head, slots
        assert type(command_timeout) is int and command_timeout > 0
        self.lifetime, self.timeout = auto_clear, command_timeout
        self.scrub_git = scrub_git
        if type(max_start_attempts) is not int or not 1 <= max_start_attempts <= 5 or start_timeout <= 0:
            raise ValueError('Invalid startup policy')
        self.max_start_attempts, self.start_timeout = max_start_attempts, start_timeout
        self.startup_attempts = []
        self.purpose = purpose or {}
        self.experiment = 'phase2c-1a-' + uuid.uuid4().hex
        self.model_calls = 0
        self._open = False
        self.sid = None
        self.allocated = False
        self.ready = False
        self.lock = threading.RLock()
        self.receipts = []
        self.read_retries=[]
        self.step = 'initial'
        self.started = None
        self.command_failure = None
        self.auto_clear_seconds = None
        self.disk_observed = None

    def _exec(self, command, *, require_success=True):
        result = self.api.execute(self.sid, command, timeout=self.timeout)
        if not isinstance(result,dict) or type(result.get('exit_code')) is not int or not all(isinstance(result.get(k), str) for k in ('stdout', 'stderr')):
            raise ReadFailure('response_schema')
        if require_success and result['exit_code']:
            self.command_failure = {'code': result['exit_code'],
                                    'stderr_sha256': sha256(result['stderr'].encode()).hexdigest(),
                                    'category': next((tag for tag in ('dubious ownership', 'Permission denied',
                                        'Operation not permitted', 'not found', 'already exists', 'failed to add',
                                        'No space left', 'Author identity unknown') if tag in result['stderr']), None)}
            raise RuntimeError(f'ROCK command exited with code {result["exit_code"]}')
        return result

    def _reclaim(self):
        if self._open:
            self._open = False
            with self.api.lock:
                if self.experiment not in self.api.submitted:
                    return False
            self.api.close_experiment(self.experiment, self.sid)
            if self.api.list_active(self.experiment):
                raise RuntimeError('Failed to verify ROCK reclamation')
            self.sid = None
            return True

    def _launch(self):
        for attempt in range(1, self.max_start_attempts + 1):
            if self.model_calls:
                raise PermissionError('Startup after dispatch forbidden')
            self.experiment = self.purpose.get('experiment_prefix', 'phase2c-1a-' + uuid.uuid4().hex) + '-' + str(attempt)
            began = time.monotonic()
            self._open = True
            row = dict(**self.purpose, attempt=attempt, experiment=self.experiment, outcome='failed',
                       reclaimed_verified_zero=False)
            try:
                status = self.api.start(self.experiment, self.image, self.lifetime,
                                        start_timeout=self.start_timeout)
                self.sid = status['sandboxId']
                row['outcome'] = 'running'
                return status
            except BaseException as error:
                with self.api.lock:
                    self.sid = self.api.created.get(self.experiment)
                    state = self.api.observations.get(self.experiment, {}).get('state')
                pending = isinstance(error, TimeoutError) and state == 'pending'
                terminal = isinstance(error, RuntimeError) and state in RockAPI.TERMINAL
                transient = isinstance(error, TransientStartup) and state in (None, 'pending', 'starting', 'creating', 'running')
                if pending or terminal:
                    row['outcome'] = 'pending_timeout' if pending else 'terminal'
                elif transient:
                    row['outcome'] = 'transient'
                    row['operation'] = 'status' if self.sid else 'start_async'
                row['reclaimed_verified_zero'] = self._reclaim()
                if (isinstance(error, PermissionError) or '429' in str(error) or not (pending or terminal or transient)
                        or not row['reclaimed_verified_zero'] or attempt == self.max_start_attempts or self.model_calls):
                    raise
                row['backoff_seconds'] = 10 * attempt
                time.sleep(row['backoff_seconds'])
            finally:
                with self.api.lock:
                    row['submitted_monotonic'] = self.api.start_times.get(self.experiment)
                    last = self.api.observations.get(self.experiment, {})
                    self.auto_clear_seconds = last.get('auto_clear_seconds')
                    self.disk_observed = last.get('disk_observed')
                    row.update(lifetime_repolls=last.get('lifetime_repolls', 0),
                               auto_clear_seconds=self.auto_clear_seconds, disk_requested=last.get('disk_requested'),
                               disk_observed=self.disk_observed, elapsed_seconds=last.get('elapsed_seconds', round(time.monotonic() - began, 3)),
                               last_state=label(last.get('state')),
                               pull_status=label(last.get('pull_status')),
                               pull_rate_limited=last.get('pull_rate_limited') is True)
                    self.startup_attempts.append(row)
                    self.api.startup_attempts.append(row.copy())

    def verify_live(self, status):
        auto_clear = status.get('auto_clear_seconds')
        self.auto_clear_seconds = observed_seconds(auto_clear)
        self.disk_observed = status.get('disk')
        if (status['sandboxId'] != self.sid or status['namespace'] != 'my_project'
                or status['experimentId'] != self.experiment or status['image'] != self.image
                or status['state'] != 'running' or status['isAlive'] is not True
                or not valid_lifetime(auto_clear, self.lifetime)
                or self.disk_observed != '20g'):
            raise PermissionError('ROCK lifecycle or image evidence mismatched')

    def start(self):
        with self.lock:
            if self.ready:
                return True
            if self.started is not None or self.model_calls:
                raise PermissionError('A ROCK session may only start once')
            if not self.slots.acquire(timeout=self.timeout):
                raise TimeoutError('ROCK host concurrency limit reached')
            self.allocated = True
            try:
                self.started = time.monotonic()
                self.step = 'startup'
                status = self._launch()
                self.step = 'lifecycle'
                with self.api.lock:
                    if self.api.created.get(self.experiment) != self.sid:
                        raise PermissionError('Unexpected startup identity')
                self.verify_live(status)
                self.step = 'head'
                self.actual = self._exec('git -c safe.directory=/testbed -C /testbed rev-parse HEAD')['stdout'].strip()
                if not re.fullmatch('[0-9a-f]{40}', self.actual):
                    raise PermissionError('Malformed HEAD')
                if self.actual != self.head:
                    if not self.purpose.get('marker_only'):
                        raise PermissionError('ROCK base commit mismatch')
                    # Metadata only. A mismatched image is never exposed to any actor.
                    self.ahead = self._exec('git -c safe.directory=/testbed -C /testbed rev-list --count '
                                             + self.head + '..HEAD', require_success=False)['stdout'].strip()
                else:
                    self.ahead = '0'
                self.step = 'ownership'
                self._exec('install -d -m 700 -o 65534 -g 65534 /tmp/swe-home && '
                           'mkdir -m 700 /opt/phase2c-logs && chown -Rh 65534:65534 /testbed && '
                           'test "$(stat -c %u:%g /testbed)" = 65534:65534')
                self.step = 'isolation'
                probe = self._exec(_ISOLATE + ' /bin/sh -c ' + shlex.quote(_PROBE))['stdout']
                fields = dict(re.findall(r'^(Cap\w+|NoNewPrivs):\s*(\w+)\s*$', probe, re.MULTILINE))
                if (fields.get('NoNewPrivs') != '1'
                        or any(fields.get(key) != '0000000000000000'
                               for key in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb'))
                        or not re.search(r'^lo$', probe, re.MULTILINE)
                        or re.search(r'^\w+\s+00000000\s', probe, re.MULTILINE)):
                    raise PermissionError('ROCK work process isolation evidence mismatched')
                self.isolation = dict(uid=65534, gid=65534, no_new_privs=1, capabilities=0, interfaces=['lo'],
                                      routes=0, probe_sha256=sha256(probe.encode()).hexdigest())
                # Match existing SWE no-history policy before exposing the task.
                script = ('set -eu; cd /testbed; rm -rf -- .git; git init -q; '
                          'git config user.email fixture@local; git config user.name executor; '
                          'git add -A; git commit -qm baseline')
                self.step = 'git_baseline'
                if self.scrub_git:
                    self._exec(_ISOLATE + ' /bin/sh -c ' + shlex.quote(script))
                self.step = 'ready'
                self.ready = True
                return True
            except BaseException:
                self.close()
                raise

    def _read(self,step,command,parse):
        self.step=step
        def once():
            result=self._exec(command)
            return parse(result['stdout'])
        def record(exc,attempt):
            self.read_retries.append(dict(step=step,attempt=attempt,reason=exc.reason,
                **getattr(getattr(self.api,'diagnostic',None),'fields',{})))
        return read_only(once,record)

    def _stream(self,path,stream):
        # Paths are generated by the trusted host, never by the task.
        assert re.fullmatch(r'/opt/phase2c-logs/[a-f0-9]{32}\.(out|err)',path)
        def metadata(text):
            fields=text.split()
            if len(fields)!=3 or not fields[0].isdigit() or not re.fullmatch('[0-9a-f]{64}',fields[1]) or fields[2]!=path:
                raise ReadFailure('metadata_schema')
            return int(fields[0]),fields[1]
        size,expected=self._read('sha256_'+stream,
            f'stat -c %s -- {path} && sha256sum -- {path}',metadata)
        data=bytearray()
        for index in range((size+BLOCK-1)//BLOCK):
            def parse(text):
                try:block=base64.b64decode(text.strip(),validate=True)
                except (ValueError,binascii.Error):raise ReadFailure('invalid_base64') from None
                if len(block)!=min(size-len(data),BLOCK):raise ReadFailure('short_block')
                return block
            data.extend(self._read('base64_'+stream,
                f'dd if={path} bs={BLOCK} skip={index} count=1 status=none | base64 -w 0',parse))
        self.step='verify_'+stream
        if len(data)!=size or sha256(data).hexdigest()!=expected:
            raise RuntimeError('ROCK command log hash mismatch')
        return bytes(data)

    def _logged(self, script, *, limited=False):
        if not self.ready:
            raise PermissionError('ROCK session has not passed its isolation checks')
        if not isinstance(script, str):
            raise TypeError('Expected a shell command string')
        # Keep model commands in argv after the privilege boundary. Root
        # redirections only reference host-generated paths.
        base = '/opt/phase2c-logs/' + uuid.uuid4().hex
        wrapped = '/bin/bash --noprofile --norc -c ' + shlex.quote('cd /testbed || exit 1; ' + script)
        if limited:
            wrapped = f'/usr/bin/timeout -k 5 {self.timeout} ' + wrapped
        self.step='command_once'
        result = self._exec(f'{_ISOLATE} {wrapped} >{base}.out 2>{base}.err', require_success=False)
        out=self._stream(base+'.out','stdout')
        err=self._stream(base+'.err','stderr')
        self.last_raw=(out,err)
        self.receipts.append(dict(exit_code=result['exit_code'],stdout_bytes=len(out),stderr_bytes=len(err),
            stdout_sha256=sha256(out).hexdigest(),stderr_sha256=sha256(err).hexdigest()))
        self.step='complete'
        return result['exit_code'],out.decode('utf-8',errors='replace' if limited else 'strict'),err.decode('utf-8',errors='replace')

    def execute(self, command):
        with self.lock:
            if not self.ready:
                raise PermissionError('ROCK session has not passed its isolation checks')
            code, out, error = self._logged(command, limited=True)
            if code == 124:
                return (f"ERROR: command timed out after {self.timeout}s. Do not re-run "
                        "the same command — narrow it (single test file or -k pattern, e.g. "
                        "`python -m pytest path/to/test_one.py -x -q`) so it fits the limit.")
            from verse.runtime.swe_env import truncate_observation
            return truncate_observation(out + (f'\n{error}' if error else ''))

    def preflight(self):
        code, _, _ = self._logged('git check-ignore --no-index -q -- phase2c_native_probe.py')
        if code != 1:
            raise PermissionError('Probe file eligibility failed')
        code, out, _ = self._logged('which python && which pytest && python -m pytest --version')
        paths = out.splitlines()
        if (code or len(paths) < 3 or not re.fullmatch(r'/opt/(conda|miniconda3)/envs/testbed/bin/python', paths[0])
                or paths[1] != paths[0][:-6] + 'pytest' or not any(x.startswith('pytest ') for x in paths[2:])):
            raise RuntimeError('Testbed interpreter check failed')
        return {'git_check_ignore_exit': 1, 'python_testbed': True, 'pytest_testbed': True,
                'pytest_version_exit': 0, 'model_calls': 0, 'status': 'passed'}

    def get_patch(self):
        with self.lock:
            excludes = (
                " ':(exclude)*.pyc' ':(exclude)**/__pycache__/**' ':(exclude).git/**' "
                "':(exclude)*.egg-info/**' ':(exclude)**/*.so' ':(exclude).pytest_cache/**' "
                "':(exclude)build/**' ':(exclude)dist/**'"
            )
            code, patch, _ = self._logged('git add -N . && git diff HEAD -- . ' + excludes)
            if code:
                raise RuntimeError('ROCK patch extraction failed')
            return patch

    def official_grade(self, script, model_patch, test_patch):
        if self.scrub_git or not self.ready:
            raise PermissionError('Official grader requires a fresh verified unmodified git history')
        self._exec('mkdir -m 755 /t2e')
        for filename, value in (('eval.sh', script), ('model.patch', model_patch), ('test.patch', test_patch)):
            path = '/t2e/' + filename
            self.api.write_text(self.sid, path, value)
            self._exec(f'chmod a+r {path}')
            observed = self._read('grader_input_hash',f'sha256sum -- {path}',lambda text:text.split()[0])
            if observed != sha256(value.encode()).hexdigest():
                raise RuntimeError('ROCK grader input hash mismatch')
        code, out, err = self._logged('/bin/bash /t2e/eval.sh', limited=True)
        if code == 124:
            raise RuntimeError('Official grading timed out')
        return self.last_raw[0]+b'\n'+self.last_raw[1]

    def close(self):
        with self.lock:
            if self.allocated:
                self.ready = False
                try:
                    self._reclaim()
                finally:
                    self.allocated = False
                    self.slots.release()

    def __exit__(self, *exc):
        self.close()
