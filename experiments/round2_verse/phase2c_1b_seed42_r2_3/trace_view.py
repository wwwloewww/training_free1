"""Training-only views. Size and SHA use the same ASCII JSON encoding as the wire."""
import hashlib,json,re

def wire(value):
    return json.dumps(value,ensure_ascii=True,allow_nan=False).encode()

def clipped(text,n):
    if len(text)<=n:return text
    right=n//2
    return text[:n-right]+f'\n...[omitted {len(text)-n} chars]...\n'+(text[-right:] if right else '')

def patch_view(patch):
    if len(wire(patch))<=16384:return patch
    lo,hi=0,len(patch)
    while lo+1<hi:
        mid=(lo+hi)//2
        if len(wire(clipped(patch,mid)))<=16384:lo=mid
        else:hi=mid
    return clipped(patch,lo)

def text_view(value,n):
    if isinstance(value,str):return clipped(value,n)
    if isinstance(value,dict):
        return {k:(patch_view(v) if k in ('patch','agent_patch') and isinstance(v,str)
                   else text_view(v,n)) for k,v in value.items()}
    if isinstance(value,list):return [text_view(v,n) for v in value]
    return value

ERROR=re.compile(r'(?im)^.*?(?:error|exception|failed|traceback|exit code|timed out|not found|denied).*?$')
COMMAND=re.compile(r'```bash\s*([^\n]+)')
def brief(step,width):
    if not isinstance(step,dict):return clipped(str(step),width)
    content=str(step.get('content',''))
    cmd=COMMAND.search(content)
    error=ERROR.search(content)
    row={k:step[k] for k in ('role','tool','name','tool_name') if k in step}
    if cmd:row.update(tool='bash',args=cmd.group(1)[:width])
    elif 'arguments' in step or 'args' in step:
        row['args']=str(step.get('arguments',step.get('args')))[:width]
    elif not error:row['content']=content[:width]
    if error:
        line=error.group(0)
        key=re.search(r'error|exception|failed|traceback|exit code|timed out|not found|denied',line,re.I)
        offset=max(0,key.start()-12)
        row['error']=line[offset:offset+max(48 if width>4 else 12,width)]
    return row

def compact_trace(trace,*,max_step_chars=3000,max_total_bytes=49152):
    raw=wire(trace)
    assert isinstance(trace,list) and max_step_chars>0 and 0<max_total_bytes<=49152
    view=dict(trace_compacted=False,raw_trace_bytes=len(raw),compacted_trace_bytes=0,
              raw_trace_sha256=hashlib.sha256(raw).hexdigest(),steps=[])
    def sized(rows):
        view.update(steps=rows,trace_compacted=rows!=trace,compacted_trace_bytes=0)
        while len(wire(view))!=view['compacted_trace_bytes']:
            view['compacted_trace_bytes']=len(wire(view))
        return view['compacted_trace_bytes']<=max_total_bytes
    def retain(step,n):
        out=text_view(step,n)
        if isinstance(step,dict) and isinstance(step.get('content'),str) and len(step['content'])>n:
            text=step['content']
            for key,pattern in [('error',ERROR),('command',COMMAND)]:
                found=pattern.search(text)
                if found and found[0] not in out['content']:
                    out['key_'+key]=clipped(found[0],min(n,180))
        return out
    full=[retain(v,max_step_chars) for v in trace]
    if sized(full):return view
    edge=set(range(3))|set(range(max(0,len(trace)-8),len(trace)))
    # Keep every middle step in order, reducing summaries before boundary steps.
    for width in (160,80,40,16,4):
        middle=[brief(t,width) if i not in edge else None for i,t in enumerate(trace)]
        def fit(n):
            return sized([retain(t,n) if i in edge else middle[i] for i,t in enumerate(trace)])
        if fit(max_step_chars):return view
        low=min(256,max_step_chars) if width>4 else 1
        if not fit(low):continue
        high=max_step_chars
        while low+1<high:
            mid=(low+high)//2
            if fit(mid):low=mid
            else:high=mid
        assert fit(low)
        return view
    raise ValueError('Cannot fit step identities in training view')
