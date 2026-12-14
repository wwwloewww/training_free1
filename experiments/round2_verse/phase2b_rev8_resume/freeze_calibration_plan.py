"""Freeze score-independent split metadata; no task body, image or model access."""
from pathlib import Path
import hashlib
import json
import random

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'


def main():
    assert not (WORK/'STOP_LOSS.json').exists()
    manifest=ROOT/'results/round1/stage1a_smoke/split_manifest.json';raw=manifest.read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='802f91c858f2d5686dd9d2d696182d6d4ba228cc67d77660da4164d84c091d62'
    info=json.loads(raw)['domains']['imo_grading']['splits']['val']
    assert len(info['ids'])==50
    opaque=sorted(hashlib.sha256(('imo_grading/imo_swap_validation/'+str(i)).encode()).hexdigest()[:24] for i in info['ids'])
    selected=random.Random(42).sample(opaque,10)
    output={'schema':'verse-phase2b-rev8-resume-imo-calibration-plan/v1','seed':42,'sample_count':10,
            'source_role':'imo_swap_validation','source_count':50,'source_manifest_sha256':hashlib.sha256(raw).hexdigest(),
            'csv_sha256':info['sha256'],'opaque_validation10_ids':selected,'selection_uses_model_scores':False,
            'sealed_partition_located_or_read':False,'model_api_calls':0,'api_tokens':0}
    path=WORK/'future_imo_calibration_plan.json';assert not path.exists();path.write_text(json.dumps(output,indent=2)+'\n')
    print(json.dumps({'private_IMO_plan_frozen':True,'validation_questions':10,'sealed_access':False,'model_calls':0}))


if __name__=='__main__':main()
