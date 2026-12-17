"""Closed PID1 intervals. Host cleanup spans are evidence only."""
import itertools,re
from collections import Counter

def validate(records,host):
    def require(ok):
        if not ok:raise PermissionError('Invalid PID1 isolation evidence')
    require(records and len({r['run'] for r in records})==len(records))
    require(re.fullmatch(r'pid:\[[1-9]\d*\]',host))
    for r in records:
        i=r['identity']
        require(r['start_receipt']=={k:i[k] for k in ('role','uid','pid','visible_pids','pid_namespace','container_started_monotonic_ns')})
        require(i['role']==r['role'])
        require(r['host_pid_namespace']==host and i['pid_namespace']!=host)
        require(re.fullmatch(r'pid:\[[1-9]\d*\]',i['pid_namespace']))
        require(i['uid']==10001 and type(i['pid']) is int and i['pid']==1 and
                i['visible_pids']==[1] and type(i['visible_pids'][0]) is int)
        if r['role']=='executor':require(i['g_assets_absent'] is True)
        t=[r[k+'_monotonic_ns'] for k in ('host_started','container_started','container_exited','host_exited')]
        require(all(type(n) is int and n>0 for n in t) and t==sorted(t))
        require(t[1:3]==[i['container_started_monotonic_ns'],i['container_exited_monotonic_ns']])
    def overlap(a,b,key):
        return max(r[key+'_started_monotonic_ns'] for r in (a,b))<=min(r[key+'_exited_monotonic_ns'] for r in (a,b))
    pairs=conflicts=reuse=0
    for a,b in itertools.combinations(records,2):
        same=a['identity']['pid_namespace']==b['identity']['pid_namespace']
        if overlap(a,b,'container'):
            pairs+=1
            conflicts+=int(same)
        elif same and overlap(a,b,'host'):reuse+=1
    result=dict(role_count=len(records),roles=dict(Counter(r['role'] for r in records)),
                overlap_pairs=pairs,conflicts=conflicts,host_cleanup_reuses=reuse)
    if conflicts:raise PermissionError(result)
    return result
