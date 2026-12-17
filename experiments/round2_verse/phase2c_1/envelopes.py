"""Independent ephemeral RSA identities. The worker uses the pinned Linux OpenSSL helpers."""
from hashlib import sha256
import json
import sys
import time
import urllib.error
import urllib.request
if __package__:
    from ..phase2b_rev8_resume import credential_envelope as frozen
    from .rock_api import NoRedirect
else:
    from phase2b_rev8_resume import credential_envelope as frozen
    from rock_api import NoRedirect

NAMES = ('rock',)


def transport():
    if sys.platform != 'darwin':
        return frozen
    # macOS LibreSSL lacks the pinned pkeyutl OAEP CLI. Keep the frozen wire
    # protocol in a separate module instance with an in-memory crypto primitive.
    import importlib.util
    from cryptography.hazmat.primitives import hashes, serialization as pem
    from cryptography.hazmat.primitives.asymmetric import padding
    spec = importlib.util.spec_from_file_location('local_envelope', frozen.__file__)
    local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(local)

    def crypt(data, key, *, encrypt):
        pad = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)
        if encrypt:
            return pem.load_pem_public_key(key).encrypt(data, pad)
        return pem.load_pem_private_key(key, password=None).decrypt(data, pad)
    local.crypt = crypt
    return local


def identities(nonces):
    assert set(nonces) == set(NAMES) and len(set(nonces.values())) == 1
    pairs = {name: transport().keypair() for name in NAMES}
    public = {name: dict(nonce=nonces[name], pem=pub.decode(), sha256=sha256(pub).hexdigest())
              for name, (_, pub) in pairs.items()}
    assert len({row['sha256'] for row in public.values()}) == 1
    return pairs, public


def receive(cfg, progress):
    pairs, public = identities(cfg['nonces'])
    progress(step='awaiting_credentials', public_keys=public)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    end = time.monotonic() + 3600
    values = {}
    while time.monotonic() < end:
        for name in NAMES:
            if name in values:
                continue
            try:
                with opener.open(cfg['envelope_get'][name], timeout=20) as response:
                    encrypted = json.loads(response.read(8192))
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise RuntimeError('Credential transport error') from None
                continue
            values[name] = transport().open_envelope(encrypted, *pairs.pop(name), cfg['run_id'], cfg['nonces'][name])
        if len(values) == 1:
            progress(step='rock_received', public_keys=None, model_key_read=False,
                     rock_credential_received=True)
            # Require verified deletion before the first sandbox.
            while time.monotonic() < end:
                for url in cfg['envelope_get'].values():
                    try:
                        with opener.open(url, timeout=20):
                            break
                    except urllib.error.HTTPError as exc:
                        if exc.code != 404:
                            raise RuntimeError('Credential deletion check failed') from None
                else:
                    return values
                time.sleep(3)
            break
        time.sleep(3)
    raise TimeoutError('Credential exchange deadline')
