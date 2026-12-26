"""Personal unlabeled state discovery, a read, never a reward or command.

Fit a low-rank predictive map to earlier settled pairs from ONE contact. Its
axes are not preset; an axis is only reported when its predictions continue
to move with later observations in chronological hold-out, in both directions.
The present encounter, which has no future outcome yet, is only projected.

Results describe associations, not types of emotions, kinds of relationships,
causation, a truth score or proof of subjective experience. Captions, words,
names, actions and the preference table are not inputs. Learned coordinates
are deliberately re-derived on request from still visible history rather
than persisting a second copy of excluded observations.
"""
import numpy as np

WINDOW=96
MINIMUM=34

def _spaced(indices,position):
    accepted=[]
    # Do not present a burst of consecutive turns as independent repetitions.
    for i in indices[::-1]:
        if all(abs(position[i]-position[j])>=3 for j in accepted):accepted.append(int(i))
        if len(accepted)==5:break
    return accepted

def _directions(features,next_seen,positions,ids,latest):
    n=len(positions)
    if n<MINIMUM:return []
    cut=n-n//3
    # Neither the fold boundaries nor the scaling see outcomes from the later fold.
    def standard(x,floor):
        z=x[:cut]
        return np.clip((x-z.mean(0))/np.maximum(z.std(0),floor),-4.,4.)
    x=standard(np.vstack([features,latest]),.025)
    y=standard(next_seen,.05)
    if not np.isfinite(x).all() or not np.isfinite(y).all():raise ValueError('bad state signal')
    a=x[:cut]; b=y[:cut]
    # Dimensionless ridge. Output factorization discovers simultaneous axes
    # in the model's own predicted changes, not fixed signs or named classes.
    w=np.linalg.solve(a.T@a+np.eye(a.shape[1])*max(3.,cut*.18),a.T@b)
    pred=x@w
    _,scale,v=np.linalg.svd(pred[:cut],full_matrices=False)
    out=[]
    for j,s in enumerate(scale):
        rms=float(s/np.sqrt(cut))
        if rms<.12:continue
        axis=v[j]
        # Only the sign RELATIVE to the current reading matters.
        z=pred@axis
        actual=y@axis
        if z[-1]<0:axis=-axis;z=-z;actual=-actual
        hold=z[cut:-1]
        seen=actual[cut:]
        aligned=hold-hold.mean()
        centered=seen-seen.mean()
        magnitude=float(np.linalg.norm(aligned)*np.linalg.norm(centered))
        if magnitude<1.e-7 or float(aligned@centered)<.55*magnitude:continue
        # Similar trends can occur by chance when both clocks drift. Require
        # agreement in changes as well, without taking differences over a
        # censored gap or across the earlier/later boundary.
        adjacent=np.diff(np.asarray(positions[cut:]))==1
        if np.count_nonzero(adjacent)<7:continue
        left=np.diff(hold)[adjacent];right=np.diff(seen)[adjacent]
        amp=float(np.linalg.norm(left)*np.linalg.norm(right))
        if amp<1.e-7 or float(left@right)<.38*amp:continue
        reference=float(seen@seen)
        residual=seen-hold
        if reference<1.e-8:continue
        gain=1.-float(residual@residual)/reference
        if gain<.12 or z[-1]<.32*rms or z[-1]>3.8*rms:continue
        direction=z[:-1]
        same=np.flatnonzero((direction>.32*rms)&(actual>0.))
        opposite=np.flatnonzero((direction<-.32*rms)&(actual<0.))
        # Both sides must be seen earlier AND later. One-off or unvarying
        # states cannot become personal recurring patterns by construction.
        if any((side<cut).sum()<3 or (side>=cut).sum()<2 for side in [same,opposite]):continue
        hits,others=(_spaced(side,positions) for side in (same,opposite))
        if min(len(hits),len(others))<3:continue
        signal=int(np.argmax(np.abs(axis)))
        out.append(dict(axis=j+1,feature=signal,sign=1 if axis[signal]>0 else -1,
                 gain=round(gain,5),holdout=n-cut,
                 examples=[int(ids[i]) for i in hits],contrast=[int(ids[i]) for i in others]))
    return sorted(out,key=lambda o:-o['gain'])

def resolve(rows,domain,signature):
    """Rows are current-contact, visible, newest-first (id, meta, ignored).
    The actual count must be adjacent so the next person's return and
    redacted transitions cannot be mistaken for a matched consequence.
    """
    if domain not in ('moment','bond'):raise ValueError('unknown timescale')
    history=[(i,m) for i,m,_ in reversed(rows[:WINDOW])]
    x=[];y=[];positions=[];ids=[]
    for (i,earlier),(_,later) in zip(history,history[1:]):
        a=earlier['social']; b=later['social']
        if (earlier['peer']!=later['peer'] or earlier['peer']!=history[-1][1]['peer'] or
            b['contacts']!=a['contacts']+1 or b['observed'] is None or (domain=='bond' and a['count']<1)):continue
        x.append(signature(earlier,domain))
        y.append(b['observed'])
        positions.append(a['contacts']);ids.append(i)
    n=len(positions)
    result=dict(pairs=n,minimum=MINIMUM,axes=[])
    if n>=MINIMUM:
        values=np.array(y,'d')
        if values.shape!=(n,6):raise ValueError('partial observation')
        result['axes']=_directions(np.array(x,'d'),values,positions,ids,signature(history[-1][1],domain))
    return result
