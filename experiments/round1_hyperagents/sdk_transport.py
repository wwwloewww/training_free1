"""Trusted transport options, outside the byte-frozen actor source tree."""
import functools


def configure_sdk(module=None):
    if module is None:
        import litellm as module
    if getattr(module.completion, '_stage1a_transport', False):
        return
    original = module.completion
    @functools.wraps(original)
    def completion(*args, **kwargs):
        # These are client transport settings, never model sampling settings.
        kwargs['timeout'] = 5100
        kwargs['num_retries'] = 0
        kwargs['max_retries'] = 0
        return original(*args, **kwargs)
    completion._stage1a_transport = True
    module.completion = completion
