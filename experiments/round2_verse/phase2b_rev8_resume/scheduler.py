"""Proactive client pacing only. Never retries or repairs a response."""
import threading
import time
import concurrent.futures

POLICY={'coach_dialog_concurrency':2,'coach_min_dispatch_interval_seconds':2.0,'coach_pre_stress_cooldown_seconds':30.0,'calibration_task_concurrency':2,'micro_coach_min_dispatch_interval_seconds':1.0,'automatic_retries':0}

def validate_policy(value):
    if value!=POLICY or any(type(value[k]) is not type(v) for k,v in POLICY.items()):raise PermissionError('Rev7 pacing policy cannot drift')
    return True

class DispatchSmoother:
    def __init__(self,minimum,*,clock=time.monotonic,sleep=time.sleep):
        if minimum<0:raise ValueError('Nonnegative dispatch gap')
        self.minimum=minimum;self.clock=clock;self.sleep=sleep;self.lock=threading.Lock();self.last=None;self.receipts=[]
    def before_dispatch(self,model):
        if model!='qwen4-max':return
        with self.lock:
            if self.last is not None:
                delay=self.minimum-(self.clock()-self.last)
                if delay>0:self.sleep(delay)
            now=self.clock()
            self.receipts.append({'model':model,'monotonic':now,'previous_dispatch_gap_seconds':None if self.last is None else now-self.last,'configured_minimum_seconds':self.minimum})
            self.last=now

def cool_down(seconds,*,clock=time.monotonic,sleep=time.sleep):
    if seconds!=30.0:raise PermissionError('Exactly30-second pre-stress cooldown')
    start=clock();sleep(seconds);end=clock()
    if end-start<seconds:raise RuntimeError('Pre-stress cooldown not completed')
    return {'started_monotonic':start,'ended_monotonic':end,'elapsed_seconds':end-start,'model_calls':0}

def two_pipelines(functions,on_fault):
    """Exactly two domain streams; a fault closes admission immediately."""
    if set(functions)!={'swe','imo_grading'}:raise PermissionError('Two approved domains only')
    abort=threading.Event();values={}
    def one(name,function):
        try:return function(abort)
        except BaseException:
            abort.set();on_fault();raise
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures={pool.submit(one,k,v):k for k,v in functions.items()}
        for future in concurrent.futures.as_completed(futures):values[futures[future]]=future.result()
    return values
