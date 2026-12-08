"""Conservative text-wire bounds; reservations never stand in for measured usage."""
import json

QWEN_BOUNDS = {
    # Existing max_tokens limits the answer only on this older snapshot.
    'qwen3.6-plus-2026-04-02': {'input':991808,'reasoning':81920},
    # On Qwen4, max_tokens covers reasoning and answer together.
    'qwen4-max': {'input':983616,'reasoning':0},
}


def request_bound(body, mapped_model, policy, apply_floor=True):
    floor=policy.get('reservation_tokens',2000000)
    if policy.get('reservation_mode')!='qwen_text_wire_upper':
        return floor
    if mapped_model not in QWEN_BOUNDS or floor!=300000:
        raise ValueError('Unverified dynamic reservation model or floor')
    limits=QWEN_BOUNDS[mapped_model]
    output=body.get('max_tokens',body.get('max_completion_tokens',16384))
    # All accepted content is text. Its JSON wire bytes dominate the decoded
    # UTF-8 byte length; byte-level text tokens cannot outnumber those bytes.
    # Reserve additional space for ChatML framing and server-inserted tokens.
    wire=len(json.dumps({**body,'model':mapped_model},ensure_ascii=True).encode())
    framing=4096+1024*len(body['messages'])
    input_upper=min(limits['input'],wire+framing)
    native_upper=limits['input']+limits['reasoning']+output
    upper=min(native_upper,input_upper+limits['reasoning']+output)
    return max(floor,upper) if apply_floor else upper
