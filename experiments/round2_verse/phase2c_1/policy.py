"""No authorizations in this phase. No model transport in the worker."""
import json
from hashlib import sha256
from pathlib import Path

if not __debug__:
    raise RuntimeError('Verification requires assertions')
BASELINE = 'e5502eda1669eb99c469e4f17d4923dc5d6feb79'
V14_DELIVERY = '6069600c0d56be39d26669320fc5a3f3ec126f456984a4a3833ae5a68804ea5f'
V14_RECEIPT = '4c9bb6b8b2287a042d99f7e0667a2141ec134e00fb473387731517cff0ca7380'
SOURCE = '2360f1402864d9e0089fdfe0927bc6884d46a96ec161a7cd2477aaff158108ca'
SPLIT = 'bc68cc48104b7672ffd25cd86f355c08e78824a0dcd91f7f09b654a779ec1404'
NAME = 'phase2c_1a_preflight'
CLOSED = dict.fromkeys(('stage1c_authorized','verse_full_evolution_authorized',
                        'phase2c_1_evolution_authorized','sealed_test_model_eval_authorized'), False)
ZERO = dict(model_key_read=False, model_api_calls=0, api_tokens=0)
LEVELS = (128,64,32,16,6)
EXCLUDED = '6d2e45d513801824726f4bf6'
WALL = dict(optimizer=14400, outer_meta=3600, validation_aggregate=10800, executor_swe=3300)
MODELS = dict(optimizer='qwen4-max',outer_meta='qwen4-max',executor='qwen3.7-plus-2026-05-26')
PIP_ENV = ('PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/,PIP_DEFAULT_TIMEOUT=90,'
           'PIP_RETRIES=10,PIP_DISABLE_PIP_VERSION_CHECK=1')
AUTH = dict(stage=NAME, baseline_commit=BASELINE, v14_delivery_sha256=V14_DELIVERY,
            v14_receipt_sha256=V14_RECEIPT, source_manifest_sha256=SOURCE, private_split_sha256=SPLIT,
            authorizations=CLOSED, credential_names=['rock'], hard_token_budget=0, model_calls_allowed=False,
            models=MODELS, wall_seconds=WALL, arm='I0_aware_verse', seed_wisdom=False,
            temperature=0, enable_thinking=True, sdk_retries=0, automatic_retries=0, fallback=False, store_diff=False,
            rock_project='my_project', cluster='vpc-sg-a', cpus=2, memory='4g', disk='20g', auto_clear=4200,
            lifetime_grace_seconds=30, lifetime_poll_seconds=3, cleanup_seconds=180,
            audit_capacity=6, audit_interval=8.0, ramp_interval=0.8, ramp_levels=list(LEVELS),
            ramp_timeout=300, required_fraction=0.95, **ZERO)


def digest(data):
    return sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def write(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, allow_nan=False)+'\n')


def verify(obj):
    if json.dumps(obj, sort_keys=True) != json.dumps(AUTH, sort_keys=True) or any(CLOSED.values()):
        raise PermissionError('Unreviewed stage or model access')


def clean_env():
    import os
    return {k:os.environ[k] for k in ('PATH','HOME','USER','TMPDIR','LANG','LC_ALL') if k in os.environ}
