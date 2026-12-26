"""Dorothy V4D.3. Same tensors and parameter count as V4C.2; new objectives."""
from pathlib import Path
import os,sys,hashlib,json
os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG',':4096:8')
import numpy as np
import torch
from torch import nn
import torch.nn.functional as F
from typing import NamedTuple
ROOT=Path(__file__).resolve().parent
PRE=ROOT/'source'/'V4C2cut.npz'
BASE='3e8400914fb26b92a07030c607d515c1d973f275b0efd14e5b7683c198462c3e'
TOTAL=40189964
TASKS=('long','cue','delay')
def ok(x,msg):
    if not x:raise ValueError(msg)
def read(p):
    return json.loads(p.read_text('utf-8'))
def write(p,obj):
    with p.open('x',encoding='utf8') as f:
        json.dump(obj,f,allow_nan=False,ensure_ascii=False,indent=2,sort_keys=True)
        f.write('\n')
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for part in iter(lambda:f.read(2**20),b''):h.update(part)
    return h.hexdigest()
def save(p,arr):
    with p.open('xb') as f:np.savez(f,**arr)
def load(p):
    with np.load(p,allow_pickle=False) as f:return {k:f[k] for k in f.files}
def device(seed,cuda=True):
    torch.set_num_threads(3)
    torch.manual_seed(seed)
    torch.backends.cudnn.benchmark=False
    torch.backends.cudnn.deterministic=True
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    return torch.device('cuda' if cuda and torch.cuda.is_available() else 'cpu')
class Out(NamedTuple):
    forecast:torch.Tensor
    recall:torch.Tensor
    reaction:torch.Tensor
    w:torch.Tensor
    choices:object
    addr:torch.Tensor

class Brain(nn.Module):
    def __init__(self):
        super().__init__()
        self.rnn=nn.GRU(18,512,num_layers=2,batch_first=True)
        self.router=nn.Linear(512,8)
        self.experts=nn.ModuleList(nn.Sequential(nn.Linear(512,4608),nn.SiLU(),nn.Linear(4608,512)) for _ in range(8))
        self.norm=nn.LayerNorm(512)
        self.body=nn.Linear(512,2)
        self.probe=nn.Linear(512,2)
        ok(sum(p.numel() for p in self.parameters())==TOTAL,'architecture drift')
    def restore(self,p=PRE,signature=BASE):
        ok(p.is_file() and not p.is_symlink() and sha(p)==signature,'wrong checkpoint')
        ref=self.state_dict()
        with np.load(p,allow_pickle=False) as z,torch.no_grad():
            ok(set(z.files)==set(ref),'checkpoint keys')
            for k,v in ref.items():
                x=z[k]
                ok(x.shape==tuple(v.shape) and x.dtype==np.float32 and np.isfinite(x).all(),'bad weight')
                v.copy_(torch.from_numpy(x))
        return self
    def encode(self,inputs,state=None):
        return self.rnn(inputs,state)
    def head(self,h):
        z=self.norm(h)
        return self.body(z),self.probe(z),z
    def set_geometry(self,arr):
        # Training-only centering/three principal axes per numerical input format;
        # not per person. No fitting at inference.
        for name in ('means','axes','basis'):
            v=torch.as_tensor(arr[name],device=self.body.weight.device,dtype=torch.float32)
            if name in self._buffers:setattr(self,name,v)
            else:self.register_buffer(name,v,persistent=False)
    def gate(self,h,mode,offset=None):
        addr=(h-self.means[mode])@self.axes[mode]
        logits=self.router(addr@self.basis)
        if offset is not None:logits=logits+offset
        vals,ids=logits.topk(2,1)
        w=vals.softmax(1)
        mask=w[:,0]<.65
        w=w*torch.stack((torch.ones_like(mask),mask),1)
        w=w/w.sum(1,keepdim=True)
        return torch.zeros_like(logits).scatter(1,ids,w),addr
    def predict(self,h,mode,offset=None,audit=False):
        w,addr=self.gate(h,mode,offset)
        mix=torch.zeros_like(h)
        choices=None
        if audit:
            full=torch.stack([m(h) for m in self.experts],1)
            # LayerNorm is nonlinear: each counterfactual takes the full readout.
            choices=self.head(h[:,None,:]+full)[0]
            mix=(full*w[:,:,None]).sum(1)
        else:
            for i,module in enumerate(self.experts):
                rows=torch.where(w[:,i]>0)[0]
                if len(rows):
                    mix.index_add_(0,rows,module(h[rows])*w[rows,i,None])
        return Out(*self.head(h+mix),w,choices,addr)
    def recombine(self,h,full,w):
        return self.head(h+(full*w[:,:,None]).sum(1))[0]

def sensor(mode,body,events,units):
    # Body is read-only; no identity, order, arm or model assignment fields.
    n,t,_=events.shape
    ok(body.shape==(n,12) and events.shape==(n,t,2),'sensor dimensions')
    u=events.new_zeros(n,t,18)
    u[:,:,:12]=.06*(body[:,None,:]-.5)
    u[:,:,12+2*mode:14+2*mode]=events/(units if mode!=2 else 1.)
    return u

class Episode(NamedTuple):
    seq: torch.Tensor
    target: torch.Tensor
    memory: torch.Tensor
    units: torch.Tensor
def build(mode,arr,dev,units=None):
    body,events,truth=[torch.as_tensor(a,device=dev,dtype=torch.float32) for a in arr]
    if units is None:units=truth.reshape(-1,2).square().mean(0).sqrt().clamp_min(.001)
    else:units=torch.as_tensor(units,dtype=torch.float32,device=dev)
    obs=sensor(mode,body,events,units)
    if mode==0:
        # At time t the target is t+1. Rehearsal only uses already observed data.
        e=events/units
        recall=e.cumsum(1)/torch.arange(1,e.size(1)+1,device=dev)[None,:,None]
        return Episode(obs[:,:-1].contiguous(),e[:,1:],recall[:,:-1],units)
    recall=obs[:,:,12+2*mode:14+2*mode].mean(1)
    return Episode(obs,truth/units,recall,units)
def parse(mode,d,swap=None):
    if mode==0:
        ev=d['events'].reshape(-1,160,2)
        return d['body'].reshape(-1,12),ev,ev
    if mode==1:
        x,c,v,y=d['x'],d['cue'],d['outcome'],d['y']
    else:
        x,c=d['snapshot'],d['station']
        v=np.eye(2,dtype=np.float32)[d['event'][:,:,:-1]]
        y=d['next_energy_load']-x[:,:,[1,3]]
    mask=c[:,:,:-1]==c[:,:,-1:]
    if swap is not None:
        v2=np.where((mask==(swap=='relevant'))[:,:,:,None],v[:,::-1],v)
        ok(np.any(v2!=v),'dummy intervention')
        v=v2
    ok(mask.sum(-1).min()==mask.sum(-1).max(),'length')
    return x.reshape(-1,12),v[mask].reshape(2*len(x),-1,2),y.reshape(-1,2)
def data(split,dev,units=None):
    ok(split in ('train','valid'),'holdout sealed')
    idx=read(ROOT/'inputs.json')
    def get(name):
        p=ROOT/name
        ok(sha(p)==idx[name],'data drift')
        return load(p)
    db=[get('longdata/'+split+'.npz'),get('source/'+split+'.npz'),
        {**get('source/'+split+'_inputs.npz'),**get('source/'+split+'_targets.npz')}]
    return [build(i,parse(i,arr),dev,None if units is None else units[i]) for i,arr in enumerate(db)]
def collect(net,block,mode,ix):
    r=net.encode(block.seq[ix])[0]
    return r if mode==0 else r[:,-1]
def taskloss(out,y,mem):
    pred,rec=out[:2]
    return F.mse_loss(pred,y)+.18*F.mse_loss(rec,mem)
