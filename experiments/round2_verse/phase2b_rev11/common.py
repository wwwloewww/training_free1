"""Independent Rev11 paths and pinned history identities."""
from pathlib import Path

from ..phase2b_rev9.common import CALIBRATION_SHA, EPISODES, LEDGER, PRIOR_PAID, PRIOR_PUBLIC
from ..phase2b_rev9.common import PUBLIC as REV9_PUBLIC, ZERO as REV9_ZERO
from ..phase2b_rev10.common import PUBLIC as REV10_PUBLIC, WORK as REV10_WORK, ZERO as REV10_ZERO
from ..phase2b_rev8_relaunch.prepare_gate import ROOT, read, sha, sign_transfer, write

NAME = 'phase2b_rev11'
PACKAGE = 'phase2b_rev8_resume'
SOURCE = Path(__file__).parent
WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
ZERO = WORK / 'verse-rev11-zero-v1'
CALIBRATION = WORK / 'verse-rev11-imo-v1'
MICRO = WORK / 'verse-rev11-micro-v1'
ATTACHMENT_SHA = 'bc5e58b625171f94030a91cf6df034d15418e8b921f4027fa2a327a269797109'
BASELINE = '5faab22355f694dec6d69ad80b0e4f8014576c98'
REV9_ZERO_SHA = '6fba05d16421b26bc82a96805fd43f3c478fbaf609edf3e99c8ad21b942bdfb7'
REV9_DELIVERY_SHA = '51f0f61ad5d33278ff14bcc48daacf44d1919086bae87dbb43b0bbb0ab35fb5c'
LIMIT = 50_000_000
CAPS = {'2B-0': 0, '2B-1': 4_000_000, '2B-2': 14_500_000, '2B-3': 35_000_000}
REV10_ZERO_SHA = 'cdb947c755d436578e6d6ce24a24b6273281ec0d6929483c5edd4172ca85e888'
REV10_DELIVERY_SHA = '6653cda86f0a33430c1f5a2a7e95b693c0860c3ae5f908e4d42958eb81fc44f0'
