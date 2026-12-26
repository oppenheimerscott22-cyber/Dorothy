"""A private associative read inside a local action, not an engagement reward.

Can a question and a non-question be distinguished from later *observations*?
Fit a symmetric two-prototype read from the earlier part of a contact's history;
require out-of-time support on later measurements. A present observation can
then retrieve one of those forms. The direction is not a value function: every
input sign and both form names can be interchanged. It is never a new action,
a claim of emotion, an instruction or an expected benefit to either party.
"""
from __future__ import annotations
import json,hashlib,re
from math import comb, fsum
import numpy as np

LIMIT=64
MINIMUM=18
LOW=np.array([-1.,-1.,0.,0.,0.,-1.])

def _association_p(labels,pred):
    # Fixed margins, one-sided tail of agreement. A conservative veto for a
    # single chronological check, not a repeated independent significance test.
    n=len(labels);k=int(labels.sum());m=int(pred.sum())
    hit=int((labels & pred).sum())
    return fsum(comb(k,h)*comb(n-k,m-h)/comb(n,m) for h in range(hit,min(m,k)+1))

def _ready(a,need):
    return bool(min(int(a.sum()),int((~a).sum()))>=need and np.count_nonzero(a[1:]!=a[:-1])>=need)

def _cohort(x,prior):
    """Detect well separated nuisance contexts without a supplied class.

    Scales, projections and candidate cuts see only the earlier block. A
    near-deterministic proxy for the form is *not* a context. In the absence
    of independent coordinates, a binary reading alone is not sufficient to
    declare that two worlds exist. Return (membership, normalized margin)
    for all points or None. Never fit again on a probe or on later labels.
    """
    n=len(prior)
    if n<30:return None
    prefix=x[:n]
    z=np.clip((x-prefix.mean(0))/np.maximum(prefix.std(0),.035),-4.,4.)
    train=z[:n]
    # Coordinate projections plus data-defined principal directions.
    _,basis=np.linalg.eigh(train.T@train)
    proj=z@np.column_stack((np.eye(6),basis))
    p=proj[:n]
    v=np.sort(p,axis=0)
    spread=p.std(0)
    lo=(n+3)//4
    gaps=np.diff(v,axis=0)[lo-1:n-lo]
    where=gaps.argmax(0)+lo
    winner=0.
    result=None
    for j,k in enumerate(where):
        d=float(v[k,j]-v[k-1,j])
        if spread[j]<.25 or d<.55*spread[j]:continue
        midpoint=(v[k,j]+v[k-1,j])/2
        side=p[:,j]>midpoint
        a,b=prior[side],prior[~side]
        if (not _ready(a,2) or not _ready(b,2) or abs(a.mean()-b.mean())>.42):continue
        # If the recent edge of this *fitting* block already associates
        # the two modes with the form, a reversal would look like a
        # nuisance partition and keep the old mapping alive indefinitely.
        recent=side[-24:]
        if not recent.any() or recent.all():continue
        if abs(prior[-24:][recent].mean()-prior[-24:][~recent].mean())>.55:continue
        high,low=p[side,j],p[~side,j]
        diff=high.mean()-low.mean()
        quality=side.mean()*(1-side.mean())*(diff/spread[j])**2
        if quality<.84:continue
        contrasts=(train[side].mean(0)-train[~side].mean(0))**2*side.mean()*(1-side.mean())
        extra=max(0.,float(contrasts.sum()-contrasts.max()))
        if extra<.25 and min(np.ptp(high),np.ptp(low))<1e-6:continue
        # A measured second separation supports an otherwise ambiguous cut.
        strength=quality+.20*min(extra,.85)
        if strength>winner:
            winner=strength
            result=(proj[:,j]>midpoint,2*(proj[:,j]-midpoint)/diff)
    return result

def _periodic(series):
    """Veto a concentrated short-lag pattern in historical observations.
    Lags are evaluated before the probe. The bounded sum of squared
    correlations detects alternating as well as persistent environments.
    A short-range diagnostic, neither a significance nor a causality test.
    """
    z=series-series.mean()
    n=len(z)
    power=z@z
    if n<24 or power<1e-9:return False
    return sum(n*(n+2)/(n-k)*(z[k:]@z[:-k]/power)**2 for k in range(1,6))>11.5

def _contradiction(a,observations,score):
    """An association should survive removing its own answers.

    Use a *separate* conservative diagnostic: at each historical point
    omit that point's form from a ridge read. Recurrent confident failures
    veto the association, including in non-periodic histories. A rhythmic
    history needs positive evidence on both sides even after omission.
    This cannot decide between observationally equivalent explanations.
    Only the veto sees this check; the proposed form still comes from the
    earlier LDA read. No live input or held-out probe is in this array.
    """
    n=len(a)
    if n<MINIMUM:return True
    labels=2*a.astype('d')-1.
    # An exact schedule leaves no deviations to learn from.
    if any(np.array_equal(a[k:],a[:-k]) for k in range(1,min(10,n//3)+1)):return True
    features=np.column_stack((np.ones(n),observations))
    penalty=np.diag([0.]+[.16*n]*6)
    inverse=np.linalg.solve(features.T@features+penalty,features.T)
    fitted=features@(inverse@labels)
    leverage=(features*inverse.T).sum(1)
    # Exact leave-one-response-out predictions at the same numeric design.
    margins=labels*(fitted-leverage*labels)/np.maximum(1.-leverage,1e-8)
    if np.count_nonzero(margins<-.42)>=2:return True
    if _periodic(labels) or _periodic(np.clip(score,-2.,2.)):
        if np.any(margins<-.42) or np.mean(margins>0)<.90:return True
        return min(np.mean(margins[a]>.25),np.mean(margins[~a]>.25))<.72
    return False

def estimate(samples,current):
    """Ascending [(asked: bool, later: six measured channels)], then the
    current observation. Neither this new point nor raw text enters the fit.
    """
    examples=list(samples)[-LIMIT:]
    n=len(examples)
    out=dict(prefer=None,count=n,held=0,ready=False)
    if n<MINIMUM or current is None:return out
    labels,values=zip(*examples,strict=True)
    if any(type(x) is not bool for x in labels):raise ValueError('form must be observable')
    a=np.asarray(labels,dtype=bool)
    y=np.asarray([*values,current],dtype='d')
    if y.shape!=(n+1,6) or not ((y>=LOW)&(y<=1.)).all():raise ValueError('bad encounter')
    cut=n-min(16,(2*n+4)//5)
    group=_cohort(y,a[:cut])
    if group is not None:
        mask,margin=group
        if abs(margin[-1])<.25:return out
        chosen=(mask==mask[-1]) & (abs(margin)>=.25)
        cut=int(chosen[:cut].sum())
        a=a[chosen[:-1]];y=y[chosen]
        if cut<10 or len(a)-cut<7 or len(a)<MINIMUM:return out
    else:
        # The homogeneous read is deliberately short: old associations
        # should stop dictating form after a sustained change.
        skip=max(cut-24,0)
        a=a[skip:];y=y[skip:];cut-=skip
    prior=a[:cut];later=a[cut:]
    if not (_ready(prior,3) and _ready(later,2)):return out
    out['held']=len(later)
    # Reject long runs with few independent changes of form. Under random
    # ordering with fixed margins the expected count is 2*k*(n-k)/n.
    steps=np.diff(a.astype('d'))
    expected=2*a.sum()*(~a).sum()/len(a)
    if np.count_nonzero(steps)<.68*expected:return out
    # The six axes are standardized using the fitting block only, without
    # assigning a preferred lag, intensity or amount of subsequent speech.
    train=y[:cut]
    x=np.clip((y-train.mean(0))/np.maximum(train.std(0),.035),-4.,4.)
    fit=x[:cut]
    means=np.stack([fit[~prior].mean(0),fit[prior].mean(0)])
    center=means.mean(0)
    effect=means[1]-means[0]
    # A temporal drift coinciding with one large change of form should not
    # establish a relationship. Also require nearby switches to carry it.
    switches=np.diff(prior.astype('d'))
    jump=switches@np.diff(fit,axis=0)/np.count_nonzero(switches)
    if effect@effect<.72 or jump@effect<.33*(effect@effect):return out
    delta=fit-means[prior.astype(int)]
    cov=(delta.T@delta)/cut
    direction=np.linalg.solve(.60*cov+.40*np.eye(6),effect)
    scale=float(effect@direction)
    if scale<1.:return out
    score=(x-center)@direction*(2./scale)
    if _contradiction(a,x[:-1],score[:-1]):return out
    # A shared rhythm can move both sides in long blocks. Compare *local*
    # contrasts through switches, not merely the means across whole days.
    switches=steps[cut:]
    jumps=(switches*np.diff(score[cut:-1]))[switches!=0]
    if np.mean(jumps>.40)<.60 or np.median(jumps)<.70:return out
    check=score[cut:-1]
    # A tie has no direction and must not supply a choice in either group.
    if (abs(check)<1e-9).any():return out
    correct=(check>0)==later
    if (min(correct[later].mean(),correct[~later].mean())<.70 or
        _association_p(later,check>0)>.05 or correct[-4:].sum()<3):return out
    out['ready']=True
    z=float(score[-1])
    if abs(z)<.22 or abs(z)>3.5:return out
    out['prefer']=bool(z>0.)
    return out

def asked(line):
    return line.rstrip().endswith(('?','？'))

def enabled(db):
    """Local-only, per-contact, starts off (also on restored copies)."""
    if not db.execute("""select 1 from sqlite_master where
                       type='table' and name='local_rhythm'""").fetchone():return False
    return db.execute("""select 1 from local_rhythm r join contacts c
                         on c.id=r.peer where c.active=1""").fetchone() is not None

def set_enabled(db,on):
    if type(on) is not bool:raise ValueError('expected boolean')
    # Additive beside old profiles; no migration is needed at read-time.
    db.execute("""create table if not exists local_rhythm (
                  peer integer primary key references contacts(id))""")
    if on:
        db.execute('insert or ignore into local_rhythm select id from contacts where active=1')
    else:
        db.execute('delete from local_rhythm where peer in (select id from contacts where active=1)')
    if enabled(db)!=on:raise ValueError('contact changed')

def history(db,choice):
    """Only visible, confirmed pairs with the same contact and same action.
    Never bridge a withdrawal; never read the last reply's as-yet-unconfirmed
    follow-up into its own fit. The separate observed query is not a sample.
    """
    cache=[];last=[]
    rows=db.execute("""select meta,excluded from current_events where kind='turn'
                       order by id desc limit 193""")
    newer=None
    for pos,(raw,hidden) in enumerate(rows):
        if hidden:
            if pos==0:return [],False
            newer=None
            continue
        m=json.loads(raw)
        visible=(m.get('creditKind')=='local' and not m['obligation']
                 and m['chosen']==choice and m.get('formRead'))
        # Never train the read on a form it already helped choose, including
        # recommendations that agreed with the independent initial ranking.
        used=visible and m['formRead']['prefer'] is not None and not m['formRead']['rest']
        if visible and len(last)<2:last.append(bool(used))
        if (visible and not used and newer is not None and newer['contacts']==m['social']['contacts']+1
            and newer['observed'] is not None):
            cache.append((m['formRead']['asked'],newer['observed']))
            if len(cache)>=LIMIT:break
        newer=m['social']
    return cache[::-1],any(last)

_LITERAL=re.compile(r'「([^「」\r\n]+)」')


def _wording_key(lines):
    """If every variant copies the same passage, its *content* is not a
    stylistic alternative. Keep the actual forms unchanged for display,
    equality, receipt checks and duplicate avoidance.
    """
    quotes=[_LITERAL.findall(q) for q in lines]
    if not quotes or not quotes[0] or any(group!=quotes[0] for group in quotes):
        return lines
    return tuple(sorted(_LITERAL.sub('「…」',q) for q in lines))


class Choice:
    """Tie-break among the *already acceptable* phrasings of a single action.
    The body budget, stop/listen requests and the repetition guard come first.
    A non-selected draft may be scored locally but is never recorded.
    """
    def __init__(self,db,mode,observed,serial=None):
        self.db=db
        self.mode=mode
        self.observed=observed
        self.serial=serial
        self.report=None
        self.selected=None
        self.offered=()
        self.original=None
    def choose(self,original,available):
        if original not in available:raise ValueError('not a candidate')
        self.offered=tuple(sorted(available))
        if len({asked(q) for q in available})<2:return original
        if self.serial is not None:
            # A strict cycle of four variants can phase-lock to the
            # no-consecutive-questions rule. Offset this local tie only,
            # without looking at any attitudes, names or later measurements.
            # A canceled draft, the off control and a retry see the same rank.
            # Both motor slots must get the same initial answer whenever
            # their realization pool is shared. Mode is not a random seed.
            key=json.dumps([self.serial,_wording_key(self.offered)],ensure_ascii=False).encode()
            bucket=int.from_bytes(hashlib.sha256(key).digest()[:8],'big')
            original=available[bucket%len(available)]
        self.original=original
        if enabled(self.db):
            samples,rest=history(self.db,self.mode)
            read=estimate(samples,self.observed)
        else:
            # Only the observed form is retained; no associative lookup.
            rest=False
            read=dict(prefer=None,count=0,held=0,ready=False)
        # Two later eligible opportunities in this mode stay unassisted.
        preferred=None if rest else read['prefer']
        # A recommendation is about the question mark, not the identity of
        # the variant. Agreement must preserve the initial wording byte for
        # byte or it would produce a fictitious flip and an invalid snapshot.
        selected=(original if preferred is None or preferred==asked(original)
                  else next(s for s in available if asked(s)==preferred))
        self.report=dict(**read,rest=rest,asked=asked(selected),initial=asked(original),changed=selected!=original)
        self.selected=selected
        return selected
    def committed(self,line):
        return self.report if self.selected==line else None
    def initial(self,line):
        return self.original if self.selected==line and self.original is not None else line
