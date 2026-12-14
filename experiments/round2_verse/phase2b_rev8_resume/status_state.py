"""One dedicated reentrant status lock, shared by all worker state access."""
class WorkerState(dict):
    def __init__(self,status_lock,initial):
        self.status_lock=status_lock
        with status_lock:super().__init__(initial)
    def update(self,*args,**kwargs):
        status_lock=self.status_lock
        with status_lock:return super().update(*args,**kwargs)
    def __setitem__(self,key,value):
        status_lock=self.status_lock
        with status_lock:return super().__setitem__(key,value)
    def __getitem__(self,key):
        status_lock=self.status_lock
        with status_lock:return super().__getitem__(key)
    def get(self,key,default=None):
        status_lock=self.status_lock
        with status_lock:return super().get(key,default)
    def snapshot(self):
        status_lock=self.status_lock
        with status_lock:return dict(self)
