"""Memoize only the fixed-trunk part of the numerical save contract.

Restores always follow the unmodified full reader. Every emitted snapshot
still binds the same bytes: cue order, motor order, learned banks, schema,
calibration, code hashes, dynamic tensors and the outer event ledger. Only
the initial frozen weights' digest for a previously seen cue ordering is
reused while the same immutable CPU evaluation tensors are installed. A
new individual never inherits this small cache.
"""
import copy
import numpy as np

class TrunkInventory:
    def __init__(self):
        self.stamp=None
        self.memo={}
        self.hits=0
        self.misses=0

    @staticmethod
    def stamp_of(fast):
        net=fast.net
        if net.training:raise ValueError('inference only')
        data=(*net.state_dict(keep_vars=True).values(),net.means,net.axes,net.basis,fast.unit)
        if any(v.requires_grad or v.device.type!='cpu' for v in data):raise ValueError('mutable evaluation tensors')
        try:
            return tuple((id(v),v.data_ptr(),v._version,v.shape,v.stride(),v.dtype) for v in data)
        except (AttributeError,RuntimeError):
            return None  # unsupported version counter: no memoization

    def resolve(self,fast,keys):
        key=tuple(keys)
        if any(k not in ('0','1') for k in key) or len(key)>2 or len(set(key))!=len(key):
            raise ValueError('unknown sensor stream')
        stamp=self.stamp_of(fast)
        if stamp is None:return fast._binding(keys)
        if self.stamp is not None and stamp!=self.stamp:
            raise ValueError('evaluation weights changed during a live session')
        self.stamp=stamp
        previous=self.memo.get(key)
        # Revisit the entire immutable component periodically as a consistency
        # check as well as on every restore and every new ordering.
        if previous is None or previous[1]>=31:
            digest=fast._binding(keys).tobytes()
            if self.stamp_of(fast)!=stamp or (previous is not None and previous[0]!=digest):
                raise ValueError('inconsistent frozen model binding')
            self.memo[key]=(digest,0)
            self.misses+=1
        else:
            digest=previous[0]
            self.memo[key]=(digest,previous[1]+1)
            self.hits+=1
        return np.frombuffer(digest,dtype=np.uint8)

def save(learner,path):
    """The local writer receives a shallow read view; no global class patch,
    no alteration of the online actor or of the normal restore operation.
    """
    session=learner.session
    if not (session.life._slow or session.life._motor):return session.save(path)
    cache=getattr(learner,'inventory',None)
    if cache is None:cache=learner.inventory=TrunkInventory()
    view=copy.copy(session)
    view.life=copy.copy(session.life)
    fast=session.life._fast
    local=view.life._fast=copy.copy(fast)
    local._binding=lambda keys:cache.resolve(fast,keys)
    return view.save(path)
