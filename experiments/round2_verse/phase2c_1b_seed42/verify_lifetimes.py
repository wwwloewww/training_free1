"""Check the failed run independently. Never infer a namespace lifetime from API request times."""
from .recovery import conflicts
from .collect import Evidence,worker,read,PUBLIC,tarfile,io
from copy import deepcopy

def validate():
    data,_=worker()
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        e=Evidence(t)
        path,=[s[7:-5] for s in e.names if s.endswith('/roles.private.json')]
        rows=e.item(path)
    a,=conflicts(rows)
    summary=read(PUBLIC/'baseline_forensics.json')
    assert all(summary['collision'][k]==v for k,v in a.items())
    assert len(rows)==10 and all(r['role']=='executor' for r in rows)
    for field,bad in [('pid',2),('visible_pids',[1,2]),('pid_namespace',rows[0]['host_pid_namespace'])]:
        clone=deepcopy(rows)
        clone[0]['identity'][field]=bad
        try:conflicts(clone)
        except PermissionError:continue
        raise AssertionError('Invalid identity escaped checking')
    # Model a later serial reuse of the very same namespace number.
    pair=sorted([deepcopy(r) for r in rows if r['run'] in (a['left'],a['right'])],key=lambda r:r['started_monotonic_ns'])
    for row in pair:row['concurrent_runs']=[]
    pair[1]['started_monotonic_ns']=pair[0]['exited_monotonic_ns']+1
    assert not conflicts(pair)
    print('10 private PID 1 observations, 1 unresolved lifecycle conflict; negative controls passed')

if __name__=='__main__':validate()
