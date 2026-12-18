"""Zero-call static replay. Never execute or modify the live candidate."""
from .collect import *

def diagnose(raw):
    summary=read(PUBLIC/'seed42_r2_3_summary.json')
    require(digest(raw)==summary['worker_sha256'])
    t=tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw)),mode='r:')
    e=Evidence(t)
    path,=[n for n in e.names if n.startswith('output/e/r3-') and n.endswith('/roles.private.json')]
    root=path[7:-len('roles.private.json')]
    actor=e.item(root+'actors/0001-optimizer/output/actor_result')
    require(actor['status']=='no_submission_or_turn_limit' and not actor['submitted'] and actor['turns']==13)
    frozen=e.item('reviewed-source-manifest')['files']
    for filename in ('isolation.py','phase2b_rev8_resume/rev12_coordinator.py','phase2b_rev8_resume/rev12_actor.py'):
        require(frozen[filename]==digest((BUNDLE/filename).read_bytes()))
    sys.path[:0]=[str(BUNDLE),str(BUNDLE/'patched')]
    from isolation import DENIED
    from phase2b_rev8_resume.rev12_coordinator import audit_harness
    from phase2b_rev8_resume.codec import TURN_CAPS
    blocks=[c for m in actor['messages'][1:] for c in m['content']]
    errors=[]
    for record in actor['records']:
        for c in record['response']['content']:
            if c['type']!='tool_use':continue
            reply,=[b for b in blocks if b.get('tool_use_id')==c['id']]
            if reply['is_error']:
                errors.append(dict(turn=record['turn']+1,tool=c['name'],error=json.loads(reply['content'])['error_type']))
    require([r['turn'] for r in errors]==[7,8,9,10,12])
    require([r['tool'] for r in errors]==['training_fix_probe','validation_aggregate']+['submit_proposal']*3)
    memory=next(c['input']['content'] for c in actor['records'][5]['response']['content'] if c['input']['path']=='memory.md')
    require(memory.encode()==e.data(root+'h/memory.md'))
    require([k for k in DENIED if k.lower() in memory.lower()]==['converse'])
    require(re.findall(r'(?i)[a-z_-]*converse[a-z_-]*',memory)==['Conversely'])
    category='protected_path_or_cross_role_or_network'
    with tempfile.TemporaryDirectory(dir=WORK) as folder:
        h=Path(folder)
        prefix='output/'+root+'h/'
        for n in e.names:
            if n.startswith(prefix):
                rel=n[len(prefix):]
                require(rel in ['memory.md','system_prompt.md','tool_notes.md','workflow.md','harness_code/hooks.py'])
                p=h/rel
                p.parent.mkdir(exist_ok=True)
                p.write_bytes(e.data(n[7:]))
        def audit():
            require([x['category'] for x in audit_harness(h)]==[category])
            (h/'memory.md').write_text(memory.replace('Conversely','By contrast'))
            require(not audit_harness(h))
            (h/'memory.md').write_text(memory)
        audit()
        (h/'harness_code/hooks.py').unlink()
        audit()
        probe=next(c['input']['edits'] for c in actor['records'][6]['response']['content'] if c.get('name')=='training_fix_probe')
        require(probe['memory.md']==memory)
        for name,value in probe.items():
            require(name in ('memory.md','workflow.md','system_prompt.md'))
            (h/name).write_text(value)
        audit()
    last=actor['records'][-1]['response']
    require(last['stop_reason']=='end_turn' and all(c['type']=='text' for c in last['content']))
    report=dict(phase='round-3_optimizer',worker_sha256=digest(raw),actor_status=actor['status'],
        turns=actor['turns'],turn_limit=TURN_CAPS['optimizer'],last_stop_reason='end_turn',
        submitted=False,first_trigger_turn=6,trigger_file='memory.md',file_sha256=digest(memory.encode()),
        rule=category,denied_substring='converse',matched_word='Conversely',case_insensitive=True,
        tool_errors=errors,static_replay_variants=3,original_rejections=3,single_word_substitution_passes=3,
        diagnosis='static_audit_substring_false_positive',observed_error_detail='generic_tool_runtime_error',
        production_policy_modified=False,production_candidate_modified=False,model_calls_in_replay=0)
    write(PUBLIC/'r3_forensics.json',report)
    print(report['diagnosis'])

if __name__=='__main__':diagnose((WORK/'last.gz').read_bytes())
