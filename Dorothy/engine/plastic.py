"""V4H personal prequential learning. Only a *later measured transition* can
update local regression weights. No past conversations, emotion labels, desired
direction or assigned human traits live in the shared parameters.
"""
import copy
import numpy as np
import torch

DECAY=np.array([.5**(1/4),.5**(1/16),.5**(1/64),1.],'d')
D=28

def compact_features(a,candidates,mu):
    raw=np.concatenate((np.asarray(a,'d'),np.asarray(candidates,'d').reshape(-1),np.asarray(mu,'d')))
    if raw.shape!=(D-1,) or not np.isfinite(raw).all(): raise ValueError('invalid read')
    phi=np.concatenate(([1.],np.tanh(raw)))
    return phi/max(1.,float(np.linalg.norm(phi)))

class Experience:
    """Four finite sufficient-statistic banks plus a no-update comparator.
    Scores are predictive errors, never an action reward. Cold residual = zero.
    """
    def __init__(self):
        self.xx=np.zeros((4,D,D),'d')
        self.xy=np.zeros((4,D,2),'d')
        self.score=np.zeros(5,'d')
        self.count=0
        self.last=None

    def forecast(self,a,paths,base):
        phi=compact_features(a,paths,base)
        coefs=np.linalg.solve(self.xx+np.eye(D)[None],self.xy)
        latent=np.einsum('i,kij->kj',phi,coefs)
        candidates=np.concatenate((np.zeros((1,2)),latent),axis=0)+base
        w=np.exp(self.score-self.score.max())
        w/=w.sum()
        mean=w@candidates
        ambiguity=w@np.square(candidates-mean)
        return mean,ambiguity,(phi,candidates),w

    def observe(self,measured):
        if self.last is None: return False
        phi,preds=self.last
        y=np.asarray(measured,'d')
        if y.shape!=(2,) or not np.isfinite(y).all(): raise ValueError('measurement')
        self.xx=self.xx*DECAY[:,None,None]+np.outer(phi,phi)[None]
        self.xy=self.xy*DECAY[:,None,None]+np.outer(phi,y-preds[0])[None]
        # Score all predictions made BEFORE the observation. No hindsight refit.
        self.score=.97*self.score-.5*np.square(preds-y).mean(1)
        self.score-=self.score.max()
        self.count+=1
        self.last=None
        return True

    def dump(self):
        return dict(xx=self.xx.tolist(),xy=self.xy.tolist(),score=self.score.tolist(),
                    count=self.count,last=None if self.last is None else [a.tolist() for a in self.last])

    @classmethod
    def load(cls,record):
        s=cls()
        if not record: return s
        def valid(x,shape):
            x=np.asarray(x,'d')
            if x.shape!=shape or not np.isfinite(x).all() or np.max(np.abs(x))>1.e12: raise ValueError('adaptive state')
            return x
        s.xx=valid(record['xx'],(4,D,D))
        s.xy=valid(record['xy'],(4,D,2))
        s.score=valid(record['score'],(5,))
        s.count=record['count']
        if not isinstance(s.count,int) or not 0<=s.count<2**48 or not np.allclose(s.xx,s.xx.swapaxes(1,2)):
            raise ValueError('incompatible adaptation')
        np.linalg.cholesky(s.xx+np.eye(D))
        if record['last'] is not None:
            x,y=record['last']
            s.last=valid(x,(D,)),valid(y,(5,2))
        return s

class Conditioned(torch.nn.Module):
    """An instance-local wrapper. Both factual and ablation reads use the SAME prior."""
    def __init__(self,shared,learner,apply):
        super().__init__()
        self.inner=shared
        self.memory=learner
        self.apply_update=apply
        self.captured=[]
    def forward(self,a,paths,context,credit):
        mu,var,w=self.inner(a,paths,context,credit)
        if tuple(mu.shape)!=(1,2): raise ValueError('single stream only')
        y,extra,token,weights=self.memory.forecast(a[0].detach().cpu().numpy(),
                    paths[0].detach().cpu().numpy(),mu[0].detach().cpu().numpy())
        self.captured.append((token,weights,mu[0].tolist()))
        if not self.apply_update:return mu,var,w
        return mu.new_tensor(y[None]),var+var.new_tensor(extra[None]),w

class Personal:
    """Binds the local observation ledger to the single V4G/F model."""
    def __init__(self,model,record=None,active=True):
        local=copy.copy(model)
        self.adapter=Experience.load(record)
        self.gate=Conditioned(model.mixer,self.adapter,active)
        local.mixer=self.gate
        self.session=local.new()
        self.reaction=None
        self.ticket=None
    def begin(self,serial,cue,before,**options):
        if self.ticket is not None: raise ValueError('unresolved personal transition')
        old=copy.deepcopy(self.adapter)
        self.gate.captured.clear()
        try:
            if self.session.last is not None:
                y=(np.asarray(before,'f')[[1,3]]-self.session.last[2])/self.session.shared.unit
                if not self.adapter.observe(y): raise ValueError('missing personal binding')
            receipt,info=self.session.begin(serial,cue,before,**options)
        except Exception:
            self.adapter=self.gate.memory=old
            raise
        token,weights,base=self.gate.captured[0]
        self.reaction=token
        self.ticket=receipt
        info.update(localUpdates=self.adapter.count,localWeights=weights.tolist(),
                    baseline=(np.asarray(base)*self.session.shared.unit).tolist())
        return receipt,info
    def settle(self,receipt,post):
        if self.ticket is not receipt or self.ticket is None:raise ValueError('wrong receipt')
        committed=self.session.settle(receipt,post)
        self.adapter.last=self.reaction if committed else None
        self.reaction=self.ticket=None
        return committed
    def rest(self):self.session.rest()
    def wake(self):self.session.wake()
    @property
    def asleep(self):return self.session.asleep
