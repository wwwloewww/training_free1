"""Independent Rev12 paths and pinned history identities."""
from pathlib import Path

from ..phase2b_rev9.common import CALIBRATION_SHA, EPISODES, LEDGER, PRIOR_PAID, PRIOR_PUBLIC
from ..phase2b_rev9.common import PUBLIC as REV9_PUBLIC, WORK as REV9_WORK, ZERO as REV9_ZERO
from ..phase2b_rev8_relaunch.prepare_gate import ROOT, read, sha, sign_transfer, write

NAME = 'phase2b_rev12'
PACKAGE = 'phase2b_rev8_resume'
SOURCE = Path(__file__).parent
WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
ZERO = WORK / 'verse-rev12-zero-v1'
MICRO = WORK / 'verse-rev12-micro-v1'
ATTACHMENT_SHA = '2edccd987d2c84d71cc68c42d8d5b17ec05c9c96ae396790464a86c75f99ff6a'
BASELINE = '5f44aa7cbb83deaf747efc684ad0704baf391d65'
REV9_ZERO_SHA = '6fba05d16421b26bc82a96805fd43f3c478fbaf609edf3e99c8ad21b942bdfb7'
REV9_DELIVERY_SHA = '51f0f61ad5d33278ff14bcc48daacf44d1919086bae87dbb43b0bbb0ab35fb5c'
LIMIT = 50_000_000
CAPS = {'2B-0': 0, '2B-1': 4_000_000, '2B-2': 14_500_000, '2B-3': 35_000_000}

REVIEW_WORK = WORK.parent / 'phase2b_rev11'
REVIEW_PUBLIC = PUBLIC.parent / 'phase2b_rev11'
REVIEW_ARCHIVES = {
    'verse-rev11-zero-v1': '417a938dc97196285831c902a24ef93d6d817cce046c9acbe27950fce0f5d11e',
    'verse-rev11-imo-v1': '834081885b63ea4416af51715b0f5c8b4a56ee9611a20e28013f81349b98e56c',
    'verse-rev11-micro-v1': 'b65b729b98624560f66321ad35b0e5d293ba7666fea35a7030291f982b85b401',
    'delivery': '5a3a3aed21075119098aad8bcca059e14dbf946c88d0577c70992846dcd92336',
}
PRIOR_SIZE = 2054
PRIOR_CONFIRMED = 18_656_254
PRIOR_RESERVED = 300_000
PRIOR_CHARGED = 18_956_254
STAGE3_PRIOR_CHARGED = 4_009_692
STAGE3_AVAILABLE = 30_990_308
REVIEW_LEDGER_SHA = '6415ff942e36689f71930610e668feb564eb0bc00f909318f3a938e6f3380fff'
REVIEW_LEDGER_BYTES = 2_027_520
