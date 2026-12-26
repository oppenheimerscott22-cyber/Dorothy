"""Shared machinery for the numerical seven-layer branch. No robot application import."""
from pathlib import Path
import sys, os, json
HOME = Path(__file__).resolve().parent
V4E = HOME.parent/'V4E'
sys.path[:0] = [str(HOME),str(V4E)]
from common import (torch,np,ok,load,save,read,write,sha,check_data,state_arrays,
                    set_arrays,BLOCK,SEEDS,CAP,sensor,reliability,temporal,digest)
from v4e import Bundle
DATA = HOME/'samples'
SCHEDULE = read(HOME/'schedule.json')

PLAN = read(HOME/'plan.json')
FITS = HOME/'runs'
NN = torch.nn
ok(SEEDS==PLAN['base_seeds'],'V4E version mismatch')
def fingerprint(names):
    return {str(k):sha(HOME/k) for k in names}
def check_files(files):
    for k,v in files.items(): ok(sha(HOME/k)==v,'drift: '+k)

def cohort(name,root=DATA):
    ok(name in ('fit','valid','align','held','transfer','pilot'),'unrecognized cohort')
    spec = SCHEDULE[name]
    path = Path(root)/(name+'.npz')
    r = read(path.with_suffix('.json'))
    ok(r['split']==name and r['computation']==spec and r['violations']==0 and
       r['capture']==sha(HOME/'capture.py') and r['schedule']==sha(HOME/'schedule.json')
       and r['checksum']==sha(path),'cohort mismatch')
    data = load(path)
    n,t = spec['pairs']*2,spec['days']*4
    ok(set(data)=={'x','post','cue','action'},'extra data field')
    for k,full in [('x',12),('post',2),('cue',0),('action',0)]:
        x = data[k]
        ok(x.shape==((n,t,full) if full else (n,t)) and x.dtype==(np.float32 if full else np.int8)
           and ((x>=0.)&(x<=1.)).all(),'invalid observations')
    for k in ('cue','action'):
        v = data[k]
        ok(np.array_equal(v[::2],v[1::2]) and (v.sum(1)*2==t).all(),'mismatched exogenous schedule')
    ok(r['counts']['delivered']==n*t and r['counts']['nights']==n*t//4,'incomplete capture')
    return data

def outcomes(d):
    # A post is measured only after the delivery. The outside change is unavailable
    # until the following encounter. No manufactured target at the final event.
    return d['x'][:,1:,[1,3]] - d['post'][:,:-1]

def fit_normalization(d):
    x = d['x'][:,:-1].astype('d')
    y = outcomes(d).astype('d')
    return dict(center=x.mean((0,1)).tolist(), spread=np.maximum(x.std((0,1)),.01).tolist(),
                unit=np.maximum(y.std((0,1)),.005).tolist())

def features(x,prior,seen,norm):
    """One available snapshot + already observed change only, no cue/action ID."""
    centered = (x-np.asarray(norm['center']))/np.asarray(norm['spread'])
    delta = prior/np.asarray(norm['unit'])
    a = np.concatenate((np.clip(centered,-5.,5.),np.clip(delta,-5.,5.),
                        np.asarray(seen)[...,None]),-1)
    ok(a.shape==(*x.shape[:-1],15) and np.isfinite(a).all(),'feature dimensions')
    return a.astype('f')

def causal_inputs(d,norm):
    x = d['x']
    previous = np.zeros_like(x[:,:,:2])
    previous[:,1:] = outcomes(d)
    known = np.ones(x.shape[:2],'f')
    known[:,0] = 0.
    return features(x,previous,known,norm)

def linear_design(a):
    # Include the previous observation and nonlinear sensor terms in the benchmark.
    x = a.astype('d')
    return np.concatenate([x,x[...,:14]**2,np.ones_like(x[...,:1])],-1)

def ridge(train,valid,norm):
    def matrix(d):
        x = linear_design(causal_inputs(d,norm)[:,:-1])
        y = outcomes(d)/np.asarray(norm['unit'])
        return x.reshape(-1,x.shape[-1]), y.reshape(-1,2)
    tr,y = matrix(train)
    va,z = matrix(valid)
    weights = []
    for lam in PLAN['train']['baseline_lambda']:
        reg = np.eye(tr.shape[1])*lam
        reg[-1,-1] = 0.
        w = np.linalg.solve(tr.T@tr+reg,tr.T@y)
        weights.append((float(np.mean((va@w-z)**2)),lam,w))
    loss,penalty,W = min(weights,key=lambda x:x[0])
    return dict(matrix=W.tolist(),penalty=penalty,valid=loss,
                curve=[(s,l) for s,l,_ in weights])

def benchmark(a,cfg):
    return linear_design(a)@np.asarray(cfg['matrix'])

class Forecast(NN.Module):
    """One full 40M shared trunk, plus a learned sparse gate and a 2D readout.
    Modes 0..2 of V4D.3 remain addressable. Seven-layer observations use their
    own gate; they do not overload any existing contextual address.
    """
    def __init__(self,backbone):
        super().__init__()
        self.trunk = backbone
        self.gate = NN.Linear(512,8)
        self.readout = NN.Linear(512,2)
        NN.init.normal_(self.readout.weight,mean=0.,std=.002)
        NN.init.zeros_(self.readout.bias)

    def encode(self,observed,prior=None):
        ok(observed.size(-1)==15,'expected availability-masked sensor input')
        sensor = torch.cat((.20*observed[...,:12],observed[...,12:14],
                            .20*observed[...,14:],torch.zeros_like(observed[...,:3])),-1)
        return self.trunk.encode(sensor,prior)

    @torch.no_grad()
    def initialize(self,train,seed):
        # Balanced stochastic prototypes from training episodes, not role assignments.
        # Only the initialization is geometric. Error-based responsibilities follow.
        dev = self.gate.weight.device
        z = self.encode(train)[0].reshape(-1,512)
        m = z.mean(0)
        val,basis = torch.linalg.eigh((z-m).T@(z-m)/len(z))
        basis = basis[:,-4:]/val[-4:].clamp_min(1.e-6).sqrt()
        coord = (z-m)@basis
        g = torch.Generator(device=dev).manual_seed(seed+37)
        centers = coord[torch.randperm(len(coord),generator=g,device=dev)[:8]]
        for _ in range(24):
            w = (-(coord[:,None]-centers).square().sum(2)/.55).softmax(1)
            centers = (w.T@coord)/w.sum(0)[:,None].clamp_min(1.e-5)
        weight = 2.*centers@basis.T/1.15
        self.gate.weight.copy_(weight)
        self.gate.bias.copy_(-centers.square().sum(1)/1.15-weight@m)

    def route(self,h):
        logits = self.gate(h)
        vals,idx = logits.topk(2,-1)
        alpha = vals.softmax(-1)
        double = alpha[:,0]<.65
        keep = torch.stack((torch.ones_like(double),double),1)
        alpha = alpha*keep
        alpha = alpha/alpha.sum(1,keepdim=True)
        weights = torch.zeros_like(logits).scatter(1,idx,alpha)
        return logits,weights

    def read(self,h,audit=False,only_weights=None):
        # No computation on an unchosen expert during final online prediction.
        logits,weights = self.route(h)
        if only_weights is not None: weights=only_weights
        if audit:
            all8 = torch.stack([self.readout(self.trunk.norm(h+module(h)))
                                for module in self.trunk.experts],1)
            mean = (weights[...,None]*all8).sum(1)
            return mean,weights,logits,all8
        reaction = torch.zeros_like(h)
        for i,module in enumerate(self.trunk.experts):
            ix = torch.where(weights[:,i]>0)[0]
            if len(ix):
                z = self.trunk.norm(h[ix]+module(h[ix]))
                reaction.index_add_(0,ix,z*weights[ix,i,None])
        return self.readout(reaction),weights,logits,None

    def forward(self,a,prior=None):
        h,state = self.encode(a,prior)
        p,w,_,_ = self.read(h.reshape(-1,512))
        return p.reshape(*a.shape[:-1],2),state,w.reshape(*a.shape[:-1],8)

def get_model(seed,root=FITS,cuda=False):
    d = Path(root)/str(seed)
    cfg = read(d/'fit.json')
    check_files(cfg['source'])
    ok(seed==cfg['seed'] and sha(d/'full.npz')==cfg['weights'],'model drift')
    original = Bundle(seed,cuda)
    ok(original.fit['head']==cfg['memory'] and sha(V4E/'runs'/'locked.json')==cfg['predecessor'],
       'unrelated consolidation head')
    # The new checkpoint is applied to this fresh in-memory copy only. Source
    # V4E weights on disk and other individuals never get trained in place.
    model = Forecast(original.net).to(original.dev)
    set_arrays(model,load(d/'full.npz'))
    model.eval().requires_grad_(False)
    ok(model.trunk is original.net,'must share the adapted neural trunk')
    return model,original,cfg
