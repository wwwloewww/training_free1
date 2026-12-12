"""Storage-only public Docker image -> OSS OCI stream. No local layer files.

Runs no container, model, benchmark or task code. Anonymous pull credentials stay
only in memory; registry bearer headers are never sent to redirected CDN hosts.
All registry/blob digests and the independent OSS CLI payload/blob readback must
pass before the asset can be supplied to a Nebula worker.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import tarfile
import time
import urllib.parse
import urllib.request
import oss2
import requests
from infra.oss import bucket,BUCKET,PREFIX

ACCEPT=', '.join(['application/vnd.oci.image.index.v1+json','application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.list.v2+json','application/vnd.docker.distribution.manifest.v2+json'])
RANGE_BYTES=16*1024**2
HELPER_SOURCE_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

class PublicRegistry:
    def __init__(self,repository):
        self.repo=repository;self.session=requests.Session();self.session.trust_env=False;self.session.proxies=urllib.request.getproxies();self.token=None
        self.blob_locations={};self.request_counts={'registry_requests':0,'cdn_requests':0,'blob_location_cache_hits':0,'expired_blob_locations':0,'auth_requests':0}
    def authorize(self):
        self.request_counts['auth_requests']+=1
        response=self.session.get('https://auth.docker.io/token',params={'service':'registry.docker.io','scope':'repository:'+self.repo+':pull'},timeout=(15,45))
        response.raise_for_status();self.token=response.json()['token']
    def open(self,path,start=None,total=None):
        if not self.token:self.authorize()
        official='https://registry-1.docker.io/v2/'+self.repo+'/'+path
        immutable_blob=path.startswith('blobs/sha256:')
        cached=self.blob_locations.get(path) if immutable_blob else None
        url=cached or official;refreshed_auth=False;refreshed_location=False
        if cached:self.request_counts['blob_location_cache_hits']+=1
        for step in range(6):
            parsed=urllib.parse.urlsplit(url);assert parsed.scheme=='https' and not parsed.username and not parsed.password
            headers={'Accept':ACCEPT,'Accept-Encoding':'identity'}
            end=min(start+RANGE_BYTES,total)-1 if start is not None else None
            if start is not None:headers['Range']='bytes='+str(start)+'-'+str(end)
            if parsed.hostname=='registry-1.docker.io':
                headers['Authorization']='Bearer '+self.token;self.request_counts['registry_requests']+=1
            else:self.request_counts['cdn_requests']+=1
            response=self.session.get(url,headers=headers,stream=True,allow_redirects=False,timeout=(15,120))
            if response.status_code==401 and parsed.hostname=='registry-1.docker.io' and not refreshed_auth:
                response.close();self.authorize();refreshed_auth=True;continue
            if cached and response.status_code in (401,403) and parsed.hostname!='registry-1.docker.io' and not refreshed_location:
                response.close();self.blob_locations.pop(path,None);self.request_counts['expired_blob_locations']+=1
                url=official;refreshed_location=True;continue
            if response.status_code in (301,302,303,307,308):
                url=urllib.parse.urljoin(url,response.headers['Location']);response.close();continue
            response.raise_for_status()
            if start is not None:
                assert response.status_code==206 and response.headers.get('Content-Range')=='bytes '+str(start)+'-'+str(end)+'/'+str(total),'Public server did not honor exact byte range'
            # A capability for this exact immutable public blob stays in memory
            # only. Subsequent byte ranges use the official redirect directly;
            # expiry renews through the Registry within the same six-step bound.
            if immutable_blob and parsed.hostname!='registry-1.docker.io':self.blob_locations[path]=url
            return response
        raise RuntimeError('Public registry redirect/auth bound exceeded')
    def manifest(self,reference):
        with self.open('manifests/'+reference) as response:
            data=response.content;actual='sha256:'+hashlib.sha256(data).hexdigest();assert response.headers['Docker-Content-Digest']==actual
        if reference.startswith('sha256:'):assert actual==reference
        return actual,data

class MultipartSink:
    def __init__(self,store,key):
        self.store=store;self.key=key;self.upload=store.init_multipart_upload(key,headers={'Content-Type':'application/octet-stream'}).upload_id
        self.buffer=bytearray();self.parts=[];self.sha=hashlib.sha256();self.bytes=0;self.server_copied_bytes=0
    def flush_part(self,data):
        number=len(self.parts)+1;assert number<=10000
        result=self.store.upload_part(self.key,self.upload,number,data)
        self.parts.append(oss2.models.PartInfo(number,result.etag))
    def write(self,data):
        self.sha.update(data);self.bytes+=len(data);self.buffer.extend(data)
        while len(self.buffer)>=8*1024**2:
            part=bytes(self.buffer[:8*1024**2]);del self.buffer[:8*1024**2];self.flush_part(part)
        return len(data)
    def finish(self):
        if self.buffer:self.flush_part(bytes(self.buffer));self.buffer.clear()
        self.store.complete_multipart_upload(self.key,self.upload,self.parts)
    def copy_verified_range(self,data,source_key,start):
        assert not self.buffer and 8*1024**2<=len(data)<=32*1024**2 and len(data)%(8*1024**2)==0 and source_key.startswith((PREFIX+'round2_verse/phase2a/',PREFIX+'round2_verse/phase2b/'))
        number=len(self.parts)+1;assert number<=10000
        result=self.store.upload_part_copy(BUCKET,source_key,(start,start+len(data)-1),self.key,self.upload,number)
        self.parts.append(oss2.models.PartInfo(number,result.etag));self.sha.update(data);self.bytes+=len(data);self.server_copied_bytes+=len(data)
    def abort(self):self.store.abort_multipart_upload(self.key,self.upload)

class BlobReader:
    def __init__(self,response,size,digest,deadline,reopen=None):
        self.size=size;self.digest=digest;self.sha=hashlib.sha256();self.bytes=0;self.deadline=deadline;self.reopen=reopen;self.resumes=0;self.set_response(response)
    def set_response(self,response):
        self.response=response;length=response.headers.get('Content-Length') or getattr(response,'content_length',None)
        if length is None:
            match=re.fullmatch(r'bytes (\d+)-(\d+)/\d+',response.headers.get('Content-Range',''))
            if match:length=int(match.group(2))-int(match.group(1))+1
        self.response_end=min(self.size,self.bytes+int(length)) if length else self.size
    def read(self,n=-1):
        wanted=self.size-self.bytes if n<0 else min(n,self.size-self.bytes);parts=[];count=0
        while count<wanted:
            if time.monotonic()>self.deadline:raise TimeoutError('Public image transfer wall limit')
            if self.bytes==self.response_end and self.bytes<self.size:
                if not self.reopen:raise OSError('Short declared blob response without a next range')
                self.response.close();self.set_response(self.reopen(self.bytes));continue
            try:
                data=self.response.raw.read(wanted-count,decode_content=False) if hasattr(self.response,'raw') else self.response.read(wanted-count)
                if not data:raise OSError('Premature public blob EOF')
            except Exception:
                if not self.reopen or self.resumes>=3:raise
                self.response.close();self.resumes+=1
                print(json.dumps({'public_blob_byte_resume':self.bytes,'resume_attempt':self.resumes,'digest':self.digest}),flush=True)
                self.set_response(self.reopen(self.bytes));continue
            self.sha.update(data);self.bytes+=len(data);count+=len(data);parts.append(data)
        return b''.join(parts)
    def validate(self):
        assert self.bytes==self.size and 'sha256:'+self.sha.hexdigest()==self.digest,'Official registry blob size/SHA mismatch'
        extra=self.response.raw.read(1,decode_content=False) if hasattr(self.response,'raw') else self.response.read(1)
        assert extra==b'','Unexpected registry blob bytes'
        self.response.close()


def verified_blob_ranges(store):
    """Index raw tar byte ranges, only from already whole/CLI-verified archives.

    Headers are parsed in memory; filesystem layers are never unpacked. Every
    reused range is hashed again against the official registry descriptor, then
    the newly produced complete archive receives its own full CLI readback.
    """
    roots=[Path('work/round2_verse/phase2a'),Path('work/round2_verse/phase2b')];result={}
    producers=sorted(p for root in roots for parent in ('public-image-cache','public-input-cache') for p in (root/parent).glob('*/producer_receipt.json'))
    for producer in producers:
        cli=producer.with_name('cli_verified_receipt.json')
        if not cli.exists():continue
        try:source=json.loads(producer.read_text());proof=json.loads(cli.read_text())
        except (ValueError,FileNotFoundError):continue  # another producer is finalizing
        assert source['sha256']==proof['outer_sha256'] and proof['oss_cli_full_readback_verified'] and proof.get('all_oci_blob_sha256_verified')
        key=source['key'];assert key.startswith((PREFIX+'round2_verse/phase2a/',PREFIX+'round2_verse/phase2b/'))
        cached=producer.with_name('verified_blob_ranges.json')
        if not cached.exists():
            # Historical cache metadata stays read-only too. New indices have
            # a separate Phase2B working path, even when their source is old.
            directory=Path('work/round2_verse/phase2b/prior-blob-indices');directory.mkdir(parents=True,exist_ok=True)
            cached=directory/(hashlib.sha256(key.encode()).hexdigest()+'.json')
        if cached.exists():
            index=json.loads(cached.read_text());assert index['archive_sha256']==source['sha256']
        else:
            members=[];offset=0
            while offset<source['bytes']:
                with store.get_object(key,byte_range=(offset,offset+511)) as response:
                    assert response.status==206 and response.content_length==512
                    header=response.read(513)
                assert len(header)==512
                if header==b'\0'*512:break
                member=tarfile.TarInfo.frombuf(header,'utf-8','strict');assert member.isfile()
                if re.fullmatch(r'blobs/sha256/[0-9a-f]{64}',member.name):
                    members.append({'digest':'sha256:'+member.name.rsplit('/',1)[1],'offset':offset+512,'bytes':member.size})
                offset+=512+((member.size+511)//512)*512
            index={'archive_sha256':source['sha256'],'key':key,'ranges':members,'source_full_cli_verified':True}
            temporary=cached.with_name(cached.name+'.'+str(os.getpid())+'.tmp');temporary.write_text(json.dumps(index,indent=2)+'\n');temporary.replace(cached)
        for member in index['ranges']:result.setdefault(member['digest'],{**member,'key':key,'archive_sha256':source['sha256']})
    return result


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--reference',required=True);ap.add_argument('--download',action='store_true');ap.add_argument('--target-object-suffix');ap.add_argument('--expected-manifest');args=ap.parse_args()
    ref=args.reference.removeprefix('docker.io/');repository,tag=ref.rsplit(':',1);assert re.fullmatch(r'swerebench(?:v2)?/[a-z0-9_.-]+',repository) and re.fullmatch(r'[A-Za-z0-9_.-]+',tag)
    client=PublicRegistry(repository);index_digest,index_raw=client.manifest(tag);index=json.loads(index_raw)
    if 'manifests' in index:
        candidates=[x for x in index['manifests'] if x.get('platform',{}).get('architecture')=='amd64' and x.get('platform',{}).get('os')=='linux'];assert len(candidates)==1
        manifest_digest,manifest_raw=client.manifest(candidates[0]['digest'])
    else:manifest_digest,manifest_raw=index_digest,index_raw
    if args.expected_manifest:assert manifest_digest==args.expected_manifest,'Public source tag changed between bounded attempts'
    manifest=json.loads(manifest_raw);descriptors=[manifest['config'],*manifest['layers']]
    assert manifest['schemaVersion']==2 and all(re.fullmatch(r'sha256:[0-9a-f]{64}',x['digest']) and type(x['size']) is int and x['size']>0 for x in descriptors)
    total=sum(x['size'] for x in descriptors);assert total<50*1024**3,'Image exceeds this worker cache capacity'
    if args.target_object_suffix:assert re.fullmatch(r'round2_verse/phase2b/source-images-20261213/[0-9a-f]{64}/image\.oci\.tar',args.target_object_suffix)
    output=(Path('work/round2_verse/phase2b/public-input-cache')/hashlib.sha256(('docker.io/'+ref).encode()).hexdigest()) if args.target_object_suffix else Path('work/round2_verse/phase2b/public-image-cache')/manifest_digest.split(':')[1];output.mkdir(parents=True,exist_ok=True)
    identity={'reference':'docker.io/'+ref,'platform':'linux/amd64','registry_index_digest':index_digest,'manifest_digest':manifest_digest,'image_id':manifest['config']['digest'],'registry_blob_bytes':total,'registry_blob_count':len(descriptors),'model_api_calls':0,'api_tokens':0,'local_image_bytes_saved':0,'container_or_image_code_executed_on_mac':False,'storage_helper_sha256':HELPER_SOURCE_SHA256}
    (output/'source_identity.json').write_text(json.dumps(identity,indent=2)+'\n');(output/'manifest.json').write_bytes(manifest_raw)
    print(json.dumps(identity),flush=True)
    if not args.download:return
    key=PREFIX+(args.target_object_suffix or 'round2_verse/phase2b/public-image-cache/'+manifest_digest.split(':')[1]+'/image.oci.tar');store=bucket()
    # Keep the public Registry's explicit proxy, but send private OSS traffic
    # directly, as the existing CLI verifier does. No global setting changes.
    store.session.session.trust_env=False
    assert not store.object_exists(key),'Never overwrite an existing image cache object'
    reuse=verified_blob_ranges(store)
    sink=MultipartSink(store,key);deadline=time.monotonic()+7200;reused_bytes=0
    try:
        def header(name,size):
            entry=tarfile.TarInfo(name);entry.size=size;entry.mtime=0;data=entry.tobuf(format=tarfile.USTAR_FORMAT);assert len(data)==512;sink.write(data)
        def padding(size):sink.write(b'\0'*((-size)%512))
        def add(name,data):header(name,len(data));sink.write(data);padding(len(data))
        selected={'schemaVersion':2,'manifests':[{'mediaType':manifest['mediaType'],'digest':manifest_digest,'size':len(manifest_raw),'platform':{'os':'linux','architecture':'amd64'},'annotations':{'org.opencontainers.image.ref.name':'docker.io/'+ref}}]}
        add('oci-layout',b'{"imageLayoutVersion":"1.0.0"}');add('index.json',json.dumps(selected).encode());add('blobs/sha256/'+manifest_digest.split(':')[1],manifest_raw)
        seen=set()
        for number,item in enumerate(descriptors):
            if item['digest'] in seen:continue
            seen.add(item['digest']);print(json.dumps({'public_blob_number':number+1,'blob_count':len(descriptors),'bytes':item['size']}),flush=True)
            prior=reuse.get(item['digest'])
            if prior:assert prior['bytes']==item['size']
            def open_prior(offset,source=prior,descriptor=item):
                length=min(RANGE_BYTES,descriptor['size']-offset)
                response=store.get_object(source['key'],byte_range=(source['offset']+offset,source['offset']+offset+length-1))
                assert response.status==206 and response.content_length==length
                return response
            response=open_prior(0) if prior else client.open('blobs/'+item['digest'],start=0,total=item['size']) if item['size']>RANGE_BYTES else client.open('blobs/'+item['digest'])
            with response:
                reopen=open_prior if prior else (lambda offset,descriptor=item:client.open('blobs/'+descriptor['digest'],start=offset,total=descriptor['size']))
                reader=BlobReader(response,item['size'],item['digest'],deadline,reopen)
                header('blobs/sha256/'+item['digest'].split(':')[1],item['size'])
                if prior:
                    # Upload at most the boundary part, then copy 8..32MiB
                    # ranges inside OSS. Read/hash every byte for the producer
                    # SHA too; no layer file is created on the client.
                    if sink.buffer:sink.write(reader.read(min(item['size'],8*1024**2-len(sink.buffer))))
                    while item['size']-reader.bytes>=8*1024**2:
                        amount=min(32*1024**2,((item['size']-reader.bytes)//(8*1024**2))*(8*1024**2))
                        offset=prior['offset']+reader.bytes;data=reader.read(amount);sink.copy_verified_range(data,prior['key'],offset)
                while reader.bytes<item['size']:sink.write(reader.read(min(1024**2,item['size']-reader.bytes)))
                reader.validate();padding(item['size'])
            if prior:reused_bytes+=item['size']
        sink.write(b'\0'*1024);sink.write(b'\0'*((-sink.bytes)%10240))
        sink.finish()
    except BaseException:
        sink.abort();raise
    identity.update(bucket=BUCKET,key=key,sha256=sink.sha.hexdigest(),bytes=sink.bytes,all_registry_blob_sha256_verified=True,uploaded_to_oss=True,oss_cli_full_readback_verified=False,reused_prior_cli_verified_blob_bytes=reused_bytes,server_side_copied_blob_bytes=sink.server_copied_bytes,public_registry_request_counts=client.request_counts)
    (output/'producer_receipt.json').write_text(json.dumps(identity,indent=2)+'\n')
    from experiments.round2_verse.verify_oci import verify
    receipt=verify(BUCKET,key,identity['sha256'],identity['bytes'],identity['image_id'])
    (output/'cli_verified_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps({'official_public_image_oss_cli_verified':True,'sha256':identity['sha256'],'bytes':identity['bytes'],'local_image_bytes_saved':0}),flush=True)

if __name__=='__main__':main()
