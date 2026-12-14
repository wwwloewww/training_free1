"""Short-lived RSA-OAEP handoff: plaintext provider key stays in RAM only."""
import base64
import hashlib
import json
import os
import subprocess


def crypt(data,key,*,encrypt):
    reader,writer=os.pipe()
    try:
        os.write(writer,key);os.close(writer);writer=None
        command=['openssl','pkeyutl','-encrypt' if encrypt else '-decrypt','-inkey','/dev/fd/'+str(reader)]
        if encrypt:command+=['-pubin']
        command+=['-pkeyopt','rsa_padding_mode:oaep','-pkeyopt','rsa_oaep_md:sha256','-pkeyopt','rsa_mgf1_md:sha256']
        p=subprocess.run(command,input=data,capture_output=True,pass_fds=(reader,),timeout=30)
        if p.returncode:raise RuntimeError('RAM-only credential-envelope operation failed')
        return p.stdout
    finally:
        os.close(reader)
        if writer is not None:os.close(writer)


def keypair():
    p=subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:3072'],capture_output=True,timeout=90)
    if p.returncode:raise RuntimeError('Ephemeral credential key generation failed')
    private=p.stdout
    p=subprocess.run(['openssl','pkey','-pubout'],input=private,capture_output=True,timeout=30)
    if p.returncode:raise RuntimeError('Ephemeral public key derivation failed')
    public=p.stdout
    # A public dummy round trip tests the actual binary/FD transport before a
    # real provider secret is requested. It never contacts a model endpoint.
    stub=b'public-envelope-transport-selfcheck'
    if crypt(crypt(stub,public,encrypt=True),private,encrypt=False)!=stub:raise RuntimeError('Credential envelope self-check failed')
    return private,public


def envelope(secret,public,run_id,nonce):
    plain=json.dumps({'key':secret,'run_id':run_id,'nonce':nonce},separators=(',',':')).encode()
    return {'schema':'verse-phase2b-rev8-resume-key-envelope/v1','public_key_sha256':hashlib.sha256(public).hexdigest(),
            'run_id':run_id,'nonce':nonce,'ciphertext':base64.b64encode(crypt(plain,public,encrypt=True)).decode()}


def open_envelope(value,private,public,run_id,nonce):
    if value['run_id']!=run_id or value['nonce']!=nonce or value['public_key_sha256']!=hashlib.sha256(public).hexdigest():
        raise PermissionError('Credential envelope identity mismatch')
    plain=json.loads(crypt(base64.b64decode(value['ciphertext'],validate=True),private,encrypt=False))
    if plain['run_id']!=run_id or plain['nonce']!=nonce or not isinstance(plain['key'],str) or not plain['key']:
        raise PermissionError('Unbound credential envelope')
    return plain['key']
