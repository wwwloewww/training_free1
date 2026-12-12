"""Storage-only recovery of source-input intents whose owning process is gone.

Preserve interruption evidence. Completed uploads only release the stale lock
for independent CLI verification; partial transfers publish a technical failure
and continue through the existing bounded recovery protocol. Never reset a
successful input, recovery counter, model ledger or remote worker.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import time
from infra.oss import bucket,PREFIX

ROOT=Path(__file__).resolve().parents[2];WORK=ROOT/'work/round2_verse/phase2a'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--audit',type=Path,required=True);ap.add_argument('--apply',action='store_true');args=ap.parse_args()
    audit_path=args.audit.resolve();assert audit_path.parent==WORK and audit_path.name.startswith('host_interruption_audit-')
    raw=audit_path.read_bytes();audit=json.loads(raw);assert time.time()-audit['checked_unix']<3600
    private=json.loads((WORK/'verse-phase2a-full-swe-s0-20261211-v1/bundle/private-offline.json').read_text())
    assert private['model_calls_allowed'] is False and private['hard_token_budget']==0
    caps={v['reference']:v for v in private['public_input_capabilities'].values()};selected=[]
    for item in audit['entries']:
        assert item['pid_exists'] is False and item['pid_is_live_acquirer'] is False
        folder=WORK/'public-input-cache'/item['folder'];assert folder.name==hashlib.sha256(item['reference'].encode()).hexdigest() and not folder.is_symlink()
        if (folder/'worker_receipt.json').exists() or (folder/'acquisition_failure.json').exists():continue
        intent=folder/'acquire.intent.json';data=json.loads(intent.read_text());assert data['pid']==item['intent_pid'] and data['reference']==item['reference']
        try:os.kill(data['pid'],0)
        except ProcessLookupError:pass
        else:raise AssertionError('Prior PID now exists; re-audit before changing its intent')
        cap=caps[item['reference']];assert cap['image_suffix'].startswith('round2_verse/phase2a/source-images-') and cap['receipt_suffix'].startswith('round2_verse/phase2a/source-images-')
        selected.append((item,folder,cap))
    if not args.apply:
        print(json.dumps({'confirmed_dead_intents':len(selected),'completed_uploads_for_CLI_only':sum(x[0]['producer_exists'] for x in selected),'partial_transfers_for_bounded_recovery':sum(not x[0]['producer_exists'] for x in selected),'applied':False}));return
    store=bucket();store.session.session.trust_env=False;stamp=str(time.time_ns());results=[]
    for item,folder,cap in selected:
        saved=folder/('host-interruption-'+stamp);saved.mkdir(exist_ok=False)
        names=['acquire.intent.json','source_identity.json','manifest.json']
        for name in names:
            if (folder/name).exists():(saved/name).write_bytes((folder/name).read_bytes())
        record={**item,'audit_sha256':hashlib.sha256(raw).hexdigest(),'observed_unix':time.time(),'no_model_request_or_token_usage':True,'existing_recovery_counters_preserved':True}
        if item['producer_exists']:
            producer=json.loads((folder/'producer_receipt.json').read_text());assert producer['reference']==item['reference'] and producer['key']==PREFIX+cap['image_suffix']
            record.update(action='resume_independent_CLI_only_no_source_redownload',producer_sha256=producer['sha256'])
            (folder/'acquire.intent.json').unlink()
        else:
            receipt_key=PREFIX+cap['receipt_suffix']
            if store.object_exists(receipt_key):
                prior=json.loads(store.get_object(receipt_key).read());assert not prior.get('cli_verified'),'Remote successful receipt exists; do not overwrite'
                (saved/'prior_remote_receipt.json').write_text(json.dumps(prior,indent=2)+'\n')
            failure={'reference':item['reference'],'object_suffix':cap['image_suffix'],'acquisition_failed':True,'reason':'HostProcessInterrupted: owning acquirer absent after interrupted host session','host_interruption_audit_sha256':hashlib.sha256(raw).hexdigest(),'model_api_calls':0,'api_tokens':0}
            (folder/'acquisition_failure.json').write_text(json.dumps(failure,indent=2)+'\n');store.put_object(receipt_key,json.dumps(failure).encode())
            record['action']='technical_interruption_failure_published_existing_bounded_recovery_required'
        (saved/'interruption.json').write_text(json.dumps(record,indent=2)+'\n');results.append(record)
    target=WORK/('host-interruption-recovery-'+stamp+'.json');target.write_text(json.dumps({'audit_sha256':hashlib.sha256(raw).hexdigest(),'entries':results,'original_remote_workers_resubmitted':False,'historical_files_or_objects_modified':False,'model_api_calls':0,'api_tokens':0},indent=2)+'\n')
    print(json.dumps({'confirmed_dead_intents_handled':len(results),'completed_uploads_CLI_only':sum(x['producer_exists'] for x in results),'partial_failures_published':sum(not x['producer_exists'] for x in results),'recovery_record':target.name}))


if __name__=='__main__':main()
