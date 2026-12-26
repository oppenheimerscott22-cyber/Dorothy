"""A learned, sign/axis-neutral, bounded persistent store for each anonymous cue.
Inputs: D3's post-observation neural forecasts in physical units, never targets.
Every eight committed forecasts a symmetric write network compresses the block.
The same parameters implement vectorized training and single-lifetime streaming.
"""
from pathlib import Path
import math, sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import BLOCK, UNIT, torch, ok
nn = torch.nn
BANKS = 5

def power(x):
    return x.square().sum(-1)

class Consolidator(nn.Module):
    def __init__(self):
        super().__init__()
        # Only initial time scales; no names, actions, identities or positive directions.
        init = torch.tensor([1.,4.,16.,64.,256.])
        self.time = nn.Parameter(torch.logit(torch.exp(-math.log(2.)/init)))
        self.writer = nn.Sequential(nn.Linear(5,24),nn.SiLU(),nn.Linear(24,BANKS))
        self.reader = nn.Sequential(nn.Linear(BANKS*5+1,40),nn.SiLU(),
                                    nn.Linear(40,24),nn.SiLU(),nn.Linear(24,BANKS+3))
        self.register_buffer('empty_variance',torch.tensor(1.))
    def retention(self):
        return self.time.sigmoid()
    def initial(self,*shape):
        return self.time.new_zeros(*shape,BANKS,4)
    def record(self,forecast):
        # (..., G, 2) -> (..., K, 4): vector numerator, 2nd moment, evidence mass
        x = forecast/UNIT
        mean = x.mean(-2)
        var = power(x-mean.unsqueeze(-2)).mean(-1)
        last = x[...,-1,:]
        diff = power(x[...,1:,:]-x[...,:-1,:]).mean(-1)
        features = torch.stack((power(mean),var,power(last),power(last-mean),diff),-1)
        gate = self.writer(torch.log1p(features)).sigmoid()
        value = torch.cat((mean,power(mean).unsqueeze(-1),torch.ones_like(mean[...,:1])),-1)
        return gate.unsqueeze(-1)*value.unsqueeze(-2)
    def step(self,state,block):
        ok(block.shape[-2:]==(BLOCK,2),'complete block required')
        return state*self.retention().view(BANKS,1) + self.record(block)
    def scan(self,observations):
        # Closed-form prefix sum; exact same recurrence as step, apart from fp rounding.
        n,t,g,d = observations.shape
        ok(g==BLOCK and d==2 and t>0,'sequence shape')
        value = self.record(observations)
        j = torch.arange(t,device=value.device)
        lag = j[:,None]-j[None,:]
        kernel = self.retention()[:,None,None].pow(lag.clamp_min(0))*(lag>=0)
        return torch.einsum('kij,bjkd->bikd',kernel,value)
    def decode(self,state,immediate):
        # Output mean of a future return and estimated per-coordinate variance.
        fast = immediate/UNIT
        mass = state[...,3]
        avg = state[...,:2] / mass.clamp_min(1.e-8).unsqueeze(-1)
        var = (state[...,2]/mass.clamp_min(1.e-8)-power(avg)).clamp_min(0.)
        feats = torch.cat((power(fast).unsqueeze(-1), power(avg),var,mass,
                           power(avg-fast.unsqueeze(-2)), power(avg-avg.mean(-2,keepdim=True))),-1)
        out = self.reader(torch.log1p(feats))
        weights = out[...,:-1].softmax(-1)
        candidates = torch.cat((torch.zeros_like(fast).unsqueeze(-2),fast.unsqueeze(-2),avg),-2)
        mu = (candidates*weights.unsqueeze(-1)).sum(-2)
        v = torch.nn.functional.softplus(out[...,-1]) + 1.e-4
        empty = mass.sum(-1)==0
        return (torch.where(empty.unsqueeze(-1),immediate,mu*UNIT),
                torch.where(empty,self.empty_variance,v)*(UNIT**2),weights)
    def forward(self,observations):
        return self.decode(self.scan(observations),observations[:,:,-1])
    def half_lives(self):
        return (math.log(.5)/self.retention().detach().double().log()*BLOCK).cpu().tolist()
