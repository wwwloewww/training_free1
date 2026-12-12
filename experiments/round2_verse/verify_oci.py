"""OSS CLI streaming verification of OCI and Docker-save image archives.

No image bytes are saved locally and no filesystem layer is unpacked or executed.
The complete object (including tar padding) is hashed; the CLI timing footer is
validated separately. OCI descriptors or Docker config diff_ids bind every layer.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import tarfile

class ImageIdentityMismatch(ValueError):
    def __init__(self,receipt):
        super().__init__('Image configuration identity changed during archive export')
        self.receipt=receipt

class DigestReader:
    def __init__(self,stream,size):self.stream=stream;self.size=size;self.sha=hashlib.sha256();self.bytes=0
    def read(self,n=-1):
        remaining=self.size-self.bytes
        if remaining==0:return b''
        data=self.stream.read(min(remaining,n) if n>=0 else remaining)
        self.sha.update(data);self.bytes+=len(data);return data


def verify(bucket,key,expected_sha,expected_bytes,expected_image_id):
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    proc=subprocess.Popen(['/usr/local/bin/ossutil','cat','oss://'+bucket+'/'+key,'--connect-timeout','15','--read-timeout','120'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    reader=DigestReader(proc.stdout,expected_bytes);files={};objects={}
    try:
        with tarfile.open(fileobj=reader,mode='r|') as archive:
            for member in archive:
                name=member.name.removeprefix('./');assert '..' not in Path(name).parts and not name.startswith('/')
                if member.isdir():continue
                assert member.isfile() and name not in files,'Special or duplicate image archive member'
                file=archive.extractfile(member);h=hashlib.sha256();count=0;keep=member.size<=2000000;parts=[]
                while chunk:=file.read(1024**2):h.update(chunk);count+=len(chunk);parts.append(chunk) if keep else None
                assert count==member.size;files[name]={'sha256':h.hexdigest(),'bytes':count}
                if keep:
                    try:objects[name]=json.loads(b''.join(parts))
                    except (ValueError,UnicodeError):pass
        while reader.read(1024**2):pass
        footer=proc.stdout.read(2048)
        assert not footer or re.fullmatch(rb'\s*[0-9.]+\(s\) elapsed\s*',footer),'Unexpected non-payload CLI output'
        assert proc.wait(timeout=30)==0,'OSS CLI streaming read failed'
        assert reader.sha.hexdigest()==expected_sha and reader.bytes==expected_bytes,'Producer whole-archive SHA or byte count mismatch'
        configs=[];layer_count=0
        if 'oci-layout' in objects and 'index.json' in objects:
            kind='oci-archive';layout=objects['oci-layout'];index=objects['index.json'];assert layout['imageLayoutVersion']=='1.0.0' and index['schemaVersion']==2
            blobs={}
            for name,record in files.items():
                if name in ('index.json','oci-layout'):continue
                match=re.fullmatch(r'blobs/sha256/([0-9a-f]{64})',name);assert match and match.group(1)==record['sha256'];blobs[match.group(1)]=record['bytes']
            def descriptor(item):
                digest=item['digest'];assert re.fullmatch('sha256:[0-9a-f]{64}',digest);raw=digest.split(':')[1]
                assert raw in blobs and blobs[raw]==item['size'];return 'blobs/sha256/'+raw
            for entry in index['manifests']:
                manifest=objects[descriptor(entry)];config_name=descriptor(manifest['config']);configs.append('sha256:'+files[config_name]['sha256'])
                for layer in manifest['layers']:descriptor(layer);layer_count+=1
            blob_count=len(blobs)
        elif 'manifest.json' in objects:
            kind='docker-archive';manifests=objects['manifest.json'];assert isinstance(manifests,list) and manifests
            for entry in manifests:
                config_name=entry['Config'];assert config_name in objects and config_name in files
                config=objects[config_name];configs.append('sha256:'+files[config_name]['sha256'])
                diff_ids=config['rootfs']['diff_ids'];layers=entry['Layers'];assert len(layers)==len(diff_ids)
                for name,expected in zip(layers,diff_ids):
                    assert name in files and expected=='sha256:'+files[name]['sha256'],'Docker-save uncompressed layer diff_id mismatch'
                    layer_count+=1
            blob_count=len(files)
        else:raise ValueError('Unsupported image archive layout')
        receipt={'archive_format':kind,'outer_sha256':expected_sha,'bytes':reader.bytes,'all_image_blob_sha256_verified':True,'all_archive_regular_members_sha256_recorded':True,'blob_count':blob_count,'layer_count':layer_count,'image_config_ids':configs,'expected_image_config_id':expected_image_id,'image_config_identity_matches':expected_image_id in configs,'oss_cli_full_readback_verified':True,'local_image_bytes_saved':0,'layers_not_extracted_or_executed':True}
        if kind=='oci-archive':receipt['all_oci_blob_sha256_verified']=True
        else:receipt['all_docker_layer_diff_ids_verified']=True
        if expected_image_id not in configs:raise ImageIdentityMismatch(receipt)
        return receipt
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
        proc.stdout.close();proc.stderr.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--request',type=Path,required=True);parser.add_argument('--receipt',type=Path,required=True);args=parser.parse_args();request=json.loads(args.request.read_text())
    result=verify(request['bucket'],request['key'],request['sha256'],request['bytes'],request['image_id'])
    args.receipt.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))

if __name__=='__main__':main()
