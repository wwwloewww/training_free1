"""Build a separate executor from the pinned native source, without editing it."""
from hashlib import sha256


def build_executor(root):
    source = (root/'phase2b_rev8_resume/native_executor.py').read_bytes()
    assert sha256(source).hexdigest() == '92c0d962e008d0240d43206c83168a5949ef9cd7a144f6712daff53b10522fad'
    src = source.decode()
    additions = [
        ('_SESSION_FACTORY = None', (root/'loop_guard.py').read_text()+'\n'),
        ('    no_tool_streak = 0\n    try:', '    loop_guard = LoopGuard()\n    loop_hit = None\n'),
        ("                name, tid = (tu.get('name'), tu.get('id'))", """                if loop_hit:
                    break
                loop_hit = loop_guard.observe(tu.get('name'), tu.get('input') or {})
"""),
        ('            if real_action:', """            if loop_hit:
                real_action = True
"""),
        ('            if hooks_rt is not None and (not submitted):', """            if loop_hit:
                rec.update(loop_hit)
                if steps_out is not None:
                    steps_out.append(rec)
                patch = session.get_patch()
                break
"""),
        ('    return (patch, transcript)', """    if loop_hit:
        transcript.append({'role': 'user', 'content': LOOP_END})
""")]
    for anchor, addition in additions:
        assert src.count(anchor) == 1
        src = src.replace(anchor, addition+anchor)
    (root/'guarded_native_executor.py').write_text(src)
