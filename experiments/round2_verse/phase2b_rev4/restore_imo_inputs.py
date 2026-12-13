"""Nebula-only selective recovery of the two frozen non-test IMO CSV members.

The old archive stays immutable. No archive file is written to disk and no
other member is extracted, parsed as a dataset, or exposed to either actor.
"""
from pathlib import Path
import argparse
import hashlib
import json
import sys
import tarfile
import urllib.request


class DigestStream:
    def __init__(self, stream, expected_bytes):
        self.stream=stream;self.expected_bytes=expected_bytes;self.count=0;self.sha=hashlib.sha256()
    def read(self, size=-1):
        left=self.expected_bytes-self.count
        if left==0:return b''
        data=self.stream.read(min(left,size) if size>=0 else left)
        self.count+=len(data);self.sha.update(data);return data


def restore(private_config, plan, destination):
    if sys.platform!='linux':raise RuntimeError('Raw task data may only be restored on Nebula Linux')
    if private_config.get('model_calls_allowed') is not False or private_config.get('hard_token_budget')!=0:
        raise PermissionError('Input restoration requires the zero-model preparation context')
    if plan.get('sealed_members_authorized') is not False:raise PermissionError('Sealed restore request denied')
    wanted={row['path']:row for row in plan['allowed_members']}
    suffixes={'data/imo_grading/train.csv','data/imo_grading/val.csv'}
    if len(wanted)!=2 or {next((suffix for suffix in suffixes if name.endswith(suffix)),None) for name in wanted}!=suffixes:
        raise PermissionError('Exactly the two approved train/validation CSV members are required')
    destination=Path(destination)
    if destination.exists():raise ValueError('Never overwrite a restored input partition')
    destination.mkdir(parents=True,mode=0o700)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));seen={}
    with opener.open(private_config['prepared_inputs_get'],timeout=180) as response:
        reader=DigestStream(response,plan['source_archive']['bytes'])
        with tarfile.open(fileobj=reader,mode='r|gz') as archive:
            for member in archive:
                # Unselected members, including any other role/data directory,
                # are never passed to extractfile or dataset readers.
                if member.name not in wanted:continue
                if not member.isfile() or member.name in seen:raise ValueError('Ambiguous or nonregular allowed member')
                expected=wanted[member.name];data=archive.extractfile(member).read()
                if len(data)!=expected['archived_bytes'] or hashlib.sha256(data).hexdigest()!=expected['archived_sha256']:
                    raise ValueError('Frozen selected input SHA mismatch')
                name=Path(member.name).name;target=destination/name;target.write_bytes(data);target.chmod(0o600)
                seen[member.name]={'name':name,'sha256':expected['archived_sha256'],'bytes':len(data)}
        while reader.read(1024**2):pass
        if reader.count!=plan['source_archive']['bytes'] or reader.sha.hexdigest()!=plan['source_archive']['sha256']:
            raise ValueError('Historical source archive full SHA mismatch')
    if set(seen)!=set(wanted):raise ValueError('Approved frozen input missing')
    result={'source_archive_sha256':reader.sha.hexdigest(),'full_source_bytes_verified':reader.count,
            'selected_members':seen,'selected_members_count':2,'sealed_partition_requests':0,
            'unselected_members_extracted':0,'archive_bytes_saved_locally':0,'model_api_calls':0,'api_tokens':0}
    (destination/'restoration_receipt.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--private-config',type=Path,required=True);ap.add_argument('--plan',type=Path,required=True);ap.add_argument('--destination',type=Path,required=True);args=ap.parse_args()
    result=restore(json.loads(args.private_config.read_text()),json.loads(args.plan.read_text()),args.destination)
    print(json.dumps({'selected_train_val_members':result['selected_members_count'],'sealed_partition_requests':0,'model_api_calls':0,'api_tokens':0}))


if __name__=='__main__':main()
