"""Model average over an intact timeline and possible changes in a single
voluntary action's later measured consequences. Newest first. No text, class,
label, desired act, relation weight or external approval reaches this read.
"""
import math
import numpy as np
SENSITIVITY=2.5

def estimate(newest):
    x=np.asarray(newest,'d')
    n=len(x)
    if n<2 or x.shape!=(n,4) or not np.isfinite(x).all():raise ValueError('invalid action outcomes')
    global_mean=x.mean(0)
    inertia=float(np.square(x-global_mean).sum())
    baseline=(global_mean,inertia/(n*(n-1)),float(n),0.)
    if n<7 or inertia<=1.e-12:return baseline
    # Every possible boundary keeps at least three observations on each side.
    keep=np.arange(3,n-2)
    fresh=x.cumsum(0)[keep-1]/keep[:,None]
    within=np.maximum(0.,np.square(x).sum(1).cumsum()[keep-1]-keep*np.square(fresh).sum(1))
    # Fraction of multichannel variance explained by ONE cut. A complexity
    # penalty and averaging over all eligible cuts prevent automatic recency.
    between=np.square(fresh-global_mean).sum(1)*keep*n/(n-keep)
    frac=np.clip(between/inertia,0.,1.-1.e-10)
    logwt=-.5*SENSITIVITY*(n-2)*np.log1p(-frac)-math.log(n*len(keep))-math.log(4.)
    logits=np.concatenate(([0.],logwt))
    w=np.exp(logits-logits.max());w/=w.sum()
    centers=np.vstack([global_mean,fresh])
    count=np.concatenate(([n],keep))
    estimate=w@centers
    # Disagreement between possible boundaries is uncertainty, not evidence.
    within_mean=np.concatenate(([inertia],within))/(count*(count-1))
    uncertainty=float(w@(within_mean+np.square(centers-estimate).sum(1)))
    support=1./float(w@(1./count))
    return estimate,uncertainty,support,float(w[1:].sum())
