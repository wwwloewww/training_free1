"""Pinned paths and evidence identities for the independent Rev9 run."""
from pathlib import Path
from ..phase2b_rev8_relaunch.prepare_gate import ROOT, read, sha, sign_transfer, write

NAME = 'phase2b_rev9'
SOURCE = Path(__file__).parent
WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
PRIOR = WORK.parent / 'phase2b_rev8_relaunch'
PRIOR_PUBLIC = PUBLIC.parent / 'phase2b_rev8_relaunch'
PRIOR_ZERO = PRIOR / 'verse-phase2b-rev8-relaunch-gate0-20261214-v1'
PRIOR_PAID = PRIOR / 'verse-phase2b-rev8-relaunch-calibration-20261214-v1'
ZERO = WORK / 'verse-rev9-zero-20261214-v1'
MICRO = WORK / 'verse-rev9-micro-20261214-v1'
ATTACHMENT = Path('/Users/zhanghangrui/.codex/attachments/dbe774ad-1d27-4f2f-b443-8ac8c8c04ed1/pasted-text-1.txt')
ATTACHMENT_SHA = 'e2c21a06ef9f835b222a5a08cdda9f91b6f01180e0e16f4310748f74597018d9'
BASELINE = 'b45de92ae85c5b9acc3bf5883a83cb916ddf9424'
CALIBRATION_SHA = 'ed180a13f6f5e68f8b92d196a0291022f20f75785cb969f8b2f0ec4ceb195ff7'
ZERO_SHA = '362704073b261319a62d67f42136b84290f6c655a6709d255ea51a959458d15e'
DELIVERY_SHA = 'aa5405803dd9d71cf430fdfa02015329b34427e0f61a3f53562f5f16183bb819'
LEDGER = 'output/production-ledger.sqlite'
EPISODES = 'output/all_task_episode_receipts.private.json'
CAPS = {'2B-0': 0, '2B-1': 4_000_000, '2B-2': 13_000_000, '2B-3': 35_000_000}
HISTORICAL_CALLS = 1721
HISTORICAL_CONFIRMED = 14_585_042
HISTORICAL_RESERVATION = 300_000
