"""Two prediction horizons. The next-interval forecast is unchanged. A longer
learned trace is allowed a separate motor read, rather than forcing it to win
a short-interval MSE contest. Neither sign is designated as desirable.
"""
import secrets
import numpy as np
from plastic import Personal
import motor

def preference(table):
    """Direction of the difference between my own measured action effects.
    Each action gets equal total mass. Sampling error attenuates the signed
    direction. No labels from the speaker, personality vector or scores.
    """
    buffers,counts=table
    sizes=np.minimum(counts[0],buffers.shape[2])
    if min(sizes)<motor.P['minimum_per_action']:return np.zeros(2)
    means=[]
    error=0.
    for j,n in enumerate(sizes):
        entries=buffers[0,j,:n].astype('d')
        center=entries.mean(0)
        means.append(center)
        error+=np.square(entries-center).sum()/max(int(n)*(int(n)-1),1)
    contrast=means[0]-means[1]
    norm=float(contrast@contrast+error)
    if norm<1.e-14:return np.zeros(2)
    return contrast/np.sqrt(norm)

def association(direction,expected,variance,ratio):
    """A bounded directional read, with predictive variance in physical units."""
    z=np.asarray(expected,'d')*ratio
    uncertainty=float(variance)*float(np.square(ratio).sum())
    if (not np.isfinite(z).all() or not np.isfinite(uncertainty)
        or uncertainty<0 or z.shape!=(2,)):raise ValueError('bad slow observation')
    denom=np.sqrt(z@z+uncertainty)
    return 0. if denom<1.e-12 else float(np.clip(z@direction/denom,-1.,1.))

def combine(prob,signal):
    if not signal or min(prob)==0.:return list(prob)
    if not -1.000001<=signal<=1.000001:raise ValueError('bad evidence')
    weight=np.array(prob,'d')*np.exp([signal,-signal])
    return (weight/weight.sum()).tolist()

def calibrated(prob,counts):
    """Symmetric finite-evidence shrinkage. Forced answers remain exact.
    The less-observed motor is the limiting sample, capped by the actual ring.
    """
    n=min(motor.LIMIT,int(counts.min()))
    if n<motor.P['minimum_per_action']:return [.5,.5]
    return ((np.asarray(prob,'d')*n+.5)/(n+1.)).tolist()

class Affinity(Personal):
    """Single receipt boundary for both horizons. No second draw or action
    commit. A replay-only mask removes both slow reads before any outcome.
    """
    def __init__(self,model,record=None,active=True,*,masked=False,direct=False):
        super().__init__(model,record,active)
        self.session.mask_slow=bool(masked)
        self.direct=bool(direct)

    def begin(self,serial,cue,before,*,allowed=(0,1),uniform=None):
        u=secrets.SystemRandom().random() if uniform is None else float(uniform)
        allowed=tuple(allowed)
        receipt,info=super().begin(serial,cue,before,allowed=allowed,uniform=u)
        session=self.session
        masked=session.mask_slow
        tag,channel,sensors,initial,estimates=session.pending
        if tag is not receipt or channel!=cue or initial!=info['chosen']:
            raise ValueError('mismatched prediction receipt')
        table=session._motors()
        direction=preference(table)
        trace=session.life.judge(str(cue))
        signal=0.
        if trace['blocks']>0 and len(allowed)>1:
            signal=association(direction,trace['expected'],trace['variance'],session.shared.unit/session.shared.old)
        base=[info['full_p0'],1.-info['full_p0']]
        erase=[info['erased_p0'],1.-info['erased_p0']]
        final=combine(base,signal)
        if len(allowed)>1:
            final=calibrated(final,table[1])
            base=calibrated(base,table[1])
            erase=calibrated(erase,table[1])
        if self.direct:final=base
        chosen=int(u>=final[0])
        # In a masked trajectory, learn the forecasts that were actually read.
        if masked:
            self.reaction=self.gate.captured[1][0]
            info['baseline']=(np.array(self.gate.captured[1][2])*session.shared.unit).tolist()
            info.update(chosen=int(u>=erase[0]),prob=erase)
        else:
            info.update(chosen=chosen,prob=final)
        info.update(nearP0=base[0],affinity=0. if masked or self.direct else signal,
                    erased_p0=erase[0],erased_choice=int(u>=erase[0]),
                    direction=direction.tolist(),full_p0=final[0],full_choice=chosen)
        if info['chosen'] not in allowed:raise ValueError('invalid outcome')
        # The underlying draft has not executed. Set the delivered slot while
        # retaining the same identity, sensor read, credit baseline and address.
        session.pending=(tag,channel,sensors,info['chosen'],estimates)
        return receipt,info
