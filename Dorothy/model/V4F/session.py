"""End of the numerical pipeline: one individual, no service and no account IO.
The application supplies a measured snapshot, decides which options are available,
executes the sampled symbolic action outside the model and settles exactly once.
"""
from pathlib import Path
import sys,secrets
sys.path.insert(0,str(Path(__file__).resolve().parent))
from phys import (torch,np,ok,features,benchmark,FITS)
from pathways import K,update_credit,context_numbers,clear_read,decide,scales
import motor

def observation(x):
    a = np.asarray(x,'f')
    ok(a.shape==(12,) and ((a>=0)&(a<=1)).all() and a[6]<=a[7],
       '12 measured channels, anonymous exposure counts in ascending order')
    return a.copy()

def body_post(x):
    q = np.asarray(x,'f')
    ok(q.shape==(2,) and ((q>=0)&(q<=1)).all(),'measured post-action vitality and load')
    return q.copy()

def identity(i):
    ok(type(i) is int and i in (0,1),'one of the two anonymous fixture channels required')
    return str(i)

class Local:
    @classmethod
    def open(cls,seed=7311,root=FITS,cuda=False):
        from trainmix import restore
        return cls(*restore(seed,root,cuda))
    def __init__(self,model,bundle,cfg,mixer):
        ok(model.trunk is bundle.net and not any(p.requires_grad for p in model.parameters()),
           'shared frozen parameters required')
        self.model,self.bundle,self.cfg,self.mixer=model,bundle,cfg,mixer
        self.norm = cfg['norm']
        self.old,self.unit = scales(bundle,self.norm)
    def new(self,*,mask_slow=False):
        return Session(self,mask_slow=mask_slow)

class Session:
    def __init__(self,shared,*,mask_slow=False):
        self.shared = shared
        self.mask_slow = bool(mask_slow)
        self.life = shared.bundle.new()
        self.state = None
        self.last = None
        self.credit = np.zeros(K,'f')
        self.pending = None
        self.serial = -1
        self.asleep = False

    def rest(self):
        ok(self.pending is None and not self.asleep,'already resting or outstanding receipt')
        self.asleep=True

    def wake(self):
        ok(self.asleep and self.pending is None,'not asleep')
        self.asleep=False

    def _motors(self):
        table = motor.blank(1,2)
        for label,(n,buf) in self.life._motor.items():
            table[1][0,int(label)],table[0][0,int(label)] = n,buf
        return table

    @torch.no_grad()
    def begin(self,serial,cue,before,*,allowed=(0,1),uniform=None):
        """No externally assigned action, emotional state, or goal is accepted."""
        ok(not self.asleep and self.pending is None and type(serial) is int
           and self.serial<serial<2**48,'asleep, duplicate, out of order or pending')
        identity(cue)
        b = observation(before)
        slate = tuple(sorted(int(identity(a)) for a in allowed))
        ok(1<=len(slate)==len(set(slate))<=2,'no available action or duplicates')
        u = secrets.SystemRandom().random() if uniform is None else float(uniform)
        ok(0<=u<1,'uniform in [0,1)')
        shared = self.shared
        dev = shared.bundle.dev
        # Copy only dictionaries; individual tensors are immutable and replaced on commit.
        known,bank = self.life._fast.known.copy(),self.life._slow.copy()
        credit = self.credit.copy()
        previous = np.zeros(2,'f')
        try:
            if self.last is not None:
                prior_cue,prior_before,prior_post,prior_opinions = self.last
                previous = b[[1,3]]-prior_post
                ticket,_ = self.life.observe(identity(prior_cue),prior_before)
                self.life.settle_delta(ticket,np.clip(previous*shared.old/shared.unit,-1.,1.))
            a = features(b,previous,self.last is not None,shared.norm)
            if self.last is not None:
                credit = update_credit(credit,prior_opinions,a[12:14],True)
            d = torch.tensor(a,device=dev).reshape(1,1,-1)
            main,next_state,routes = shared.model(d,self.state)
            forecast = self.life.judge(identity(cue))
            z = np.stack((main[0,0].cpu().numpy(),np.asarray(forecast['immediate'])/shared.old,
                          np.asarray(forecast['expected'])/shared.old,
                          benchmark(a,shared.cfg['linear']),np.zeros(2))).astype('f')
            r = context_numbers(forecast['exposures'],forecast['blocks'],forecast['variance'])
            parts = dict(x=a[None],options=z[None],context=r[None],credit=credit[None])
            deleted = clear_read(parts,shared.bundle)
            full = decide(shared.mixer,parts,shared.unit)
            erase = decide(shared.mixer,deleted,shared.unit)
            decoder = motor.inverse(self._motors())
            def select(row):
                p = motor.policy(decoder,row['expected'],row['var'])
                if len(slate)==1:
                    p[:] = 0.
                    p[0,slate[0]] = 1.
                return p[0],int(motor.draw(p,[u])[0])
            p,choice = select(full)
            alt,cf = select(erase)
            outcome = erase if self.mask_slow else full
            selected = cf if self.mask_slow else choice
            estimates = deleted['options'][0] if self.mask_slow else z
            info = dict(chosen=selected,prob=(alt if self.mask_slow else p).tolist(),
                        expected=outcome['expected'][0].tolist(),variance=float(outcome['var'][0]),
                        mixture=outcome['weights'][0].tolist(),fast=forecast['immediate'],
                        retained=forecast['blocks'],exposures=forecast['exposures'],
                        active=routes[0,0].nonzero().flatten().tolist(),
                        full_choice=choice,erased_choice=cf,full_p0=float(p[0]),erased_p0=float(alt[0]),
                        full_expected=full['expected'][0].tolist(),erased_expected=erase['expected'][0].tolist())
        except Exception:
            self.life._fast.known,self.life._slow = known,bank
            self.life._pending = self.life._fast.pending = None
            raise
        receipt = object()
        self.credit,self.state,self.serial = credit,next_state,serial
        self.last = None
        self.pending = receipt,cue,b,selected,estimates.copy()
        return receipt,info

    def settle(self,ticket,post):
        ok(self.pending is not None and self.pending[0] is ticket,'wrong or already committed ticket')
        _,cue,b,act,options = self.pending
        if post is None:
            self.pending = None
            return False
        q = body_post(post)
        table = self._motors()
        motor.record(table,[act],(q-b[[1,3]])[None])
        self.life._motor[identity(act)] = int(table[1][0,act]),table[0][0,act].copy()
        self.last = cue,b,q,options
        self.pending = None
        return True

    def save(self,path):
        from local_state import store
        return store(self,Path(path))

    def resume(self,path,sha256):
        from local_state import resume
        resume(self,Path(path),sha256)
        return self
