import json, os, uuid
from hashlib import sha256

def persist(path, data):
    """Commit once, before any teardown. Fail closed on collision or byte drift."""
    tmp = path.with_name('.' + uuid.uuid4().hex)
    try:
        with tmp.open('xb') as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        tmp.unlink(missing_ok=True)
    if path.is_symlink() or path.read_bytes() != data:
        raise IOError('Evidence readback mismatch')
    return sha256(data).hexdigest()


def upload_checkpoint(spec, payload):
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(spec['put'], payload, {
        'Content-Type': 'application/octet-stream', 'x-oss-forbid-overwrite': 'true'}, method='PUT')
    try:
        with opener.open(request, timeout=60) as reply:
            if reply.status not in (200, 201):
                raise IOError('Checkpoint rejected')
    except OSError:
        # Lost PUT acknowledgements are reconciled by readback, never a blind overwrite.
        pass
    with opener.open(spec['get'], timeout=60) as reply:
        if reply.read(len(payload) + 1) != payload:
            raise IOError('Checkpoint readback mismatch')
    return sha256(payload).hexdigest()


def commit_log(root, name, out, err, streams, metadata, remote):
    """Keep verified raw streams even if subsequent parsing or remote cleanup fails."""
    for key, value in [('stdout', out), ('stderr', err)]:
        assert len(value)==streams[key+'_bytes'] and sha256(value).hexdigest()==streams[key+'_sha256']
    log=out+b'\n'+err
    receipt=dict(metadata,streams=streams,log_sha256=persist(root/(name+'.private.log'),log))
    raw=json.dumps(receipt,sort_keys=True,allow_nan=False).encode()
    persist(root/(name+'.receipt.json'),raw)
    payload=raw+b'\n'+log
    checkpoint=remote(name,payload)
    assert checkpoint==sha256(payload).hexdigest()
    return checkpoint


def grade(session, instance, patch, judge, root, name, remote, evidence):
    """The caller supplies a fresh, trusted v14 grader session. No provider transport."""
    try:
        assert not session.scrub_git and not session.purpose.get('marker_only')
        session.start()
        assert session.actual==instance['base_commit']==session.head
        nodes=instance['FAIL_TO_PASS']+instance['PASS_TO_PASS']
        assert nodes and instance['FAIL_TO_PASS']
        script=judge._build_eval_script(instance,nodes)
        log=session.official_grade(script,patch,instance['test_patch'])
        stream=session.receipts[-1]
        raw=log if isinstance(log,bytes) else log.encode()
        log=raw.decode('utf-8',errors='replace')
        n=stream['stdout_bytes']
        assert raw[n:n+1]==b'\n'
        meta=dict(head=session.actual,image=session.image,script_sha256=sha256(script.encode()).hexdigest(),
                  patch_sha256=sha256(patch.encode()).hexdigest(),test_sha256=sha256(instance['test_patch'].encode()).hexdigest())
        evidence['checkpoint']=commit_log(root,name,raw[:n],raw[n+1:],stream,meta,remote)
        if ('>>>>> Start Test Output' not in log or '>>>>> End Test Output' not in log or
                'T2E_TEST_PATCH_FAILED' in log or not (judge._parse_pytest_log(instance,log)
                or judge._summary_counts(judge._between_sentinels(log)))):
            raise ValueError('Incomplete official result')
        evidence['passed']=bool(judge._resolved_from_log(instance,log))
        return evidence
    finally:
        try:
            session.close()
            evidence['cleanup']='verified'
        except Exception as exc:
            evidence['cleanup']='unverified'
            evidence['cleanup_error']=type(exc).__name__
