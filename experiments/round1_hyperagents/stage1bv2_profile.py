"""Approved four-change profile around the unchanged historical search driver."""
import os
from pathlib import Path
import sys
import threading
import time


def install():
    assert sys.platform=='linux','Experiment execution is Nebula/Linux only'
    import stage1b_driver as driver
    import stage1b_runtime as runtime
    import stage1bv2_rpc as rpc
    from step2a_proposals import editable_v2,validate_coach_mounts
    driver.RPC=rpc.RPC;driver.start=rpc.start;runtime.start=rpc.start;driver.editable=editable_v2
    original_container=runtime.Runtime.container
    def container(self,name,mounts,command,*args,**kwargs):
        if any(dest=='/workspace' for src,dest,mode in mounts):
            roles={'/workspace':'actor_source','/eval_history':'sanitized_history','/input':'coach_config',
                   '/output':'actor_output','/proxy':'role_bound_socket','/runner':'trusted_actor_runner'}
            validate_coach_mounts([(roles.get(dest,'FORBIDDEN'),dest,mode) for src,dest,mode in mounts])
        return original_container(self,name,mounts,command,*args,**kwargs)
    runtime.Runtime.container=container
    original_question=runtime.Runtime.question
    ramp={};condition=threading.Condition()
    def question(self,source,row,generation,split,case):
        if generation!=0:return original_question(self,source,row,generation,split,case)
        with condition:
            state=ramp.setdefault(self.name,{'started':time.monotonic(),'active':0})
            while True:
                seconds=time.monotonic()-state['started'];cap=2 if seconds<8 else 4 if seconds<16 else 8 if seconds<24 else 16
                if state['active']<cap:state['active']+=1;break
                condition.wait(.25)
        try:return original_question(self,source,row,generation,split,case)
        finally:
            with condition:state['active']-=1;condition.notify_all()
    runtime.Runtime.question=question
    return driver


if __name__=='__main__':raise SystemExit(install().main())
