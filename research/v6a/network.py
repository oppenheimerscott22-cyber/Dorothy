"""V6A/2401. Predictive representation only: no action or body-write API.

The five outcomes sent into memory at index i are observable ONLY at i+1.
The strict lower triangle is the information boundary. No operation mixes
independent rows of the batch (one synthetic life per row).
"""
from typing import NamedTuple
import math

import torch
from torch import nn


class Batch(NamedTuple):
    x: torch.Tensor          # current, numeric observation
    key: torch.Tensor        # current 16-D signed sketch, no text or label
    y: torch.Tensor          # later observations, strictly masked when read


class Scale(NamedTuple):
    mx: torch.Tensor
    sx: torch.Tensor
    my: torch.Tensor
    sy: torch.Tensor

    @classmethod
    def fit(cls, batch):
        def stats(a):
            return a.mean((0,1)), a.std((0,1),unbiased=False).clamp_min(.002)
        return cls(*stats(batch.x),*stats(batch.y))


def masks(n,device):
    arange=torch.arange(n,device=device)
    lag=arange[:,None]-arange[None,:]
    return lag.clamp_min(0).float(), lag>0


def normalize(batch, scale):
    # Clip only neural features. Scores and numerical controls are not clipped.
    return ((batch.x-scale.mx)/scale.sx).clamp(-6.,6.), (batch.y-scale.my)/scale.sy


def summarize(keys, values, temperature, decay, disrupt=False):
    """History-only attention. Learn timescales and selectivity, not names.

    All query matches use past keys only. The ablation changes only the
    *query* coordinate convention, preserving keys and their time order.
    """
    n=keys.size(1)
    lag,visible=masks(n,keys.device)
    query=keys.roll(7,dims=-1) if disrupt else keys
    sim=query@keys.transpose(1,2)
    logits=temperature[None,:,None,None]*sim[:,None] - decay[None,:,None,None]*lag
    # Finite floor avoids all -inf at t=0; mask again after softmax.
    weights=logits.masked_fill(~visible,-1.e4).softmax(-1)*visible
    trace=weights@values[:,None]
    match=(weights*sim[:,None]).sum(-1,keepdim=True)
    concentration=weights.square().sum(-1,keepdim=True)
    return torch.cat([trace,match,concentration],dim=-1).transpose(1,2).flatten(-2)


def representation(batch,scale,mode,temperature,decay,disrupt=False):
    x,y=normalize(batch,scale)
    if mode=="without_shared":
        # Remove shared hidden activations, both two-axis predictions and
        # the three social forecast features. Same realized observations.
        x=torch.cat([x[...,:12],x[...,38:39]],-1)
        prior=torch.zeros_like(y)
    else:
        prior=(batch.x[...,-5:]-scale.my)/scale.sy
        if mode=="without_hidden":
            x=torch.cat([x[...,:12],x[...,36:]],-1)
    if mode!="state_only":
        # Absolute next message size is available only in the *past*.
        volume=batch.x[...,38:39]+batch.y[...,4:5]
        values=torch.cat((y,y.square(),y-prior,volume),dim=-1).clamp(-8.,8.)
        history=summarize(batch.key,values,temperature,decay,disrupt)
        x=torch.cat([x,history],dim=-1)
    return x,prior


def fixed(device):
    return (torch.tensor([0.,0.,8.,12.],device=device),
            math.log(2.)/torch.tensor([1000.,4.,24.,2.],device=device))


def availability(reference):
    # Cold starts reproduce the reference; first conversions are gradual.
    return (torch.arange(reference.size(1),device=reference.device)/6.).clamp_max(1.)[None,:,None]


class Latent(nn.Module):
    """Shared nonlinear residual over strictly causal, per-life traces."""
    def __init__(self,mode="full"):
        super().__init__()
        if mode not in ("full","state_only","without_shared","without_hidden"):
            raise ValueError(mode)
        self.mode=mode
        columns={"without_shared":13,"without_hidden":20}.get(mode,44)
        if mode!="state_only":
            temp,decay=fixed("cpu")
            self.temperature=nn.Parameter(temp)
            self.log_decay=nn.Parameter(decay.log())
            columns+=4*(16+2)
        self.encoder=nn.Sequential(nn.Linear(columns,64),nn.SiLU(),
                                   nn.Linear(64,16),nn.Tanh())
        self.head=nn.Linear(16,5)
        nn.init.zeros_(self.head.weight)
        nn.init.zeros_(self.head.bias)

    def forward(self,batch,scale,disrupt=False):
        temp,decay=(None,None) if self.mode=="state_only" else (
            self.temperature.clamp(0.,18.), self.log_decay.exp().clamp(1.e-5,1.))
        x,prior=representation(batch,scale,self.mode,temp,decay,disrupt)
        h=self.encoder(x)
        yhat=prior+availability(x)*self.head(h)
        return yhat,h

    @torch.no_grad()
    def forecast(self,x,key,past,scale):
        """One life. For N inputs require exactly N-1 completed observations."""
        n=x.size(0)
        if (n<1 or x.shape!=(n,44) or key.shape!=(n,16) or past.shape!=(n-1,5)
                or not all(torch.isfinite(a).all() for a in (x,key,past))):
            raise ValueError("one outcome per completed transition only")
        unscored=torch.cat((past,past.new_zeros(1,5)))
        yhat,h=self(Batch(x[None],key[None],unscored[None]),scale)
        return scale.my+scale.sy*yhat[0,-1],h[0,-1]
