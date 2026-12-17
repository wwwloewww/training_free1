"""Only Seed 42 and three rounds. No implicit authorization for continuation."""
import json,os
from pathlib import Path
from hashlib import sha256
if not __debug__: raise RuntimeError('Assertions required')
NAME='phase2c_1b_seed42_r1_3'
BASELINE='14c718c0444952627b1b276943134810fcd9221b'
PRE='phase2c_1a_preflight'
DELIVERY_A='9f8eb48d9534698ef62b29a20dda87f58b4020fe16ba17e299b0236ca4f7ba81'
RECEIPT_A='e9a7ff44f8720803c4ae91b395262be1cbc9c8fdd99325fb4209952632b68c08'
SPLIT='bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404'
SOURCE='2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca'
TRAIN='dfc6545727f3eba8bb28678f 8c2d9448255dcc8cf95abe22 72d4f460a64560dbd812539d daf182d63a0279273930310b fb795d6c2df1dbff15b65f00'.split()
GATE='c0cae419900e3b4b1e2aa9fc c5b390680323b3c988e04100 9f590b267bf385d02e1a091e'.split()
VAL=GATE+'c4b560030a3d15f9e47af714 4ea5d9459e55bbf3bf5437dc'.split()
FLAGS=dict(stage1c_authorized=False,verse_full_evolution_authorized=False,phase2c_1_evolution_authorized=True,sealed_test_model_eval_authorized=False)
LIMIT=32000000
DB='phase2c-1b-seed42-r1-3.sqlite'
WALL=dict(optimizer=14400,outer_meta=3600,validation_aggregate=10800,executor_swe=3300)
MODELS=dict(optimizer='qwen4-max',outer_meta='qwen4-max',executor='qwen3.7-plus-2026-05-26')
AUTH=dict(stage=NAME,baseline=BASELINE,authorizations=FLAGS,seed=42,target_rounds=3,final_validation=False,
          arm='I0_aware_verse',seed_wisdom=False,models=MODELS,wall_seconds=WALL,temperature=0,enable_thinking=True,
          sdk_retries=0,automatic_retries=0,fallback=False,store_diff=False,hard_token_budget=LIMIT,
          train=TRAIN,shared_validation=VAL,gate0=GATE,private_split_sha256=SPLIT,source_manifest_sha256=SOURCE,
          project='my_project',cluster='vpc-sg-a',cpus=2,memory='4g',disk='20g',auto_clear=4200,
          rock_capacity=128,min_start_interval=.8,max_start_attempts=5,coach_concurrency=1,executor_concurrency=5,
          coach_interval=4,executor_interval=1)
def verify(v):
    if json.dumps(v,sort_keys=True)!=json.dumps(AUTH,sort_keys=True): raise PermissionError('Authorization drift')
def digest(data):return sha256(data).hexdigest()
def read(path):return json.loads(Path(path).read_bytes())
def write(path,obj):
    p=Path(path)
    tmp=p.with_suffix('.new')
    tmp.write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n')
    tmp.replace(p)
def clean_env():
    return {k:os.environ[k] for k in ('HOME','USER','PATH','TMPDIR','LANG') if k in os.environ}
