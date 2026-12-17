"""Controller-side Phase 2C orchestration. This phase injects offline roles only."""
import base64
import contextlib
import os
import sqlite3
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
if __package__:
    from .policy import *
    from .rounds import run_seed, digest_tree
    from .audit import security_audit, contamination_audit
    from .durable import persist, grade
else:
    from policy import *
    from rounds import run_seed, digest_tree
    from audit import security_audit, contamination_audit
    from durable import persist, grade

SQL = """SELECT COUNT(CASE WHEN state='pending' THEN 1 END),
COUNT(CASE WHEN state='unknown' THEN 1 END),
COUNT(CASE WHEN state='bound_violation' THEN 1 END) FROM events"""


class Adaptive:
    """Limit future acquisitions only. In-flight sessions keep their permits."""
    def __init__(self, rock_capacity, min_start_interval, clock=time.monotonic, sleep=time.sleep):
        if rock_capacity not in LEVELS or not 0.1 <= min_start_interval <= 300:
            raise ValueError('Unverified scheduler parameters')
        self.limit, self.interval = rock_capacity, min_start_interval
        self.active = self.streak = 0
        self.history = []
        self.cv = threading.Condition()
        self.pacer = threading.Lock()
        self.clock, self.sleep, self.last = clock, sleep, None

    def observe(self, outcome):
        with self.cv:
            self.streak = self.streak+1 if outcome in ('pending_timeout','rate_limited','startup_timeout') else 0
            if self.streak >= 2:
                before = self.limit
                self.limit = next((n for n in LEVELS if n < before), 6)
                self.interval = min(300, self.interval*2)
                self.history.append(dict(before=before, after=self.limit, reason=outcome,
                                         active=self.active, min_start_interval=self.interval))
                self.streak = 0
            self.cv.notify_all()

    def acquire(self, timeout):
        end = self.clock()+timeout
        with self.cv:
            if not self.cv.wait_for(lambda:self.active < self.limit,timeout):
                return False
            self.active += 1
        with self.pacer:
            wait = 0 if self.last is None else max(0,self.last+self.interval-self.clock())
            if self.clock()+wait > end:
                self.release()
                return False
            self.sleep(wait)
            self.last = self.clock()
        return True

    def release(self):
        with self.cv:
            assert self.active > 0
            self.active -= 1
            self.cv.notify_all()

    def map(self, cases, fn):
        with ThreadPoolExecutor(self.limit) as pool:
            return list(pool.map(fn,cases))

    def session(self, api, image, head, **kwargs):
        if __package__:
            from .rock_session import ROCKContainerSession
        else:
            from rock_session import ROCKContainerSession
        parent=self
        class Managed(ROCKContainerSession):
            def start(self):
                if self.ready:
                    return True
                try:
                    return super().start()
                finally:
                    for attempt in self.startup_attempts:
                        event = ('rate_limited' if attempt['pull_rate_limited'] or
                                 attempt['experiment'] in api.limits else attempt['outcome'])
                        parent.observe(event)
                    with api.start_lock:
                        api.min_start_interval=max(api.min_start_interval,parent.interval)
        return Managed(api,image,head,self,**kwargs)


class Remote:
    """OSS client lives on the trusted controller. No CLI output is parsed as a payload past its byte count."""
    def __init__(self, bucket, bucket_name, prefix):
        if not prefix.endswith('/') or '..' in prefix.split('/') or not prefix:
            raise ValueError('Unsafe prefix')
        self.bucket,self.name,self.prefix=bucket,bucket_name,prefix

    def get(self, key):
        if '..' in key.split('/') or key.startswith('/'):
            raise ValueError('Unsafe key')
        target=self.prefix+key
        if not self.bucket.object_exists(target):
            return None
        size=self.bucket.head_object(target).content_length
        raw=subprocess.run(['/usr/local/bin/ossutil','cat','oss://'+self.name+'/'+target],
                           env=clean_env(),capture_output=True,check=True,timeout=600).stdout
        if len(raw)<size:
            raise IOError('Incomplete OSS CLI body')
        return raw[:size]

    def put(self, key, data):
        if self.get(key) is None:
            self.bucket.put_object(self.prefix+key,data,headers={'x-oss-forbid-overwrite':'true'})
        if self.get(key)!=data:
            raise IOError('Independent CLI readback mismatch')
        return digest(data)


def encode_tree(path):
    digest_tree(path)
    return {p.relative_to(path).as_posix():[p.stat().st_mode & 0o777,
            base64.b64encode(p.read_bytes()).decode() if p.is_file() else None]
            for p in sorted(path.rglob('*'))}


def restore_tree(dest, tree):
    if dest.exists():
        if encode_tree(dest)!=tree:
            raise PermissionError('Local and remote checkpoint disagree')
        return
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root=Path(tmp)/'checkpoint'
        root.mkdir(mode=0o700)
        for name,(mode,data) in sorted(tree.items()):
            path=root/name
            if not name or Path(name).is_absolute() or '..' in Path(name).parts or path.exists():
                raise PermissionError('Invalid checkpoint path')
            if data is None:
                path.mkdir()
            else:
                path.write_bytes(base64.b64decode(data,validate=True))
            path.chmod(mode)
        if encode_tree(root)!=tree:
            raise PermissionError('Restore drift')
        root.rename(dest)


def check_db(db):
    if db.execute('PRAGMA integrity_check').fetchone()!=('ok',) or any(db.execute(SQL).fetchone()):
        raise PermissionError('Ledger unresolved or corrupt')


def snapshot(db, path):
    if db.in_transaction:
        raise PermissionError('Uncommitted ledger')
    with contextlib.closing(sqlite3.connect(path)) as copy:
        db.backup(copy)
        copy.execute('PRAGMA journal_mode=DELETE')
        check_db(copy)
    return path.read_bytes()


def serial(x):
    return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


class Journal:
    """One immutable round object includes the SQLite backup. Two separately verified members also live in OSS."""
    def __init__(self, remote, seed):
        if seed not in (42,43,44):
            raise ValueError('Unexpected seed')
        self.remote, self.seed = remote,seed
        self.parent=BASELINE
        self.count=0

    def key(self,n):
        return f'seed-{self.seed}/round-{n}/'

    def publish(self,n,data):
        name=self.key(n)
        for file,raw in (('checkpoint.json',serial(data['tree'])),
                         ('ledger.sqlite',base64.b64decode(data['db'],validate=True))):
            if digest(raw)!=data['sha'][file] or self.remote.put(name+file,raw)!=digest(raw):
                raise IOError('Round member mismatch')
        self.parent=digest(serial(data))
        self.count=n

    def recover(self,root,ledger):
        last=None
        gap=False
        for n in range(1,7):
            raw=self.remote.get(self.key(n)+'atomic.json')
            if raw is None:
                gap=True
                continue
            data=json.loads(raw)
            if gap or data['parent']!=self.parent or data['seed']!=self.seed or data['round']!=n or raw!=serial(data):
                raise PermissionError('Invalid remote ancestry')
            self.publish(n,data)
            restore_tree(root/f'round-{n}',data['tree'])
            last=base64.b64decode(data['db'],validate=True)
        if last is not None:
            if ledger.exists():
                if ledger.read_bytes()!=last:
                    raise PermissionError('Never overwrite an advanced ledger')
            else:
                persist(ledger,last)
        if any(p.name not in {f'round-{n}' for n in range(1,self.count+1)} for p in root.glob('round-*')):
            raise PermissionError('Unreconciled local checkpoint')

    def commit(self,directory,record,db):
        n=record['round']
        assert n==self.count+1 and record['lineage']['seed']==self.seed
        with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
            ledger=snapshot(db,Path(tmp)/'ledger.sqlite')
        tree=encode_tree(directory)
        data=dict(parent=self.parent,round=n,seed=self.seed,tree=tree,db=base64.b64encode(ledger).decode(),
                  sha={'checkpoint.json':digest(serial(tree)), 'ledger.sqlite':digest(ledger)})
        raw=serial(data)
        if self.remote.put(self.key(n)+'atomic.json',raw)!=digest(raw):
            raise IOError('Atomic readback mismatch')
        self.publish(n,data)


class SourceRuntime:
    """Host-only adapter. Actors receive scoped inputs, never the other role's transport."""
    def __init__(self, roles, db, scheduler, journal):
        self.roles,self.db,self.scheduler,self.journal=roles,db,scheduler,journal
        self.unclosed=[]
        self.round=0

    def call(self,role,timeout,**payload):
        key='executor_swe' if role=='executor' else role
        assert timeout==WALL[key]
        protocol={k:AUTH[k] for k in ('arm','seed_wisdom','temperature','enable_thinking','sdk_retries',
                                     'automatic_retries','fallback','store_diff')}
        return self.roles.invoke(role,model=MODELS[role],timeout=timeout,db=self.db,protocol=protocol,**payload)

    def inner(self,h,g,train,validation,number,*,timeout):
        self.round=number
        return self.call('optimizer',timeout,h=h,g=g,train=train,validation_size=len(validation),
                         number=number,executor=self.execute)

    def execute(self,case,h):
        return self.call('executor',WALL['executor_swe'],case=case,h=h,sessions=self.scheduler)

    def validate(self,h,validation,*,timeout):
        if timeout!=WALL['validation_aggregate']:
            raise ValueError('Wrong validation timeout')
        start=time.monotonic()
        def evaluate(case):
            answer=self.execute(case,h)
            session,instance,judge,folder=self.roles.grader(case,self.scheduler)
            evidence={}
            prefix=self.journal.key(self.round)+'grades/'+digest(case.encode())+'/'
            decision=grade(session,instance,answer['patch'],judge,folder,'official',
                           lambda name,data:self.journal.remote.put(prefix+name,data),evidence)
            if decision['cleanup']!='verified':
                self.unclosed.append(decision)
                raise PermissionError('Unverified sandbox cleanup')
            return decision['passed']
        results=self.scheduler.map(validation,evaluate)
        if time.monotonic()-start>timeout:
            raise TimeoutError('Validation deadline')
        return sum(results)/len(results)

    def outer(self,g,number,score,*,timeout):
        return self.call('outer_meta',timeout,g=g,number=number,score=score)


def resume(root,seed,split,h0,g0,score,roles,remote,rock_capacity,min_start_interval,*,banned_answers=(),test_ids=()):
    verify(AUTH)
    if not getattr(roles,'offline',False):
        raise PermissionError('Phase 2C-1B not authorized')
    root=Path(root)
    root.mkdir(parents=True,mode=0o700,exist_ok=True)
    journal=Journal(remote,seed)
    ledger=root/'ledger.sqlite'
    journal.recover(root,ledger)
    train=split['seeds'][str(seed)]
    def hard(g):
        return security_audit(g,validation_ids=split['validation']+split['final_validation'],
                              test_ids=test_ids,banned_answers=banned_answers)
    def soft(g):
        return contamination_audit(g,training_ids=train)
    with contextlib.closing(sqlite3.connect(ledger,check_same_thread=False,isolation_level=None)) as db:
        if not journal.count:
            roles.initialize(db)
        check_db(db)
        runtime=SourceRuntime(roles,db,Adaptive(rock_capacity,min_start_interval),journal)
        def commit(folder,record,restored):
            if hard(folder/'g') or soft(folder/'g')!=record['contamination']:
                raise PermissionError('Audit drift')
            if not restored:
                journal.commit(folder,record,db)
        return run_seed(root,seed=seed,split=split,h0=h0,g0=g0,baseline_score=score,
                        runtime=runtime,audits=(hard,soft),after_commit=commit)
