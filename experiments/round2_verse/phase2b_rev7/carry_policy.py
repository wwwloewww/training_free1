"""Explicit Rev7 five-file evidence gate; coach is never carried."""
from pathlib import Path
import hashlib
from .model_policy import executor_pass

FIVE={'codec.py':'2b07b6050e298b0e901306b0f3330937dfb21391d67c99b609c30528af509129','codec_core.py':'79f6fec3dd4c28d0d6f751553d8082c4a811cec9515ed9362ca2ebe498fc14c6','native_streaming.py':'86b3073c0e96410fbd8157e8bc58262e9dd77a45fff53f645868653dcb831e49','broker.py':'d79db281dac209cd66282eee7ca3d5802c978baf3295c6f09cbde4d9124e8991','budget.py':'ebbbd14d4ac5a2d7eee099929aa11f785c20cfec6e2355ce71fea95ab9cbf495'}
ARCHIVES={'064228bff7acfa55bb34ead6ac5b78c0c8a986ec437582d1efa512eace619841','3abb3a146590338b90b2bbb4441587b2ce590781b90811d52c4bba8909042a4b'}
def hashes(root):return {n:hashlib.sha256((Path(root)/n).read_bytes()).hexdigest() for n in FIVE}
def decide(current,receipts,aggregate):
    verified={r['sha256'] for r in receipts if r.get('oss_cli_full_readback_verified') is True and r.get('all_member_sha256_verified') is True}
    same=current==FIVE;archives=ARCHIVES<=verified
    lock=aggregate.get('solver_lock');good=bool(lock and lock.get('candidate')=='E1' and lock.get('model')=='qwen3.7-plus-2026-05-26' and executor_pass(lock.get('gate_facts',{})))
    optionals=[r for r in aggregate.get('models',[]) if r.get('candidate','').startswith('optional:')]
    optional_good=len(optionals)==3 and {r.get('model') for r in optionals}=={'deepseek-v4-pro','glm-5','MiniMax-M2.5'} and all(r.get('unknown_requests')==0 and len(r.get('boundary_summary',[]))==3 and all(b.get('passed') is True for b in r['boundary_summary']) and r.get('formal_evolution')=='fail_closed_pending_human_review' for r in optionals)
    carry=bool(same and archives and good and optional_good)
    return {'schema':'verse-phase2b-rev7-carry/v1','baseline_commit':'49dcb6f2ed2143cf41cceaf164e40fd7a37b9d16','expected_five_core_sha256':FIVE,'current_five_core_sha256':current,'five_core_SHA_exact':same,'Rev6_archives_full_CLI_and_members_verified':archives,'E1_result_carried':carry,'E1_full_probe_required':not carry,'prior_solver_lock':lock if carry else None,'optional_diagnostics_carried':carry,'optional_formal_evolution':'fail_closed_pending_human_review','coach_result_carried':False,'coach_full_probe_required':True}
def qualification_zero_unknown(coach,solver):return coach.get('unknown_requests')==0 and solver.get('unknown_requests')==0
