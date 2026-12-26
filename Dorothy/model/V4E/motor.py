"""Self-supervised inverse controller. No action values or fixed desirability axis.
Learn to recover *which of my actions occurred* from what I actually experienced.
During recall a predicted sensory change activates that learned motor association.
Effects of unchosen alternatives and offered ratings are never inputs.
"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import PLAN, ok, np

P = PLAN['motor']
LIMIT = P['capacity_per_action']
MAX_ACTIONS = 16
MAX_VISITS = 1 << 48

def normalize(logits):
    shifted = logits-logits.max(-1,keepdims=True)
    values = np.exp(shifted)
    return values/values.sum(-1,keepdims=True)

def draw(prob,u):
    """One independent uniform per row. Supports coupled counterfactual trials."""
    prob,u = np.asarray(prob),np.asarray(u)
    ok(prob.ndim==2 and u.shape==(len(prob),) and np.all((u>=0)&(u<1)) and
       np.all(prob>=0) and np.allclose(prob.sum(1),1,rtol=0,atol=1.e-9),'invalid draw')
    return (u[:,None] >= np.cumsum(prob,axis=1)[:,:-1]).sum(1)

def blank(n,k):
    ok(n>=1 and 1<=k<=MAX_ACTIONS, 'empty or oversized options')
    return np.zeros((n,k,LIMIT,2),np.float64),np.zeros((n,k),np.int64)

def record(table,chosen,effect):
    """Commit one observed delta per lifetime into a bounded per-action ring."""
    x,c = table
    i = np.arange(len(c))
    a = np.asarray(chosen)
    e = np.asarray(effect,np.float64)
    ok(a.dtype.kind in 'iu' and a.shape==i.shape and ((0<=a)&(a<c.shape[1])).all()
       and e.shape==(len(c),2) and (np.abs(e)<=1.).all() and (c[i,a]<MAX_VISITS).all(),
       'invalid action or observed effect')
    x[i,a,c[i,a]%LIMIT] = e
    c[i,a] += 1

def inverse(table):
    """Balanced ridge-regularized multinomial model, no intercept.
    Each available action carries equal total mass, regardless of exposure count.
    Refit on recent self-produced data; initializing all columns at zero preserves
    permutation symmetry. The identity targets are the actions already taken.
    """
    x,c = table
    n,k = c.shape
    ok(c.dtype.kind in 'iu' and (c>=0).all() and 1<=k<=MAX_ACTIONS and x.shape==(n,k,LIMIT,2)
       and (np.abs(x)<=1.).all(), 'bad motor memory')
    count = np.minimum(c,LIMIT)
    ready = (count>=P['minimum_per_action']).all(1)
    if not ready.any() or k==1:
        return np.zeros((n,2,k)), np.ones(n)
    mask = np.arange(LIMIT) < count[...,None]
    weight = mask/(k*np.maximum(count[...,None],1))
    # Isotropic rescaling, no preference for either sign or physiological channel.
    scale = np.sqrt(np.maximum((weight[...,None]*x*x).sum((1,2,3)),1.e-12))
    inp = (x/scale[:,None,None,None]).reshape(n,-1,2)
    weighted = (x*(weight/scale[:,None,None])[...,None])
    target = weighted.sum(2).transpose(0,2,1)
    weighted = weighted.reshape(n,-1,2).transpose(0,2,1)
    coef = np.zeros((n,2,k))
    for _ in range(P['inverse_steps']):
        if k==2:
            diff = (inp@(coef[:,:,0:1]-coef[:,:,1:2]))[:,:,0]
            p = .5*(1.+np.tanh(.5*diff))
            first = (weighted @ p[...,None])-target[:,:,:1]
            grad = np.concatenate((first,-first),-1)
        else:
            grad = (weighted@normalize(inp@coef))-target
        coef -= P['inverse_lr']*(grad+P['ridge']*coef)
    coef[~ready] = 0.
    # Numerical ties are not preferences.
    coef[np.abs(coef)<1.e-13] = 0.
    return coef,scale

def policy(decoder,expected,variance):
    coef,scale = decoder
    z = np.asarray(expected,np.float64)
    v = np.asarray(variance,np.float64)
    ok(z.shape==(len(coef),2) and v.shape==(len(coef),) and (v>=0).all() and
       np.isfinite(v).all() and np.isfinite(z).all(), 'invalid forecast')
    # A noisy predicted return weakens reactivation. No maximizing of energy,
    # minimizing load, seeking approval or associating a motor ID with a goal.
    gain = 1./np.sqrt(scale*scale+2*v)
    return normalize((z[:,None,:]@coef)[:,0]*gain[:,None])
