"""Registered executor selection and model-native bounds; no transport or codec."""
from pathlib import Path
import hashlib
import json
import re

E1_SNAPSHOT='qwen3.7-plus-2026-05-26'
E1_ALIAS='qwen3.7-plus'
E2_ALIAS='qwen3.8-flash'
OPTIONALS=('deepseek-v4-pro','glm-5','MiniMax-M2.5')
CORE_FILES=('codec.py','codec_core.py','native_streaming.py','broker.py','budget.py','model_policy.py','gate_policy.py')
FROZEN_CODEC_FILES=('codec.py','codec_core.py','native_streaming.py')

def is_executor_id(model):
    return isinstance(model,str) and (model in (E1_SNAPSHOT,E1_ALIAS,E2_ALIAS) or re.fullmatch(r'qwen3\.8-flash-(?:\d{4}-\d{2}-\d{2}|\d{4})',model) is not None)

def family(candidate,model):
    if not isinstance(model,str):return False
    return bool(re.fullmatch(r'qwen3\.7-plus(?:-\d{4}-\d{2}-\d{2})?',model)) if candidate=='E1' else bool(re.fullmatch(r'qwen3\.8-flash(?:-\d{4}-\d{2}-\d{2}|-\d{4})?',model))

def resolve_catalog(ids):
    ids=set(ids);first=None;second=None
    if E1_SNAPSHOT in ids:first=E1_SNAPSHOT
    elif {x for x in ids if x.startswith(E1_ALIAS)}=={E1_ALIAS}:first=E1_ALIAS
    snapshots=[x for x in ids if re.fullmatch(r'qwen3\.8-flash-(?:\d{4}-\d{2}-\d{2}|\d{4})',x)]
    if snapshots:
        def date_key(value):
            tail=value[len(E2_ALIAS)+1:];return tail.replace('-','') if len(tail)==10 else '2026'+tail
        latest=max(map(date_key,snapshots));winners=[x for x in snapshots if date_key(x)==latest]
        if len(winners)==1:second=winners[0]
    if second is None and E2_ALIAS in ids:second=E2_ALIAS
    return {'E1':first,'E2':second}

def executor_pass(result):
    return bool(result.get('model') and is_executor_id(result['model']) and result.get('dialogs_completed',0)>=19 and result.get('attempted_dialogs')==20 and result.get('closed_loop_rate',0)>=.95 and result.get('all_standard_dialogs_reached_own_terminal_state') is True and result.get('censored_by_other_dialog')==0 and result.get('uncensored_measurement_complete') is True and result.get('long_stress_passed') is True and len(result.get('boundary_summary',[]))==3 and all(x.get('passed') is True for x in result['boundary_summary']) and result.get('unknown_requests')==0 and result.get('automatic_retries')==0 and result.get('fallbacks')==0 and result.get('model_identity_mismatch') is False and result.get('budget_guard_blocked_requests')==0 and isinstance(result.get('response_model_id'),str) and bool(result['response_model_id']))

class ExecutorLadder:
    def __init__(self,resolved):
        if set(resolved)!={'E1','E2'} or any(v is not None and (not is_executor_id(v) or not family(k,v)) for k,v in resolved.items()):raise PermissionError('Unregistered candidate mapping')
        self.resolved=dict(resolved);self.results=[];self.locked=None
    def next_candidate(self):
        if self.locked or len(self.results)==2:return None
        name=('E1','E2')[len(self.results)];return name,self.resolved.get(name)
    def record(self,name,result):
        expected=self.next_candidate()
        if expected is None or expected[0]!=name or result.get('model')!=expected[1]:raise PermissionError('Registered E1 -> E2 order/identity violated')
        self.results.append({'candidate':name,**result})
        if executor_pass(result) and family(name,result['response_model_id']):self.locked={'candidate':name,'model':result['model'],'response_model_id':result['response_model_id'],'gate_facts':dict(result)}
        return self.locked
    def diagnostics_allowed(self):return self.locked is not None or len(self.results)==2
    def can_enter_stage2(self,coach_passed,diagnostic_models):return bool(coach_passed and self.locked and set(diagnostic_models)==set(OPTIONALS))

def coach_reuse_decision(expected,current,prior_verified):
    valid=set(expected)==set(current)==set(CORE_FILES) and all(isinstance(x,str) and re.fullmatch('[0-9a-f]{64}',x) for x in [*expected.values(),*current.values()])
    same=valid and expected==current
    return {'coach_result_carried':bool(same and prior_verified is True),'coach_full_probe_required':not(same and prior_verified is True),'core_hashes_identical':bool(same),'prior_archive_verified':prior_verified,'changed_core_files':[n for n in CORE_FILES if expected.get(n)!=current.get(n)]}

def new_qwen_bound(body):
    wire=len(json.dumps(body,ensure_ascii=True).encode())+4096+1024*len(body['messages'])
    if wire>983616:raise ValueError('New Qwen native input ceiling; no clipping')
    # Reserve the full separately documented reasoning allowance even where
    # provider parameter descriptions differ about combined output accounting.
    return max(300000,wire+262144+body['max_tokens'])

def load_solver_lock(approval):
    if not isinstance(approval,dict):raise PermissionError('Pinned Gate1 approval required')
    raw=Path(approval['gate_files']['2B-1']).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=approval['expected_gate_hashes']['2B-1']:raise PermissionError('Gate1 SHA mismatch')
    gate=json.loads(raw);lock=gate.get('solver_lock')
    if gate.get('status')!='passed' or gate.get('schema')!='verse-phase2b-rev8-resume-gate/v1' or not isinstance(lock,dict) or not is_executor_id(lock.get('model')) or lock.get('candidate') not in ('E1','E2') or not executor_pass(lock.get('gate_facts',{})):raise PermissionError('No fully passed registered Qwen solver lock')
    return lock
