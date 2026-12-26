"""V4G: shared F trunk + V4E personal slow memory + calibrated path selection.
Only the stream of pre/post measurements and anonymous cue addresses is used.
"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from phys import (torch,np,NN,BLOCK,CAP,ok,sensor,reliability,temporal,
                  causal_inputs,benchmark,outcomes)
from memory import BANKS
from common import UNIT

K = 5
WIDTH = 15+K*2+K+3+K

class Mixer(NN.Module):
    def __init__(self):
        super().__init__()
        self.layers = NN.Sequential(NN.Linear(WIDTH,32),NN.SiLU(),NN.Linear(32,16),
                                    NN.SiLU(),NN.Linear(16,K+2))
    def forward(self,available,candidates,context,credit):
        spread = (candidates-candidates.mean(-2,keepdim=True)).square().mean(-1)
        inp = torch.cat((available,candidates.flatten(-2),spread.log1p(),context,credit),-1)
        logits = self.layers(inp)
        w = logits[...,:K].softmax(-1)
        var = NN.functional.softplus(logits[...,K:])+1.e-4
        return (w[...,None]*candidates).sum(-2),var,w

def update_credit(old,previous,measured,valid):
    """Prediction reliability, not a reward or assigned positive direction."""
    err = np.log1p(((previous-measured[...,None,:])**2).mean(-1))
    return np.where(np.asarray(valid)[...,None],.8*old+.2*err,old).astype('f')

def measured_history(x,pred):
    n,t,_ = x.shape
    result = np.zeros((n,t,K),'f')
    for j in range(1,t):
        result[:,j] = update_credit(result[:,j-1],pred[:,j-1],x[:,j,12:14],x[:,j,14]>0.)
    return result

def scales(bundle,norm):
    old = np.asarray(bundle.cfg['units'][0],np.float32)
    new = np.asarray(norm['unit'],np.float32)
    return old,new

def context_numbers(count,blocks,var):
    return np.stack((np.log1p(count),np.log1p(blocks),np.log1p(np.asarray(var)/(UNIT**2))),-1).astype('f')

@torch.no_grad()
def personalized(bundle,x,observed):
    """Pack one anonymous context at a time. x[i,j] was the pre-event snapshot.
    observed[i,j] is known only on the following encounter. Its contribution
    is shifted right by exactly one visit. No padding with false observations.
    """
    dev = bundle.dev
    net,head = bundle.net,bundle.head
    n,t,_ = x.shape
    ok(0<t<=CAP,'context sequence length')
    b = torch.as_tensor(x,device=dev)
    e = torch.as_tensor(observed,device=dev)
    u = torch.tensor(bundle.cfg['units'][0],device=dev)
    encoded = sensor(0,b.reshape(n*t,12),e.reshape(n*t,1,2),u).reshape(n,t,18)
    h = net.encode(encoded)[0].reshape(-1,512)
    shadow = net.predict(h,0,audit=True)
    credit = reliability(shadow.choices.reshape(n,t,8,2)[:,:-1],e[:,1:]/u)
    credit = torch.cat((credit,e.new_zeros(n,1,8)),1)
    offset = temporal(shadow.addr.reshape(n,t,3),credit).reshape(-1,8)
    out = net.predict(h,0,offset)
    observed_pred = out.forecast.reshape(n,t,2)*u
    immediate = torch.cat((e.new_zeros(n,1,2),observed_pred),1)
    groups = t//BLOCK
    if groups:
        banks = head.scan(observed_pred[:,:groups*BLOCK].reshape(n,groups,BLOCK,2))
        banks = torch.cat((head.initial(n,1),banks),1)
    else: banks = head.initial(n,1)
    counts = torch.arange(t+1,device=dev)
    curr = banks[:,counts//BLOCK]
    slow,var,_ = head.decode(curr,immediate)
    return tuple(z.cpu().numpy() for z in (immediate/u,slow/u,var,out.w.reshape(n,t,8)))

@torch.no_grad()
def components(model,bundle,cfg,data,batch=16):
    """Forward-only vectorization of stream decisions; no action labels accessed."""
    ok(model.trunk is bundle.net,'unshared trunk')
    dev = bundle.dev
    norm = cfg['norm']
    old,new = scales(bundle,norm)
    x = data['x']
    n,t,_ = x.shape
    a = causal_inputs(data,norm)
    v = torch.as_tensor(a,device=dev)
    pred,state,weights = model(v)
    lin = benchmark(a,cfg['linear']).astype('f')
    candidates = np.zeros((n,t,K,2),'f')
    candidates[:,:,0] = pred.cpu().numpy()
    candidates[:,:,3] = lin
    contexts = np.zeros((n,t,3),'f')
    calls = np.zeros(8,np.int64)
    seen = np.zeros((n,t),bool)
    realized = np.clip(outcomes(data)*old/new,-1.,1.).astype('f')
    for label in np.unique(data['cue']):
        mask = data['cue']==label
        amounts = mask.sum(1)
        ok(np.all(amounts==amounts[0]) and amounts[0]>1,'balanced cue observations for batch evaluation')
        positions = np.where(mask)[1].reshape(n,amounts[0])
        for j in range(0,n,batch):
            idx = np.arange(j,min(n,j+batch))[:,None]
            p = positions[j:j+batch]
            h = p[:,:-1]
            # At each occurrence only earlier occurrences have a known consequence.
            fast,slow,var,w = personalized(bundle,x[idx,h],realized[idx,h])
            counts = np.broadcast_to(np.arange(p.shape[1]),p.shape)
            contexts[idx,p] = context_numbers(counts,counts//BLOCK,var)
            candidates[idx,p,1] = fast
            candidates[idx,p,2] = slow
            calls += (w>0).sum((0,1))
            seen[idx,p] = True
    ok(seen.all() and np.isfinite(candidates).all(),'empty opinion')
    return dict(x=a,options=candidates,context=contexts,credit=measured_history(a,candidates),
                seven_routes=weights.cpu().numpy(),personal_calls=calls)

def clear_read(parts,bundle):
    # Read-time intervention, leaving factual credit, current features and D3 intact.
    result = dict(parts)
    result['options'] = parts['options'].copy()
    result['context'] = parts['context'].copy()
    result['options'][...,2,:] = parts['options'][...,1,:]
    result['context'][...,1] = 0
    result['context'][...,2] = np.log1p(float(bundle.head.empty_variance))
    return result

def tensors(parts,dev):
    return tuple(torch.as_tensor(parts[k],dtype=torch.float32,device=dev)
                 for k in ('x','options','context','credit'))

@torch.no_grad()
def decide(mixer,parts,unit):
    dev = next(mixer.parameters()).device
    mu,var,w = mixer(*tensors(parts,dev))
    unit = np.asarray(unit,'f')
    return dict(expected=mu.cpu().numpy()*unit,
                var=(var.cpu().numpy()*unit**2).mean(-1),weights=w.cpu().numpy())
