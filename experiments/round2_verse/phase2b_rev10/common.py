"""Independent Rev10 paths and pinned history identities."""
from pathlib import Path

from ..phase2b_rev9.common import CALIBRATION_SHA, EPISODES, LEDGER, PRIOR_PAID, PRIOR_PUBLIC
from ..phase2b_rev9.common import PUBLIC as REV9_PUBLIC, WORK as REV9_WORK, ZERO as REV9_ZERO
from ..phase2b_rev8_relaunch.prepare_gate import ROOT, read, sha, sign_transfer, write

NAME = 'phase2b_rev10'
PACKAGE = 'phase2b_rev8_resume'
SOURCE = Path(__file__).parent
WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
ZERO = WORK / 'verse-rev10-zero-v1'
CALIBRATION = WORK / 'verse-rev10-imo-v1'
MICRO = WORK / 'verse-rev10-micro-v1'
ATTACHMENT_SHA = '331f49f1c83ab703150917c1490d2e78232dccbcd3a3f5da8067438c56687cea'
BASELINE = '7378b7bcd9779c5711b8f1e8181ff6ecf19a4e24'
REV9_ZERO_SHA = '6fba05d16421b26bc82a96805fd43f3c478fbaf609edf3e99c8ad21b942bdfb7'
REV9_DELIVERY_SHA = '51f0f61ad5d33278ff14bcc48daacf44d1919086bae87dbb43b0bbb0ab35fb5c'
LIMIT = 50_000_000
CAPS = {'2B-0': 0, '2B-1': 4_000_000, '2B-2': 14_500_000, '2B-3': 35_000_000}
