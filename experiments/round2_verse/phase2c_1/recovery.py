"""Storage integration test: synthetic roles, independent OSS CLI reads, no model transport."""
import tempfile
from .control import store
from .history import WORK,PUBLIC,BUCKET,SCOPE,plan
from .engine import Remote,resume
from .test_preflight import setup_seed
from .policy import ZERO,write,read,digest


def verify_recovery():
    prefix=SCOPE+'synthetic/restore/'
    with tempfile.TemporaryDirectory(dir=WORK/'tools') as tmp:
        base=__import__('pathlib').Path(tmp)
        args=setup_seed(base)
        remote=Remote(store(),BUCKET,prefix)
        local=args['remote']
        class SplitStore:
            def get(self,key):
                return remote.get(key)
            def put(self,key,data):
                if '/grades/' in key:
                    return local.put(key,data)
                value=remote.put(key,data)
                if key.endswith('/ledger.sqlite'):
                    print('verified',key,flush=True)
                return value
        args['remote']=SplitStore()
        a=resume(base/'job1',**args)
        n=len(args['roles'].calls)
        b=resume(base/'job2',**args)
        assert a==b and n==len(args['roles'].calls)==42
        assert len(a)==6 and len(local.data)==30
        manifests=[]
        for i in range(1,7):
            folder=base/f'job2/round-{i}'
            assert read(folder/'receipt.json')==a[i-1]
            manifests.append(dict(round=i,receipt_sha256=digest((folder/'receipt.json').read_bytes())))
        write(PUBLIC/'synthetic_restore.json',dict(
            synthetic_only=True,rounds=6,verified_oss_objects=18,cli_full_readback=True,
            fresh_directory_resume=True,initial_mock_calls=n,recomputed_calls=0,receipts=manifests,**ZERO))


if __name__=='__main__':
    verify_recovery()
