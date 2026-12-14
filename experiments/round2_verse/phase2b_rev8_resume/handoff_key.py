"""Mac keychain -> RAM RSA-OAEP -> transient encrypted scoped OSS handoff."""
from pathlib import Path
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import time
from infra.oss import bucket,BUCKET,PREFIX
from .gate_policy import authorize_provider

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);ap.add_argument('--cleanup',action='store_true');a=ap.parse_args();run=a.run_dir
    assert run.resolve().parent==WORK.resolve()
    plan=json.loads((run/'plan.json').read_text());assert plan['prefix'].startswith(PREFIX+'round2_verse/phase2b_rev8_resume/')
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cp=subprocess.run(['/usr/local/bin/ossutil','cat','oss://'+BUCKET+'/'+plan['status_key']],env=env,capture_output=True,text=True,timeout=90);assert cp.returncode==0
    state,_=json.JSONDecoder().raw_decode(cp.stdout.lstrip())
    store=bucket();store.session.session.trust_env=False;receipt_path=run/'credential-handoff-receipt.json'
    keys=[plan['credential_envelope_key'],plan['credential_envelope_receipt_key']]
    assert all(k.startswith(plan['prefix']) and k.rsplit('/',1)[-1] in ('credential-envelope.json','credential-envelope-CLI.json') for k in keys)
    if a.cleanup:
        assert state.get('model_credentials_received') is True or state.get('terminal') is True
        receipt=json.loads(receipt_path.read_text())
        for key in keys:store.delete_object(key);assert not store.object_exists(key)
        receipt.update(encrypted_control_objects_deleted=True,deleted_objects_count=2,cleanup_unix=time.time());receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
        print(json.dumps({'encrypted_control_objects_deleted':2,'historical_objects_touched':False}));return
    assert not (WORK/'STOP_LOSS.json').exists() and not receipt_path.exists()
    expected=plan.get('expected_gate_hashes') or {'2B-0':plan['prior_gate_sha256']}
    authorize_provider(run/'bundle/phase2b_rev8_resume/config.json',plan['stage'],{k:run/'bundle/gates'/(k+'.json') for k in expected},expected)
    assert state['status']=='awaiting_encrypted_credential' and not state['model_credentials_received'] and time.time()-state['heartbeat_unix']<120
    assert state['credential_nonce']==plan['credential_nonce']
    public=state['ephemeral_public_key'].encode();assert hashlib.sha256(public).hexdigest()==state['public_key_sha256']
    from cryptography.hazmat.primitives import serialization,hashes
    from cryptography.hazmat.primitives.asymmetric import padding,rsa
    public_key=serialization.load_pem_public_key(public);assert isinstance(public_key,rsa.RSAPublicKey) and public_key.key_size==3072
    locator=json.loads((run/'credential-locator.json').read_text());c=locator['credential']
    secret=subprocess.run(['/usr/bin/security','find-generic-password','-s',c['service'],'-a',c['account'],'-w'],capture_output=True,text=True,timeout=30)
    if secret.returncode or not secret.stdout.strip():raise RuntimeError('Configured project Bailian key unavailable in macOS Keychain')
    key=secret.stdout.strip();plain=json.dumps({'key':key,'run_id':plan['run_id'],'nonce':plan['credential_nonce']},separators=(',',':')).encode()
    cipher=public_key.encrypt(plain,padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),algorithm=hashes.SHA256(),label=None))
    del plain,key,secret
    value={'schema':'verse-phase2b-rev8-resume-key-envelope/v1','public_key_sha256':state['public_key_sha256'],'run_id':plan['run_id'],'nonce':plan['credential_nonce'],'ciphertext':base64.b64encode(cipher).decode()};raw=json.dumps(value,separators=(',',':')).encode()
    assert all(not store.object_exists(k) for k in keys)
    store.put_object(keys[0],raw)
    cp=subprocess.run(['/usr/local/bin/ossutil','cat','oss://'+BUCKET+'/'+keys[0]],env=env,capture_output=True,timeout=90)
    assert cp.returncode==0 and cp.stdout[:len(raw)]==raw and (not cp.stdout[len(raw):] or re.fullmatch(rb'\s*[0-9.]+\(s\) elapsed\s*',cp.stdout[len(raw):]))
    ack={'sha256':hashlib.sha256(raw).hexdigest(),'CLI_full_byte_readback_verified':True,'verified_unix':time.time()}
    store.put_object(keys[1],json.dumps(ack).encode())
    receipt={'run_id':plan['run_id'],'public_key_sha256':state['public_key_sha256'],'ciphertext_object_sha256':ack['sha256'],'ciphertext_bytes':len(raw),
         'encrypted_object_CLI_verified':True,'plaintext_model_key_read_after_full_Gate0':True,'plaintext_model_key_written_to_disk_Git_OSS_or_logs':False,'model_key_only_in_process_memory':True,'encrypted_control_objects_deleted':False,'created_unix':time.time()}
    receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
    path=ROOT/'results/round2_verse/phase2b_rev8_resume/phase2b_acceptance.json';current=json.loads(path.read_text());current['model_API_key_read']=True;path.write_text(json.dumps(current,indent=2)+'\n')
    print(json.dumps({'encrypted_handoff_uploaded_and_CLI_verified':True,'model_key_only_in_memory':True,'plaintext_key_saved':False,'Gate0_verified_before_keychain_read':True}))


if __name__=='__main__':main()
