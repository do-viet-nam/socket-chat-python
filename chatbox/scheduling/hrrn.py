"""Bounded per-request-type EWMA service estimates. Use under scheduler Condition."""
from collections.abc import Mapping
import math

class ServiceEstimates:
    # All unknown types share a bucket; client-supplied strings cannot grow memory without limit.
    TYPES=frozenset(('CHAT','CHAT_SEND','LOGIN','REGISTER','LOGOUT','PONG','PING','ERROR','LIST','ROOMS','HISTORY','FRIEND_REQUEST','FRIEND_ACCEPT','GROUP_CREATE'))
    def __init__(self, alpha=0.2, initial=0.002, minimum=0.0001):
        if not (0<alpha<=1 and math.isfinite(initial) and math.isfinite(minimum) and initial>=minimum>0):
            raise ValueError('Invalid EWMA configuration')
        self.alpha,self.initial,self.minimum=alpha,initial,minimum
        self.values={}
    def key(self,payload):
        name=payload.get('type') if isinstance(payload,Mapping) else None
        return name if isinstance(name,str) and name in self.TYPES else 'OTHER'
    def predict(self,payload):
        return self.values.get(self.key(payload),self.initial)
    def observe(self,payload,elapsed):
        if not math.isfinite(elapsed) or elapsed<=0: return
        old=self.predict(payload)
        self.values[self.key(payload)]=max(self.minimum,self.alpha*elapsed+(1-self.alpha)*old)
    def snapshot(self):
        return {key:1000*value for key,value in self.values.items()}
