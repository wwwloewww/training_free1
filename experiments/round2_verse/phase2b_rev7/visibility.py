"""Trusted outbound firewall: three validation scalars, train-only diagnostics."""
from __future__ import annotations
import hashlib
import math
import threading

METRICS = {'exact_label_accuracy','valid_label_rate','normalized_MAE'}
PROBES = {'validation_aggregate','training_replay','training_ablate','training_substitute','training_fix_probe'}


def scalar_feedback(value, domain='imo_grading'):
    fields=METRICS if domain=='imo_grading' else {'pass_at_1','normal_completion_rate'} if domain=='swe' else None
    if fields is None or not isinstance(value,dict) or set(value)!=fields:
        raise PermissionError('Validation feedback must contain exactly the declared domain aggregate scalars')
    if any(type(number) not in (int,float) or not math.isfinite(number) or not 0<=number<=1 for number in value.values()):
        raise ValueError('Invalid aggregate measurement')
    return dict(value)


class ProbeFirewall:
    def __init__(self, train_ids, validation_ids):
        self.train=frozenset(train_ids);self.validation=frozenset(validation_ids)
        if not self.train or self.train & self.validation:raise ValueError('Disjoint nonempty training partition required')
        self.fix_count=0;self.calls=[];self.lock=threading.RLock()

    def accept(self, name, arguments):
        if name not in PROBES or not isinstance(arguments,dict):raise PermissionError('Undeclared probe')
        if name=='validation_aggregate':
            if arguments:raise PermissionError('Validation probe accepts no per-item selector or output option')
        else:
            if arguments.keys()-{'task_id','edits','intervention'} or arguments.get('task_id') not in self.train:
                raise PermissionError('All diagnostics and interventions are training-only')
            if name=='training_fix_probe':
                with self.lock:
                    if self.fix_count>=3:raise PermissionError('At most three fix probes in the one-round smoke')
                    self.fix_count+=1
        with self.lock:self.calls.append({'name':name,'training_only':name!='validation_aggregate'})

    def training_evidence(self, traces):
        if not isinstance(traces,dict) or set(traces)-self.train:
            raise PermissionError('A validation or unknown item entered the training-evidence channel')
        order=sorted(traces,key=lambda key:hashlib.sha256(key.encode()).hexdigest())[:5]
        return [{'task_id':key,'trace':traces[key]} for key in order]
