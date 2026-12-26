"""Numerical V4E agent. There are no network calls or real account actions.
Offer permissible symbolic actions, take one, then settle the measured outcome.
Uncontrolled observations and self-caused effects have separate write paths.
"""
from pathlib import Path
import secrets, sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import (RUNS, CORE, BLOCK, Life, core, read, sha, load, set_arrays, check_files,
                    torch, np, ok, check_data)
from memory import Consolidator
import motor

MAX_KEYS = 512
def key(k):
    ok(type(k) is str and 0<len(k)<=128,'anonymous key required')
    return k

def body(snapshot):
    b = np.asarray(snapshot,np.float64)
    ok(b.shape==(12,) and ((b>=0)&(b<=1)).all(),'12 scaled measurements required')
    return b.copy()

class Bundle:
    """Frozen shared parameters. All lifetime-specific state lives in Individual."""
    def __init__(self,seed=7311,cuda=False,root=RUNS):
        self.seed = seed
        self.net,self.cfg = core(seed,cuda)
        self.dev = self.net.body.weight.device
        d = Path(root)/str(seed)
        rec = read(d/'fit.json')
        prep = read(d/'prepare.json')
        check_files(rec['files'])
        check_files(prep['files'])
        ok(rec['seed']==prep['seed']==seed and sha(d/'head.npz')==rec['head'] and
           sha(d/'prepare.json')==rec['prepared'] and
           prep['backbone']==sha(CORE/'runs'/str(seed)/'model.npz'), 'incompatible D3/head')
        self.head = set_arrays(Consolidator(),load(d/'head.npz')).to(self.dev).eval().requires_grad_(False)
        self.fit = rec
    def new(self):
        return Individual(self)

class Individual:
    def __init__(self,bundle):
        self.bundle = bundle
        self._fast = Life(bundle.net,bundle.cfg,True)
        self._slow = {}     # key -> (number of consolidated blocks, K x 4, incomplete block)
        self._motor = {}    # action -> (number of outcomes, circular buffer)
        self._pending = None

    @classmethod
    def open(cls,seed=7311,cuda=False,root=RUNS):
        return Bundle(seed,cuda,root).new()

    def _idle(self):
        ok(self._pending is None and self._fast.pending is None, 'settle outstanding event first')

    def _memory(self,cue):
        h = self.bundle.head
        if cue in self._slow: return self._slow[cue]
        return 0,h.initial(),h.time.new_empty((0,2))

    @torch.no_grad()
    def _estimate(self,cue,info):
        count,slow,recent = self._memory(cue)
        quick = info['expected_change']
        mu,var,_ = self.bundle.head.decode(slow,slow.new_tensor(quick))
        ok(bool(torch.isfinite(mu).all() & torch.isfinite(var) & (var>0)), 'bad expectation')
        return dict(exposures=info['exposures'],blocks=count,partial=len(recent),
                    immediate=quick,active=info['active'],expected=mu.tolist(),variance=float(var))

    def judge(self,cue):
        """Read-only. Immediate change and re-encounter forecast have different horizons."""
        return self._estimate(cue,self._fast.peek(key(cue)))

    def observe(self,cue,before):
        """Open an externally caused event; the current outcome is still unknown."""
        self._idle()
        snap = body(before)
        ok(key(cue) in self._slow or len(self._slow)<MAX_KEYS, 'too many contexts')
        inner,info = self._fast.begin(cue,snap)
        try: forecast = self._estimate(cue,info)
        except Exception:
            self._fast.finish(inner,None)
            raise
        ticket = object()
        self._pending = (ticket,cue,snap,inner,None)
        return ticket,forecast

    def _options(self,allowed):
        ok(not isinstance(allowed,(str,bytes)),'pass a collection of currently allowed actions')
        names = sorted(key(a) for a in allowed)
        ok(0<len(names)==len(set(names))<=motor.MAX_ACTIONS,'empty, duplicate or oversized action slate')
        ok(len(set(names).union(self._motor))<=MAX_KEYS,'too many actions')
        return names

    def distribution(self,cue,allowed):
        names = self._options(allowed)
        info = self.judge(cue)
        table = motor.blank(1,len(names))
        for i,name in enumerate(names):
            if name in self._motor:
                table[1][0,i],table[0][0,i] = self._motor[name]
        p = motor.policy(motor.inverse(table),[info['expected']],[info['variance']])[0]
        return info,dict(zip(names,p.tolist()))

    def choose(self,cue,before,allowed,*,uniform=None):
        """Returns a sampled choice, not permission to execute any real-world operation."""
        self._idle()
        snap = body(before)
        info,p = self.distribution(cue,allowed)
        u = secrets.SystemRandom().random() if uniform is None else float(uniform)
        selected = list(p)[int(motor.draw([list(p.values())],[u])[0])]
        ticket = object()
        self._pending = (ticket,cue,snap,None,selected)
        return ticket,dict(**info,probabilities=p,chosen=selected)

    def _ticket(self,ticket):
        ok(self._pending is not None and ticket is self._pending[0],
           'foreign, cancelled, or already settled event')
        return self._pending

    def settle(self,ticket,after):
        """Only the measured energy and load deltas are committed. None cancels."""
        before = self._ticket(ticket)[2]
        return self.settle_delta(ticket,None if after is None else (body(after)-before)[[1,3]])

    @torch.no_grad()
    def settle_delta(self,ticket,delta):
        _,cue,_,inner,selected = self._ticket(ticket)
        if delta is None:
            if inner is not None: self._fast.finish(inner,None)
            self._pending = None
            return False
        e = np.asarray(delta,np.float64)
        ok(e.shape==(2,) and (np.abs(e)<=1).all(),'two measured changes are required')
        if selected is not None:
            # Self-produced outcomes teach the inverse model, not the external forecast.
            table = motor.blank(1,1)
            if selected in self._motor:
                table[1][0,0],table[0][0,0] = self._motor[selected]
            motor.record(table,[0],e[None])
            self._motor[selected] = int(table[1][0,0]),table[0][0,0].copy()
        else:
            count,m,short = self._memory(cue)
            prior,pending = self._fast.known.get(cue),self._fast.pending
            try:
                ok(prior is None or prior[0]<motor.MAX_VISITS,'exposure count overflow')
                self._fast.finish(inner,e)
                out = self._fast.peek(cue)['expected_change']
                short = torch.cat((short,m.new_tensor([out])))
                if len(short)==BLOCK:
                    m = self.bundle.head.step(m,short)
                    short = m.new_empty((0,2))
                    count += 1
                ok(bool(torch.isfinite(m).all() & torch.isfinite(short).all()), 'bad write')
            except Exception:
                if prior is None: self._fast.known.pop(cue,None)
                else: self._fast.known[cue] = prior
                self._fast.pending = pending
                raise
            self._slow[cue] = count,m,short
        self._pending = None
        return True

    def forget_consolidated(self,cue):
        """Isolated intervention: D3, motor evidence and partial block are unchanged."""
        self._idle()
        if key(cue) in self._slow:
            _,m,p = self._slow[cue]
            self._slow[cue] = 0,torch.zeros_like(m),p

    def reset(self,cue=None):
        self._idle()
        if cue is None:
            self._fast.reset()
            self._slow.clear()
            self._motor.clear()
        else:
            self._fast.reset(key(cue))
            self._slow.pop(cue,None)

    def save(self,path,cues,actions):
        from snapshot import store
        return store(self,Path(path),cues,actions)

    def resume(self,path,cues,actions,expected_sha):
        from snapshot import restore
        restore(self,Path(path),cues,actions,expected_sha)
        return self
