"""Only Seed 42 and rounds two and three. No implicit authorization for continuation."""
import json,os
from pathlib import Path
from hashlib import sha256
if not __debug__: raise RuntimeError('Assertions required')
PREVIOUS_RUN='phase2c_1b_seed42_r2_3'
NAME=PREVIOUS_RUN+'_v2'
PRIOR_R2_3_DELIVERY='ef8dc77fc79549869aae19cde2fab4ece3b55d8c7dbbcd04ed0716e8154cb4ac'
PRIOR_R2_3_RECEIPT='866d9ecb5c0391651aa1f23ae6ef16bf384f1343adae2acb733c4443a2458067'
FORENSIC_COMMIT='38a47fea5cb1c0c5cc1e1463d180b1f43a7e3182'
S015='83616cf2e23f4cdaab506cb25aecaf24bb0310f51d65ebb8d7ea40a5a428e835'
V3='phase2c_1b_seed42_r1_v3'
PRIOR_R1_V3_DELIVERY='19db4bb062b7c8c963bbfcb275709d0369e246b6e943d4a877cef94a66bb4bde'
PRIOR_R1_V3_RECEIPT='716a04044e26f46afef85e564f583de8224087938ce662a3a711b448cbc3ca07'
V2='phase2c_1b_seed42_r1_v2'
PRIOR_R1_V2_DELIVERY='d40da908b36afc5e3963b12cda4d87b2f2a2831b6edf2adbefe3ae771244b220'
PRIOR_R1_V2_RECEIPT='7cc64dae760d483410aa41a8d0935fc0cb7646282d8e9a66c87b72cacb9c9ecd'
R1='phase2c_1b_seed42_r1'
PRIOR_R1_DELIVERY='237ba9997f8606824cdd1c739773a6f660b26afc4e827b061741a7404f34f0ce'
PRIOR_R1_RECEIPT='974eee9861f95a27631f773aeb8879004ad3e2ec00097587d27d1f2e6674b47f'
V4='phase2c_1b_seed42_r1_v4'
PRIOR_R1_V4_DELIVERY='91ab0b90e3facb37b95d66a9df0f0ce1db1bd0a8692cb6d732c48b2ddff04bc7'
PRIOR_R1_V4_RECEIPT='3b783d2c64197105305506a6cefa6ff561f7dcb37e35a85764ac257fae59bde0'
FORENSICS='8bae2f3b1a5615ba14c7d306ae28e58d14733a76cc7d215d34484b8c32c4984d'
V5='phase2c_1b_seed42_r1_v5'
PRIOR_R1_V5_DELIVERY='8c45d916a144f46d4b8df1fa8bc81b12bda60263d0f54b0dd7d6a2158a16d33d'
PRIOR_R1_V5_RECEIPT='5bf91711b724c78257ef3ad94e43af1281631041edb22dbd582ac70d18834f2f'
ROUND1_CHECKPOINT_SUFFIX='round2_verse/phase2c_1b_seed42_r1_v5/checkpoints/round-1/evidence.tar.gz'
ROUND1_CHECKPOINT_SHA256='7020dec6ddbdc0a0b5167bda3d169df8027a29c5af9a2444447947648f1199bf'
G1='dab01357639e466ecf96f6a997ff1b7795982fd4fafc5755fa6a7723723de4ef'
R1_DB='phase2c-1b-seed42-r1-v5.sqlite'
HISTORICAL_CONFIRMED=68272989
ROUNDS_ALLOWED=(2,3)
SLOTS=80
# One full wave at the v5 wire and output caps.
R3_RESERVE=(983616+32768+10)+5*(983616+262144+32768+10)
THINK=16384
MICRO=25000
SSE_SECONDS=1200
PRIOR='phase2c_1b_seed42_r1_3'
PRIOR_DELIVERY='da4667504886f5ed0044880bbd6dc173da420d80dd1cd56e28e587d8eb17bbc1'
PRIOR_RECEIPT='40a63d2156b3c4113c2ed56b662832098fe50c8164a2ba93ffe26c60e8ef45ff'
QUARANTINED_BASELINE_SUFFIX='round2_verse/phase2c_1b_seed42_r1_3/checkpoints/baseline/quarantine.tar.gz'
QUARANTINED_BASELINE_SHA256='13f8145bbe7c6203fb59f0f7402ccf346343ac6c62956c5de360d9d9ae81347c'
H0='a043a9e31b4f987c0b00f0f4020168255ca28780695f7eab05a37c7e100dc914'
G0='3730517dacc3645c8e41298d1ddf3a356b7bc324fece4199e4b1b57a874ed51d'
HISTORY_TOKENS=16168060
OLD_DB='phase2c-1b-seed42-r1-3.sqlite'
BASELINE='7a424e7c752cbc4531888c55a4d160096cb728b2'
PRE='phase2c_1a_preflight'
DELIVERY_A='9f8eb48d9534698ef62b29a20dda87f58b4020fe16ba17e299b0236ca4f7ba81'
RECEIPT_A='e9a7ff44f8720803c4ae91b395262be1cbc9c8fdd99325fb4209952632b68c08'
SPLIT='bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404'
SOURCE='2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca'
TRAIN='dfc6545727f3eba8bb28678f 8c2d9448255dcc8cf95abe22 72d4f460a64560dbd812539d daf182d63a0279273930310b fb795d6c2df1dbff15b65f00'.split()
GATE='c0cae419900e3b4b1e2aa9fc c5b390680323b3c988e04100 9f590b267bf385d02e1a091e'.split()
VAL=GATE+'c4b560030a3d15f9e47af714 4ea5d9459e55bbf3bf5437dc'.split()
FLAGS=dict(stage1c_authorized=False,verse_full_evolution_authorized=False,phase2c_1_evolution_authorized=True,sealed_test_model_eval_authorized=False)
LIMIT=55000000
DB='phase2c-1b-seed42-r2-3-v2.sqlite'
WALL=dict(optimizer=14400,outer_meta=3600,validation_aggregate=10800,executor_swe=3300)
MODELS=dict(optimizer='qwen4-max',outer_meta='qwen4-max',executor='qwen3.7-plus-2026-05-26')
AUTH=dict(stage=NAME,s015_sha256=S015,rock_read_retries=3,loop_consecutive=2,loop_total=5,forensics_sha256=FORENSICS,wire_limit=983616,trace_bytes=49152,patch_bytes=16384,baseline=BASELINE,authorizations=FLAGS,seed=42,target_rounds=3,first_round=2,round1_recompute=False,round1_sha256=ROUND1_CHECKPOINT_SHA256,grade_slots=SLOTS,round3_reserve=R3_RESERVE,final_validation=False,
          arm='I0_aware_verse',seed_wisdom=False,models=MODELS,wall_seconds=WALL,temperature=0,enable_thinking=True,thinking_budget=dict(executor=THINK,optimizer=None,outer_meta=None),stage0_model=MODELS["executor"],stage0_max_tokens=4096,stream=True,include_usage=True,sse_seconds=SSE_SECONDS,stage0_cap=MICRO,
          sdk_retries=0,automatic_retries=0,fallback=False,store_diff=False,hard_token_budget=LIMIT,
          train=TRAIN,shared_validation=VAL,rerun_gate0=False,baseline_waiver=True,baseline_sha256=QUARANTINED_BASELINE_SHA256,baseline_recompute=False,private_split_sha256=SPLIT,source_manifest_sha256=SOURCE,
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
