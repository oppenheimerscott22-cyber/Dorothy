"""2402. Pure numeric forecast proposals and a separately trained causal router.

For a stream of T left-hand observations, future measurements occupy rows
0..T-1. A forecast at t may only use these measurements at rows < t.
No weights are shared between the predictor and its reliability estimator.
"""
import math
from typing import NamedTuple

import torch
from torch import nn

from network import Batch, Scale, masks, normalize


class Offers(NamedTuple):
    prediction: torch.Tensor  # [lives, steps, axes, paths]
    ready: torch.Tensor       # [lives, steps, paths]


class Decision(NamedTuple):
    offers: Offers
    evidence: torch.Tensor
    similarity: torch.Tensor


def read_past(batch,scale,temperatures=(1.5,28.)):
    """Two bounded, content-addressed traces with no hand-assigned sign."""
    x,key,actual=batch
    n=key.size(1)
    lag,earlier=masks(n,key.device)
    sim=key@key.transpose(1,2)
    eligible=(sim>=.60) & earlier
    coeff=key.new_tensor(temperatures).reciprocal()*math.log(2.)
    score=12.*sim[:,None]-lag*coeff[:,None,None]
    weight=score.masked_fill(~eligible[:,None],-1.e4).softmax(-1)*eligible[:,None]
    y=(actual-scale.my)/scale.sy
    next_size=(actual[...,4:5]+x[...,38:39]-scale.mx[38])/scale.sx[38]
    values=torch.cat([y[...,:4],next_size],dim=-1).clamp(-5.,5.)
    mean=weight@values[:,None]
    var=(weight@values[:,None].square()-mean.square()).clamp_min(0.)
    details=torch.stack([weight.square().sum(-1),(weight*sim[:,None]).sum(-1)],-1)
    trace=torch.cat([mean,var,details],dim=-1).transpose(1,2)
    return trace,eligible.sum(-1)


class Predictions(nn.Module):
    """State-only and short/long retrieval readouts. Unknown matches stay closed."""
    def __init__(self):
        super().__init__()
        self.state=nn.Sequential(nn.Linear(13,40),nn.SiLU(),nn.Linear(40,16),nn.Tanh())
        self.raw=nn.Linear(16,5)
        self.combine=nn.Sequential(nn.Linear(16+12,40),nn.SiLU(),nn.Linear(40,16),nn.Tanh())
        self.reader=nn.Linear(16,5)

    def forward(self,batch,scale):
        x=normalize(batch,scale)[0]
        trace,support=read_past(batch,scale)
        h=self.state(torch.cat([x[...,:12],x[...,38:39]],dim=-1))
        base=self.raw(h)
        states=self.combine(torch.cat([h.unsqueeze(2).expand(-1,-1,2,-1),trace],dim=-1))
        context=base.unsqueeze(-1)+self.reader(states).transpose(-1,-2)
        prior=(batch.x[...,-5:]-scale.my)/scale.sy
        options=torch.cat([base.unsqueeze(-1),context,prior.unsqueeze(-1)],dim=-1)
        ready=torch.stack([support>=0,support>=2,support>=2,support>=0],dim=-1)
        # Unavailable retrieval arms are recorded as the state comparator.
        # Their unvalidated values must not enter the reliability summaries.
        return Offers(torch.where(ready.unsqueeze(-2),options,base.unsqueeze(-1)),ready)


def rolling(values,periods):
    """Normalized exponential summaries of *completed* forecast discrepancies."""
    b,n=values.shape[:2]
    lag,valid=masks(n,values.device)
    rate=math.log(2.)/values.new_tensor(periods)
    w=(-rate[:,None,None]*lag).masked_fill(~valid,-1.e4).softmax(-1)*valid
    out=w[None]@values.flatten(2)[:,None]
    return out.transpose(1,2).reshape(b,n,len(periods),*values.shape[2:])


def context(offers,batch,scale,paths=4):
    # This reads no target in a current decision. All loss information is
    # delayed by one or more steps. Keep phase markers out of the model.
    p=offers.prediction[...,:paths]
    ready=offers.ready[...,:paths]
    y=(batch.y-scale.my)/scale.sy
    loss=(p-y.unsqueeze(-1)).square().clamp_max(9.)
    delta=(loss[...,:1]-loss[...,1:]).clamp(-4.,4.)
    m=rolling(torch.cat([delta,delta.square()],-1),(1.,4.,18.))
    mean,squares=m.chunk(2,dim=-1)
    # A cold stream has exactly zero variance. Keep its derivative
    # finite even in a gradient-based causality audit (0 * inf -> NaN).
    var=((squares-mean.square()).clamp_min(0.)+1.e-8).sqrt()-1.e-4
    # Reliability evidence is sign-free with respect to the outcomes:
    # the only sign denotes improvement over the state-only prediction.
    pooled=mean.mean(dim=3,keepdim=True).expand_as(mean)
    evidence=torch.cat([mean,var,pooled],-1).transpose(2,3).flatten(3)
    gap=(p[...,1:]-p[...,:1]).abs().clamp_max(4.)
    same=(p[...,1:2]-p[...,2:3]).abs().clamp_max(4.)
    strength=ready[...,1:2].unsqueeze(-2).expand_as(same).to(p.dtype)
    return Decision(Offers(p,ready),evidence,torch.cat([gap,same,strength],-1))


def choose(p,ready,logits):
    # Only the original forecast or the current-state control is
    # available if an association is unmeasured.
    age=torch.arange(p.size(1),device=p.device)[None,:,None]
    slots=torch.arange(p.size(-1),device=p.device)
    cold=3 if p.size(-1)==4 else 0
    opening=torch.where(age==0,slots==cold,slots==0)
    available=torch.where(age>=4,ready,opening)
    alpha=logits.masked_fill(~available.unsqueeze(-2),-1.e4).softmax(-1)
    return (p*alpha).sum(-1),alpha


class Router(nn.Module):
    """Score forecast reliability, not what a person should feel or choose."""
    def __init__(self,mode="gate"):
        super().__init__()
        if mode not in ("gate","no_loss","no_prior"):
            raise ValueError(mode)
        self.mode=mode
        paths=3 if mode=="no_prior" else 4
        width=paths+1+(0 if mode=="no_loss" else (paths-1)*9)
        self.map=nn.Sequential(nn.Linear(width,24),nn.SiLU(),nn.Linear(24,paths))

    def forward(self,decision):
        offers,evidence,agreement=decision
        p,ready=offers
        inputs=agreement if self.mode=="no_loss" else torch.cat((evidence,agreement),-1)
        logits=self.map(inputs)
        return choose(p,ready,logits)


def exponential(offers,truth,half_life,sharpness):
    loss=(offers.prediction-truth.unsqueeze(-1)).square().clamp_max(9.)
    past=rolling(loss,(half_life,))[:,:,0]
    return choose(*offers,-sharpness*past)[0]


def diagonal_probe(model,router,batch,scale):
    with torch.no_grad():
        paths=3 if router.mode=="no_prior" else 4
        return router(context(model(batch,scale),batch,scale,paths))


@torch.no_grad()
def predict(model,router,scale,x,key,completed):
    """Single-stream research interface. The last result must still be missing."""
    n=len(x)
    if (not 1<=n<=112 or x.shape!=(n,44) or key.shape!=(n,16) or completed.shape!=(n-1,5)
            or not all(torch.isfinite(z).all() for z in (x,key,completed))):
        raise ValueError("exactly one missing terminal consequence required")
    y=torch.cat([completed,completed.new_zeros((1,5))])
    p,a=diagonal_probe(model,router,Batch(x[None],key[None],y[None]),scale)
    return scale.my+scale.sy*p[0,-1],a[0,-1]
