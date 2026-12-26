"""Contact-local associative read. No dictionary, language services or valence.

An example contains earlier raw speech, the contemporaneous four-channel
forecast, and the *next* observed outcome for the same source. The read
relearns a finite episodic kernel from those data, so hidden/cancelled examples
can be dropped without having to roll a persistent parameter table backwards.
No reaction, action name, descriptive caption or direction is prescribed.
"""
from __future__ import annotations
import numpy as np
from episodes import grams

WINDOW=96
WARM=10
MINIMUM=30
LOW=np.array([0.,0.,0.,-1.])

def _tokens(text):
    if not isinstance(text,str) or not text.strip() or len(text)>4000:
        raise ValueError('invalid speech')
    sample=text if len(text)<=240 else text[:120]+' '+text[-120:]
    return grams(sample)

def _kernel(texts):
    # Exact sparse inner products. No cross-document IDF or feature selection:
    # the prefix of this matrix is unchanged when new words arrive.
    # A first mention carries no experience. Suppress unique details which
    # would otherwise bury a short repeated motif in a longer new context.
    # Weights are derived at each prefix, never retrospectively reapplied.
    from math import log
    counts={}
    positions={}
    ix=[];jx=[];vv=[]
    for i,text in enumerate(texts):
        for z in sorted(_tokens(text)):
            if z in counts:
                jx.append(positions.setdefault(z,len(positions)))
                ix.append(i)
                vv.append(log((i+1.)/(counts[z]+.55)))
            counts[z]=counts.get(z,0)+1
    X=np.zeros((len(texts),len(positions)))
    if ix:
        X[ix,jx]=np.sqrt(vv)
        X/=np.maximum(1.e-9,np.linalg.norm(X,axis=1,keepdims=True))
    return X@X.T

def _forecast(K,Y):
    """All prefix-only ridge regressions in one lower-triangular solve.
    W[i] uses only earlier features and the new query, never outcome i.
    Treating each output as an unknown offset avoids a default sign.
    """
    n=len(K)
    L=np.linalg.cholesky(K+np.eye(n)*.135)
    inv=np.zeros_like(L)
    for i in range(n):
        inv[i,i]=1./L[i,i]
        inv[i,:i]=-(L[i,:i]@inv[:i,:i])*inv[i,i]
    W=np.tril(-inv/np.diag(inv)[:,None],k=-1)
    mass=W.sum(1,keepdims=True)
    W=W/np.maximum(.6,mass)
    return np.clip(W[:,:-1]@Y,LOW,1.)

def estimate(examples,text,baseline):
    """Chronological [(receipt_id, speech, baseline, observed), ...].
    This is a read only; the returned coefficients are bounded mixing weights,
    not probabilities of feelings or evaluations of people.
    """
    b=np.asarray(baseline,'d')
    if b.shape!=(4,) or not ((b>=LOW)&(b<=1.)).all():raise ValueError('invalid prior')
    samples=examples[-WINDOW:]
    n=len(samples)
    out=dict(count=n,minimum=MINIMUM,weights=[0.]*4,prediction=b.tolist(),holdout=0,support=0)
    if n<MINIMUM:return out
    ids,words,prior,targets=zip(*samples)
    if not all(type(k) is int and k>0 and (i==0 or k>ids[i-1]) for i,k in enumerate(ids)):
        raise ValueError('receipt order')
    Y=np.asarray(targets,'d')
    B=np.asarray(prior,'d')
    if any(x.shape!=(n,4) or not ((x>=LOW)&(x<=1.)).all() for x in (Y,B)):
        raise ValueError('invalid observation')
    gram=_kernel((*words,text))
    close=gram[-1,:-1]
    support=int(np.count_nonzero(close>=.12))
    out['support']=support
    if support<3 or close.max()-close.min()<.08:return out
    time=np.arange(n+1)
    distance=np.abs(time[:,None]-time)
    decay=np.exp2(-distance/42.)
    proposed=_forecast((.7+gram)*decay,Y)
    # A clock and an intercept can be useful, but that is not language
    # evidence. Defeat both a time-only predictor and the live controller.
    clock=_forecast(.7*decay,Y)
    idx=np.arange(max(WARM,n-32),n)
    candidate=np.square(proposed[:-1]-Y)
    old=np.square(B-Y)
    null=np.square(clock[:-1]-Y)
    def advantage(t):
        base=np.minimum(old[t].mean(0),null[t].mean(0))
        return (base-candidate[t].mean(0))/(base+.0005)
    early,late=np.array_split(idx,2)
    gain=advantage(idx)
    # A strong new contradiction immediately pauses a once reliable cue.
    # This is not a negative reward; old episodes are not overwritten.
    pause=(candidate[-1]>old[-1]*1.8+.015)&(candidate[-1]>null[-1]+.01)
    safe=((advantage(early)>.03)&(advantage(late)>.03)&(gain>.12)&
          (advantage(idx[-5:])>-.15)&~pause)
    mix=np.where(safe,np.clip(gain,0.,.80),0.)
    pred=np.clip(b+mix*(proposed[-1]-b),LOW,1.)
    out.update(holdout=len(idx),weights=mix.tolist(),prediction=pred.tolist(),
               contrast=gain.tolist(),candidate=proposed[-1].tolist())
    return out
