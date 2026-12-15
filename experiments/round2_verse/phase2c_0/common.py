"""Approved Phase 2C-0 namespace and historical anchors."""
from pathlib import Path

from ..phase2b_rev8_relaunch.prepare_gate import ROOT, read, sha, sign_transfer, write

NAME = 'phase2c_0'
SOURCE = Path(__file__).parent
WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
REV12_WORK = WORK.parent / 'phase2b_rev12'
REV12_PUBLIC = PUBLIC.parent / 'phase2b_rev12'
BASELINE = 'ee241d3b5a5cbf22ad1173cccd46f98f51a738ac'
ATTACHMENT_SHA = '269e020c5d86ef8be105692f3bd43573240e0204f3d24022f8f04dae7e14a2ed'
REV12_ARCHIVES = {
    'verse-rev12-zero-v1': 'be943b99e3ce9717866971927322d2caf1912e4295689135439e2265a8be676d',
    'verse-rev12-micro-v1': '5abe7072c8445a65a454d5050400c97d9c87713c1e316e0cfabc9d8c1db5eb01',
    'delivery': '9c7a12f1ba0bddf0e411b4b29f5293b78b9b5435e4b1bd90fa00bfd6b12c7135',
}
G_DIFF_SHA = '4058f53659a12a8355e8b92ebb50860755cf4bbf87846297e6cf41bd4c120112'
ZERO = WORK / 'verse-phase2c0-forensics-v1'
SOURCE_RUN = WORK / 'verse-phase2c0-id110-sources-v1'
OSS_PROBE = WORK / 'verse-phase2c0-oss-cli-probe-v2'
