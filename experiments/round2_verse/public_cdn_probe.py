"""Linux-only, 90-second public input byte probe. No model/task execution."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request


def main():
    assert sys.platform=='linux'
    root=Path.cwd();meta=json.loads((root/'public-source-probe-metadata.json').read_text())
    if '--child' in sys.argv:
        private=json.loads((root/'private-source-probe.json').read_text())
        inherited='--inherited-proxy' in sys.argv
        opener=urllib.request.build_opener(urllib.request.ProxyHandler() if inherited else urllib.request.ProxyHandler({}));size=meta['range_bytes'];started=time.monotonic()
        request=urllib.request.Request(private['cdn_url'],headers={'Range':'bytes=0-'+str(size-1),'Accept-Encoding':'identity'})
        try:
            h=hashlib.sha256();count=0
            with opener.open(request,timeout=30) as response:
                assert response.status==206 and response.headers.get('Content-Range')=='bytes 0-'+str(size-1)+'/'+str(meta['official_blob_bytes'])
                while chunk:=response.read(min(1024**2,size-count+1)):
                    count+=len(chunk);h.update(chunk);assert count<=size
            passed=count==size and h.hexdigest()==meta['expected_range_sha256']
            result={'passed':passed,'bytes':count,'sha256':h.hexdigest(),'seconds':round(time.monotonic()-started,3)}
        except Exception as error:
            reason=getattr(error,'reason',None)
            result={'passed':False,'error_type':type(error).__name__,'reason_type':type(reason).__name__ if reason is not None else None,'reason_errno':getattr(reason,'errno',None),'http_status':getattr(error,'code',None),'seconds':round(time.monotonic()-started,3)}
        result['route']='inherited_platform_proxy' if inherited else 'direct'
        print(json.dumps(result));return
    # Record presence only; never emit proxy URLs, passwords or environment values.
    present=[key for key,value in os.environ.items() if key.upper() in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY') and value]
    deadline=time.monotonic()+90;probes=[]
    for inherited in ([False,True] if present else [False]):
        try:
            cp=subprocess.run([sys.executable,__file__,'--child']+(['--inherited-proxy'] if inherited else []),capture_output=True,text=True,timeout=min(45,max(0.1,deadline-time.monotonic())))
            probe=json.loads(cp.stdout);assert cp.returncode==0
        except subprocess.TimeoutExpired:probe={'passed':False,'bounded_timeout':True,'route':'inherited_platform_proxy' if inherited else 'direct'}
        probes.append(probe)
    result={'passed':any(x['passed'] for x in probes),'probes':probes,'inherited_proxy_variable_names_present':present,'proxy_values_or_credentials_emitted':False,'wall_limit_seconds':90}
    result.update(meta);result.update(model_api_calls=0,api_tokens=0,task_or_model_code_executed=False,source_layer_file_created=False)
    (root/'output/public_cdn_transfer_probe.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
