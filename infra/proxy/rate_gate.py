"""Account-model traffic bounds shared by all seeds, separate from billing."""
from collections import defaultdict
import threading
import time
import uuid
from datetime import datetime


class RateBoundExceedsQuota(RuntimeError):pass
class RateWaitCancelled(RuntimeError):pass
class RateQueueExpired(RateWaitCancelled):pass


class RateGate:
    def __init__(self,limits,clock=time.time,allow_serialized_oversized=False):
        self.limits=limits;self.clock=clock;self.condition=threading.Condition()
        self.allow_serialized_oversized=allow_serialized_oversized
        self.entries={};self.stopped=set()
        self.waiters=defaultdict(list)
        for value in limits.values():
            assert all(type(value[key]) is int and value[key]>0 for key in
                       ('usage_limit','usage_limit_period'))
            assert ((value['request_limit'] is None and value['request_limit_period'] is None) or
                    all(type(value[k]) is int and value[k]>0 for k in ('request_limit','request_limit_period')))
            assert value['usage_limit_field']=='total_tokens'

    def prune(self):
        now=self.clock()
        for ident,row in list(self.entries.items()):
            limits=self.limits[row['model']]
            if row['finished'] is not None and now-row['finished']>=limits['usage_limit_period'] and now-row['started']>=(limits['request_limit_period'] or 0):
                del self.entries[ident]

    def try_acquire(self,model,upper,ticket=None):
        with self.condition:
            self.prune();limits=self.limits[model];now=self.clock()
            if model in self.stopped:raise RateWaitCancelled('Traffic-bound invariant requires review')
            oversized=upper>limits['usage_limit']
            if oversized and not self.allow_serialized_oversized:
                raise RateBoundExceedsQuota('A single request upper bound exceeds the verified account traffic window; no dispatch')
            if self.waiters[model] and self.waiters[model][0]!=ticket:return None
            rows=[r for r in self.entries.values() if r['model']==model]
            requests=sum(now-r['started']<limits['request_limit_period'] for r in rows) if limits['request_limit'] else 0
            amount=sum(r['amount'] for r in rows if r['finished'] is None or now-r['finished']<limits['usage_limit_period'])
            if limits['request_limit'] and requests>=limits['request_limit']:return None
            if oversized:
                # A text-wire upper bound is not a measured token count. Admit
                # one such request only in an otherwise empty model window.
                # Billing still reserves the complete proven upper bound.
                if rows:return None
            elif amount+upper>limits['usage_limit']:return None
            ident=uuid.uuid4().hex
            self.entries[ident]={'model':model,'amount':upper,'upper':upper,'started':now,'finished':None}
            return ident

    def acquire(self,model,upper,stopped):
        # Leave the rest of the fixed 4800s RPC window for the existing
        # 3600s stream wall, bounded socket tail, and OSS delivery.
        deadline=self.clock()+450
        with self.condition:
            ticket=uuid.uuid4().hex;self.waiters[model].append(ticket)
            try:
                while True:
                    if stopped():raise RateWaitCancelled('Seed stopped before traffic admission')
                    permit=self.try_acquire(model,upper,ticket)
                    if permit:return permit
                    if self.clock()>=deadline:raise RateQueueExpired('Bounded traffic queue segment expired without dispatch')
                    self.condition.wait(timeout=.5)
            finally:
                self.waiters[model].remove(ticket);self.condition.notify_all()

    def finish(self,ident,actual=None,terminal=False):
        with self.condition:
            row=self.entries[ident]
            if actual is not None:
                if type(actual) is not int or not 0<=actual<=row['upper']:
                    self.stopped.add(row['model']);self.condition.notify_all()
                    raise ValueError('Measured usage exceeded the traffic upper bound')
                row['amount']=actual;row['finished']=self.clock()
            elif terminal:
                # An HTTP error is terminal, but its billing remains unknown.
                # Charge its complete upper bound to this whole traffic window.
                row['finished']=self.clock()
            self.condition.notify_all()

    def cancel(self,ident):
        with self.condition:
            del self.entries[ident];self.condition.notify_all()

    def recover(self,records,closed_http_errors=None):
        with self.condition:
            for row in records:
                model=row['mapped_model']
                if model not in self.limits:continue
                stamp=row.get('timestamp')
                if row['state']=='settled':
                    assert stamp is not None
                    self.entries['ledger-'+row['request_id']]={'model':model,'amount':row['used'],'upper':row['reserved'],
                        'started':stamp,'finished':stamp}
                else:
                    closed=(closed_http_errors or {}).get(row['request_id'])
                    finished=(datetime.fromisoformat(closed['timestamp_utc']).timestamp()+closed['latency_ms']/1000) if closed else None
                    self.entries['ledger-'+row['request_id']]={'model':model,'amount':row['reserved'],'upper':row['reserved'],
                        'started':finished if finished is not None else self.clock(),'finished':finished}
            self.prune()
