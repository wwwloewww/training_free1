"""Remote, pinned public Parquet fetch. Filters only fixed source train/val IDs.

No Dataset Viewer truncation is accepted and no model inference endpoint is used.
Raw public cache and wheels remain inside the protected OSS evidence archive.
"""
from pathlib import Path
import hashlib
import importlib
import json
import os
import subprocess
import sys
import urllib.parse

ROOT=Path.cwd();OUT=ROOT/'output'


def run(required,revision):
    from asset_discovery import public_get,EVENTS,progress
    base='https://hf-mirror.com';repo='nebius/SWE-rebench-leaderboard'
    meta=public_get(base+'/api/datasets/'+repo+'/revision/'+revision+'?blobs=true','swe_pinned_parquet_metadata')
    assert meta and meta['sha']==revision,'Pinned dataset metadata unavailable'
    try:duckdb=importlib.import_module('duckdb')
    except ImportError:
        wheels=OUT/'dependency-wheels';wheels.mkdir();site=OUT/'trusted-duckdb-site'
        env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
        cached=json.loads((ROOT/'private-offline.json').read_text()).get('duckdb_wheel')
        if cached:
            import urllib.request
            wheel=wheels/cached['filename'];expected=cached['sha256']
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(cached['get'],timeout=180) as response,wheel.open('wb') as handle:
                while chunk:=response.read(1024**2):handle.write(chunk)
            assert wheel.stat().st_size==cached['bytes']
        else:
            # Bounded fallback to a public mirror; no unbounded pip index traversal.
            import re,html
            page=OUT/'duckdb-simple.html'
            cp=subprocess.run(['curl','-4','--fail','--location','--connect-timeout','15','--max-time','60','--retry','0','--silent','--show-error','https://mirrors.aliyun.com/pypi/simple/duckdb/','-o',str(page)],env=env,capture_output=True,text=True,timeout=75)
            assert cp.returncode==0,'Cannot read public DuckDB wheel index'
            links=[html.unescape(x) for x in re.findall(r'href=["\']([^"\']+)["\']',page.read_text())]
            candidates=[x for x in links if 'duckdb-1.4.1-cp310-cp310-' in x and 'manylinux' in x and 'x86_64.whl' in x]
            assert len(candidates)==1,'Pinned compatible wheel is not uniquely identified'
            chosen=urllib.parse.urlsplit(candidates[0]);expected=urllib.parse.parse_qs(chosen.fragment).get('sha256',[None])[0]
            url=urllib.parse.urljoin('https://mirrors.aliyun.com/pypi/simple/duckdb/',urllib.parse.urlunsplit(chosen._replace(fragment='')))
            assert urllib.parse.urlsplit(url).hostname.endswith('aliyun.com') and expected
            wheel=wheels/Path(chosen.path).name
            cp=subprocess.run(['curl','-4','--fail','--location','--connect-timeout','15','--max-time','600','--retry','0','--silent','--show-error',url,'-o',str(wheel)],env=env,capture_output=True,text=True,timeout=615)
            assert cp.returncode==0,'Public DuckDB wheel download incomplete'
        assert hashlib.sha256(wheel.read_bytes()).hexdigest()==expected,'Pinned DuckDB wheel SHA mismatch'
        cp=subprocess.run([sys.executable,'-m','pip','install','--no-index','--no-deps','--target',str(site),str(wheel)],env=env,capture_output=True,text=True,timeout=90)
        assert cp.returncode==0,'Cannot install cached Parquet reader offline'
        (OUT/'duckdb_wheel_receipt.json').write_text(json.dumps({'filename':wheel.name,'sha256':expected,'bytes':wheel.stat().st_size,'source':'public PyPI package; SHA-verified OSS cache' if cached else 'public Aliyun PyPI mirror','installation':'offline --no-index --no-deps'})+'\n')
        sys.path.insert(0,str(site));duckdb=importlib.import_module('duckdb')
    files=[x for x in meta['siblings'] if x['rfilename'].endswith('.parquet')]
    files.sort(key=lambda x:('test-' not in x['rfilename'],x['rfilename']))
    records={};receipts=[];cache=OUT/'parquet-cache';cache.mkdir()
    for item in files:
        name=item['rfilename'];assert not Path(name).is_absolute() and '..' not in Path(name).parts
        if '2026_03' in name or '2026_07' in name:continue
        target=cache/(hashlib.sha256(name.encode()).hexdigest()[:8]+'-'+Path(name).name)
        url=base+'/datasets/'+repo+'/resolve/'+revision+'/'+urllib.parse.quote(name,safe='/')
        env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
        cp=subprocess.run(['curl','-4','--fail','--location','--max-redirs','5','--connect-timeout','20','--max-time','240','--retry','0','--silent','--show-error',url,'-o',str(target)],env=env,capture_output=True,text=True,timeout=255)
        if cp.returncode:
            receipts.append({'filename':name,'download_exit_code':cp.returncode,'error_tail':cp.stderr[-250:]});continue
        digest=hashlib.sha256(target.read_bytes()).hexdigest();lfs=item.get('lfs') or {};expected=lfs.get('sha256') or lfs.get('oid')
        if expected:assert digest==expected,'Public Parquet LFS SHA mismatch'
        placeholders=','.join('?' for _ in required)
        con=duckdb.connect(':memory:')
        result=con.execute('SELECT * FROM read_parquet(?) WHERE instance_id IN ('+placeholders+')',[str(target),*sorted(required)])
        names=[x[0] for x in result.description]
        rows=[dict(zip(names,x)) for x in result.fetchall()];con.close()
        for row in rows:
            iid=row['instance_id'];assert iid in required
            if iid in records:assert records[iid]==row,'Pinned Parquet duplicate task conflict'
            records[iid]=row
        receipts.append({'filename':name,'sha256':digest,'bytes':target.stat().st_size,'published_lfs_sha256':expected,'selected_rows':len(rows)})
        progress('swe_pinned_parquet_records',found=len(records),required=len(required),files_attempted=len(receipts))
        if len(records)==len(required):break
    def normalize(value):
        if isinstance(value,dict):return {k:normalize(v) for k,v in value.items()}
        if isinstance(value,(list,tuple)):return [normalize(x) for x in value]
        if hasattr(value,'isoformat'):return value.isoformat()
        return value
    records=normalize(records)
    (OUT/'swe_records.json').write_text(json.dumps(records,ensure_ascii=False)+'\n')
    metadata={'repository':repo,'revision':revision,'required_ids':len(required),'found_ids':len(records),'missing_ids':sorted(required-set(records)),'all_required_ids_found':len(records)==len(required),'retrieval':'Pinned Parquet over public mirror; exact file SHA and available published Git LFS SHA checked, only fixed train/val IDs selected.','parquet_receipts':receipts,'trusted_reader':{'name':'duckdb','version':duckdb.__version__},'raw_public_cache_visibility':'Trusted evaluator preparation only, never mounted to g or h.'}
    (OUT/'swe_records_index.json').write_text(json.dumps(metadata,indent=2)+'\n')
    return records,metadata
