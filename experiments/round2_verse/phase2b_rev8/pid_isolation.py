"""PID namespace invariants and interval-scoped cross-role isolation checks."""


def private_identity(identity, host_pid_namespace):
    if not isinstance(host_pid_namespace,str) or not host_pid_namespace.startswith('pid:['):
        raise PermissionError('Missing trusted host namespace identity')
    namespace=identity.get('pid_namespace')
    if not isinstance(namespace,str) or not namespace.startswith('pid:[') or namespace==host_pid_namespace:
        raise PermissionError('Role is in host or invalid PID namespace')
    if type(identity.get('pid')) is not int or identity['pid']!=1:
        raise PermissionError('Role interpreter must be PID1')
    visible=identity.get('visible_pids')
    if not isinstance(visible,list) or any(type(x) is not int for x in visible) or visible!=[1]:
        raise PermissionError('External or unexpected process visible in role namespace')
    return True


def overlapping_pairs(records, host_pid_namespace):
    ids=[r['run'] for r in records]
    if len(set(ids))!=len(ids):raise PermissionError('Duplicate role lifecycle identity')
    expected={key:set() for key in ids};pairs=[]
    for record in records:
        private_identity(record['identity'],host_pid_namespace)
        lo,hi=record['started_monotonic_ns'],record['exited_monotonic_ns']
        if type(lo) is not int or type(hi) is not int or not 0<lo<hi:
            raise PermissionError('Missing complete monotonic role lifetime')
    for i,left in enumerate(records):
        for right in records[i+1:]:
            overlap=max(left['started_monotonic_ns'],right['started_monotonic_ns'])<min(left['exited_monotonic_ns'],right['exited_monotonic_ns'])
            if not overlap:continue
            expected[left['run']].add(right['run']);expected[right['run']].add(left['run'])
            if (left['role']=='executor')==(right['role']=='executor'):continue
            if left['identity']['pid_namespace']==right['identity']['pid_namespace']:
                raise PermissionError('Concurrent g/h roles share a PID namespace')
            pairs.append({'left':left['run'],'right':right['run'],'overlap_start_ns':max(left['started_monotonic_ns'],right['started_monotonic_ns']),
                          'overlap_end_ns':min(left['exited_monotonic_ns'],right['exited_monotonic_ns']),'different_namespaces':True})
    for record in records:
        if set(record.get('concurrent_runs',[]))!=expected[record['run']]:
            raise PermissionError('Concurrent run set disagrees with monotonic lifetimes')
    return pairs
