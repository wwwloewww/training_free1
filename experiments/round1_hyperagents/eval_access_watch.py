"""Host-side evidence of actual reads of read-only evaluation history."""
import ctypes
import os
from pathlib import Path
import select
import struct
import threading


class Watch:
    def __init__(self,root):
        self.root=Path(root)
        libc=ctypes.CDLL(None,use_errno=True)
        self.fd=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC)
        if self.fd<0:
            raise OSError(ctypes.get_errno(),'inotify unavailable')
        self.names={}
        for path in self.root.rglob('*'):
            if path.is_file():
                wd=libc.inotify_add_watch(self.fd,str(path).encode(),0x1|0x20)
                if wd<0:
                    raise OSError(ctypes.get_errno(),'inotify watch failed')
                self.names[wd]=str(path.relative_to(self.root))
        self.reads=set()
        self.opens=set()
        self.stop_event=threading.Event()
        self.thread=threading.Thread(target=self.poll,daemon=True)

    def poll(self):
        while not self.stop_event.is_set():
            ready,_,_=select.select([self.fd],[],[],0.1)
            if not ready:
                continue
            data=os.read(self.fd,65536)
            offset=0
            while offset+16<=len(data):
                wd,mask,cookie,length=struct.unpack_from('iIII',data,offset)
                offset+=16+length
                if wd in self.names:
                    if mask&1: self.reads.add(self.names[wd])
                    if mask&0x20: self.opens.add(self.names[wd])

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=1)
        os.close(self.fd)
        return {'read_events_observed':sorted(self.reads),'open_events_observed':sorted(self.opens),
                'evidence':'host inotify during coach execution only','causal_use_claimed':False}
