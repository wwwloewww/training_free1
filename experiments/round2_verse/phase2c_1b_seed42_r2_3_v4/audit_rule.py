"""One shared lexical rule for the trusted host and read-only role copies."""
import inspect
import re

def denied_literal(suffix,lower,words):
    # Only exempt a standalone prose adverb from the converse check.
    # Do not normalize or redact the candidate, code, paths or other rules.
    for word in words:
        term=word.lower()
        if term not in lower:
            continue
        if suffix=='.md' and term=='converse':
            prose=re.sub(r'(?<![a-z0-9_./])conversely(?![a-z0-9_]|\s*\()', ' ', lower)
            if term not in prose:
                continue
        return True
    return False

def patch(path):
    original=path.read_text()
    needle='if any(word.lower() in lower for word in DENIED):'
    assert original.count(needle)==1 and original.count('def audit_asset(')==1
    src=original.replace('def audit_asset(',inspect.getsource(denied_literal)+'\n\ndef audit_asset(')
    src=src.replace(needle,'if denied_literal(p.suffix, lower, DENIED):')
    compile(src,str(path),'exec')
    path.write_text(src)
