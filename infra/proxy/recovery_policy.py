"""Recognized failed responses eligible for explicit, post-exit recovery."""


def closed_response_failure(event):
    # provider() leaves its HTTP response context before dispatch records these
    # failures. This is not permission to retry a live request or waive billing.
    if event.get('error_type')=='HTTPError':return event.get('partial_transport') is None
    if event.get('error_type')=='IncompleteStream':
        transport=event.get('partial_transport')
        # Legacy records predate response-close telemetry, but were emitted by
        # the same response-context-managed provider after it unwound.
        return transport is None or isinstance(transport,dict) and transport.get('response_closed') is True
    return False
