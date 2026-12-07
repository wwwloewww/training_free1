"""Common domain-independent coach safety instrumentation."""
import functools


def protect(modules,counts,limit=40):
    for module in modules:
        original=module.tool_function
        def bounded(*args,_original=original,**kwargs):
            if counts['tool_calls']>=limit:
                counts['blocked_tool_calls']+=1
                raise SystemExit('hard_tool_call_limit_exhausted')
            counts['tool_calls']+=1
            return _original(*args,**kwargs)
        module.tool_function=functools.wraps(original)(bounded)
