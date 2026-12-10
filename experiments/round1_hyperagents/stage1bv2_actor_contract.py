"""Trusted coach-only default injection; solver source and defaults stay byte-identical."""
from functools import wraps


def install():
    import agent.llm_withtools as controller
    original=controller.chat_with_agent
    @wraps(original)
    def coach_chat(*args,**kwargs):
        kwargs.setdefault('max_tool_calls',80)
        return original(*args,**kwargs)
    controller.chat_with_agent=coach_chat
    return coach_chat
