"""V4D.3 offline personal process. Predict first, settle once after the event.
No access to accounts, conversation content or the live physiological controllers.
"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from experts import *
CAP=64

def reliability(candidates,observed):
    scores=-(.035+(candidates-observed[...,None,:]).square().mean(-1)).log()
    return scores-scores.mean(-1,keepdim=True)

def preference(address,prior,score):
    # Recalled accuracy is local to this instance and anonymously addressed context.
    closeness=(-(address[...,None,:]-prior).square().mean(-1)).exp()
    return (closeness[...,None]*score).sum(-2)/(1.+closeness.sum(-1,keepdim=True))
def temporal(address,credit):
    # At t only the outcomes of forecasts at max(1,t-64)..t-1 are available.
    n,t,_=address.shape
    j=torch.arange(t,device=address.device)
    gap=j[:,None]-j[None,:]
    valid=(gap>0)&(gap<=CAP)
    kernel=(-(address[:,:,None]-address[:,None]).square().mean(-1)).exp()*valid
    return torch.bmm(kernel,credit)/(1+kernel.sum(-1,keepdim=True))

class Life:
    def __init__(self,model,cfg,personal=True):
        self.net=model.eval()
        self.dev=model.body.weight.device
        self.cfg=cfg
        self.unit=torch.tensor(cfg['units'][0],device=self.dev,dtype=torch.float32)
        self.known={}
        self.pending=None
        self.personal=personal
    @classmethod
    def open(cls,seed=7311,accelerate=False,personal=True):
        net,cfg=reload(seed,device(seed,accelerate))
        return cls(net,cfg,personal)
    def reset(self,key=None):
        ok(self.pending is None,'settle first')
        if key is None:self.known.clear()
        else:self.known.pop(key,None)
    def _sensor(self,x):
        a=torch.as_tensor(x,device=self.dev,dtype=torch.float32).clone()
        ok(a.shape==(12,) and bool(((a>=0)&(a<=1)).all()),'12 scaled observations')
        return a
    @torch.no_grad()
    def _read(self,key):
        ok(isinstance(key,str) and 0<len(key)<=128,'anonymous key')
        known=self.known.get(key)
        if not known:
            return dict(exposures=0,reaction=[0.]*512,expected_change=[0.,0.],active=[]),None
        count,state,addr,past=known
        h=state[-1]
        offset=None
        if self.personal and len(addr):
            _,at=self.net.gate(h,0)
            offset=preference(at,addr[None],past[None])
        out=self.net.predict(h,0,offset)
        return dict(exposures=count,reaction=out.reaction[0].tolist(),expected_change=(out.forecast[0]*self.unit).tolist(),
                    active=[(i,float(w)) for i,w in enumerate(out.w[0]) if w>0]),h
    def peek(self,key):
        return self._read(key)[0]
    def begin(self,key,snapshot):
        ok(self.pending is None,'unresolved observation')
        s=self._sensor(snapshot)
        info,h=self._read(key)
        ticket=object()
        self.pending=(ticket,key,h,s)
        return ticket,info
    @torch.no_grad()
    def finish(self,ticket,observed_delta):
        ok(self.pending is not None and ticket is self.pending[0],'ticket already resolved or wrong lifetime')
        _,key,h,s=self.pending
        if observed_delta is None:
            self.pending=None
            return False
        e=torch.as_tensor(observed_delta,dtype=torch.float32,device=self.dev)
        ok(e.shape==(2,) and bool((e.abs()<=1).all()),'two measured body deltas')
        if h is None:
            n,old,addr,score=0,None,e.new_empty((0,3)),e.new_empty((0,8))
        else:
            n,old,addr,score=self.known[key]
            if self.personal:
                alt=self.net.predict(h,0,audit=True)
                addr=torch.cat((addr,alt.addr))[-CAP:]
                score=torch.cat((score,reliability(alt.choices,e[None]/self.unit)))[-CAP:]
        _,state=self.net.encode(sensor(0,s[None],e.reshape(1,1,2),self.unit),old)
        ok(torch.isfinite(state).all().item() and torch.isfinite(score).all().item(),'non-finite state')
        self.known[key]=(n+1,state,addr,score)
        self.pending=None
        return True
    def transition(self,ticket,after):
        ok(self.pending is not None and self.pending[0] is ticket,'no matching transaction')
        return self.finish(ticket,None if after is None else (self._sensor(after)-self.pending[3])[[1,3]])
    def save(self,p,keys):
        ok(self.pending is None and self.personal,'pending or not personal')
        ok(set(keys)==set(self.known) and 0<len(keys)==len(set(keys)),'ordered anonymous contexts')
        values=[self.known[k] for k in keys]
        nums,states,addresses,credits=zip(*values)
        save(p,dict(number=np.array(nums,dtype=np.int64),state=torch.cat(states,1).cpu().numpy(),
             addresses=torch.cat(addresses).cpu().numpy(),scores=torch.cat(credits).cpu().numpy(),
             binding=self._binding(keys)))
        return sha(p)
    def _binding(self,keys):
        h=hashlib.sha256(json.dumps(list(keys)).encode())
        for v in self.net.state_dict().values():h.update(v.detach().cpu().numpy().tobytes())
        for v in (self.net.means,self.net.axes,self.net.basis,self.unit):h.update(v.cpu().numpy().tobytes())
        return np.frombuffer(h.digest(),dtype=np.uint8)
    def resume(self,path,keys,expected):
        ok(not self.known and self.pending is None and self.personal,'load into a new instance')
        ok(path.is_file() and not path.is_symlink() and path.stat().st_size<64_000_000 and sha(path)==expected,'snapshot mismatch')
        ok(0<len(keys)==len(set(keys)),'keys')
        import zipfile
        with zipfile.ZipFile(path) as z:ok(len(z.infolist())==5 and all(i.compress_type==0 for i in z.infolist()),'unsupported archive')
        a=load(path);nums=a['number']
        ok(np.array_equal(a['binding'],self._binding(keys)),'model or key mapping mismatch')
        ok(nums.dtype==np.int64 and nums.shape==(len(keys),) and nums.min()>0,'bad event count')
        sizes=np.minimum(nums-1,CAP)
        for k,shape in [('state',(2,len(keys),512)),('addresses',(sizes.sum(),3)),('scores',(sizes.sum(),8))]:
            ok(a[k].shape==shape and a[k].dtype==np.float32 and np.isfinite(a[k]).all(),'bad memory tensor')
        known={};j=0
        for i,key in enumerate(keys):
            end=j+int(sizes[i])
            known[key]=(int(nums[i]),*(torch.as_tensor(v,device=self.dev).contiguous() for v in
                [a['state'][:,i:i+1],a['addresses'][j:end],a['scores'][j:end]]))
            j=end
        self.known=known
