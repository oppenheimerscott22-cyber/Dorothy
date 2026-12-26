"""Anonymous, contact-local contrast of two observed events.

An event description is not a verdict about its actor. If an account names
which participant a later clause refers to, learn a signed *difference* from
the two descriptions. The sign is a coordinate convention; swapping the
descriptions negates the feature. Only the following observed encounter can
teach a direction. No latent defaults, third-party service or saved names.
"""
from __future__ import annotations
import math,re,unicodedata
from collections import Counter
import numpy as np
from reference_scope import bind
import motif

MINIMUM=30
WINDOW=motif.WINDOW
LOW=motif.LOW

def _plain(s):
    return ''.join(c for c in unicodedata.normalize('NFKC',s).casefold() if c.isalnum())

_UNCERTAIN=re.compile(r'["“”‘’「」『』!?！？]|听说|据说|可能|据称|转述|假如|如果|以为|好像|怀疑|未必|没(?:有)?改|不改|不打算|'
                      r'是否|打算|计划|准备|商量|讨论|提议|建议|考虑|要不要|愿意|同意|想要|希望|犹豫|拒绝|反对|'
                      r'取消|被迫|阻止|禁止|劝|假设|也许|大概|预计|承诺|声称|提出|要求|打听|询问|请求|尝试|正在|没有|不想|尚未|否认')
_SWAP=re.compile(r'不是[^,;]{1,32},?(?:而是|其实是|实际是)([^,;]{1,40})$')
_FINAL=re.compile(r'(?:更正为|纠正为|改为|换成了?|改成了?|改选了?|改报了?|变更为|最终定为)([^,;]{1,40})$')
_CHANGE=re.compile(r'更正为|纠正为|改为|换成|改成|改选|改报|变更为|最终定为|而不是|不是.{1,32}而是')
_SUSPEND=re.compile(r'没|不|未|无|别|勿|应|要|能否|允许|何时|可以|可否|想|或|拟|考虑|会|问|说|可能|得|让|请|先别|有待|等到|待定|试图')

def _unclear_change(t):
    if not _CHANGE.search(t):return False
    if _UNCERTAIN.search(t):return True
    m=_FINAL.search(t)
    if m:
        prefix=t[:m.start()]
        return bool(_SUSPEND.search(prefix) or _CHANGE.search(prefix)
                    or re.search(r'(?:吗|么|吧|呢|好不好|的话|再说)$',m[1]))
    return False

def _assertion(s):
    """Distinguish the currently asserted event from the withdrawn one.
    Operates on feature construction alone, never edits a quoted source.
    Leave ambiguous negations and quoted or conditional reports intact.
    """
    t=unicodedata.normalize('NFKC',s).strip()
    if _UNCERTAIN.search(t) or _unclear_change(t):return t
    if t.count('不是')==1 and t.count('而不是')==1:
        a,b=t.split('而不是')
        if a and b and not re.search('没|不|未|否认|无意',a):return a.rstrip(' ,')
    if t.count('不是')==1 and (m:=_SWAP.search(t)):
        if not re.search('没|不|未|否认',t[:m.start()]):return m[1]
    if (m:=_FINAL.search(t)) and not re.search('没|不|未|否认|打算|考虑|要不要',t[:m.start()]):
        return m[1]
    return t

def _feature(events):
    """Subtract before normalization. A common phrase cannot carry a vote."""
    # Even a correctly *preserved* modal word can share many n-grams
    # with a completed change. Do not borrow its contrast or the opposing
    # actor's contrast at all when completion is unclear.
    surface=tuple(unicodedata.normalize('NFKC',s).strip() for s in events)
    if any(_unclear_change(s) for s in surface):return {}
    a,b=(_plain(_assertion(s)) for s in surface)
    if not a or not b or a==b:return {}
    # Decline to clip either the beginning (scope) or the end (correction).
    if max(len(a),len(b))>280:return {}
    features={}
    for width in (1,2,3,4):
        def chunks(text):
            return (text[i:i+width] for i in range(len(text)+1-width))
        delta=Counter(chunks(a))
        delta.subtract(chunks(b))
        energy=math.sqrt(sum(x*x for x in delta.values()))
        if energy:
            for token,x in delta.items():
                if x:features[(width,token)]=x/energy
    features[0,a]=1./math.sqrt(2.)
    features[0,b]=-1./math.sqrt(2.)
    return features

def _gram(seq):
    """Dot products in the union of observed coordinates. No IDF or fit on
    the full corpus. A new query cannot alter the historical principal minor.
    """
    n=len(seq)
    counts=Counter(key for row in seq for key in row)
    # Ignore singleton coordinates only in cross-products; each row norm
    # still includes them. This bounds memory and avoids future vocabulary
    # leaking into old feature norms.
    index={k:j for j,k in enumerate(k for k in counts if counts[k]>1)}
    x=np.zeros((n,len(index)))
    for i,row in enumerate(seq):
        mag=math.sqrt(math.fsum(c*c for c in row.values()))
        if not mag:continue
        for k,value in row.items():
            if k in index:x[i,index[k]]=value/mag
    result=x@x.T
    np.fill_diagonal(result,1.)
    return np.clip(result,-1.,1.)

def _control(words,y):
    """Earlier unbound text forecast without access to its future observation.
    This stronger raw contrast and the raw physiological prior are vetoes
    only. The actual fallback is always the older gated motif read.
    """
    gram=motif._kernel(words)
    t=np.arange(len(words))
    decay=np.exp2(-np.abs(t[:,None]-t)/42.)
    return motif._forecast((.7+gram)*decay,y)

def _reversal(sim,y):
    """Stop using a previously sharp contrast when recent observations
    contradict it. Direction, center and magnitude come from older data.
    A future or unconfirmed observation never participates.
    """
    no=np.zeros(4,dtype=bool)
    matched=np.flatnonzero(np.abs(sim)>=.19)
    if matched.size<12:return no
    early,recent=matched[:-5],matched[-5:]
    same=early[sim[early]>0]
    other=early[sim[early]<0]
    if min(same.size,other.size)<3:return no
    left,right=np.median(y[same],0),np.median(y[other],0)
    center=(left+right)/2.
    effect=(left-right)/2.
    relation=np.sign(sim[recent,None])*(y[recent]-center)*np.sign(effect)
    reversed_=relation<-.22*np.abs(effect)
    return (np.abs(effect)>.008)&(reversed_.sum(0)>=3)

def _ambiguous_order(sim):
    """Ineligible evidence, not a new estimate.

    When every repeated contrast is identical up to orientation and its
    assignments repeat perfectly on a short timetable, swapping people
    and advancing the turn can encode the same information. Do not use a
    person's alleged effect to break a tie the data cannot resolve.
    """
    if len(sim)<MINIMUM or not np.all(np.abs(sim)>1.-1.e-9):return False
    turns=sim>0.
    return any(np.array_equal(turns[period:],turns[:-period])
               for period in range(2,9) if len(turns)>=4*period)

def estimate(examples,text,baseline):
    """Same chronological receipt tuple and ranges as motif.estimate().
    prediction falls back *exactly* to the lexical result. weights here
    measure the incremental event-identity read, not the lexical read.
    """
    history=examples[-WINDOW:]
    old=motif.estimate(history,text,baseline)
    query=bind(text)
    q=_feature(query) if query else {}
    result=dict(bound=bool(q),count=0,minimum=MINIMUM,weights=[0.]*4,
                prediction=old['prediction'].copy(),lexical=old,holdout=0,support=[0,0])
    if not q or len(history)<MINIMUM:return result
    positions=[];features=[]
    for i,(_,words,_,_) in enumerate(history):
        parsed=bind(words)
        if parsed and (value:=_feature(parsed)):
            positions.append(i);features.append(value)
    n=result['count']=len(positions)
    if n<MINIMUM:return result
    gram=_gram([*features,q])
    sim=gram[-1,:-1]
    support=[int(np.sum(sim>=.19)),int(np.sum(sim<=-.19))]
    result['support']=support
    # Do not infer that one actor or a frequently mentioned event is good.
    # Both assignments of the contrast must be represented in this person's
    # visible history, with some evidence recent enough to audit.
    if min(support)<3 or _ambiguous_order(sim):return result
    hold=np.arange(max(10,n-32),n)
    if min(np.sum(sim[hold]>=.19),np.sum(sim[hold]<=-.19))<2:return result
    _,words,base,y=zip(*history)
    y=np.asarray(y,'d');base=np.asarray(base,'d')
    Y=y[positions];B=base[positions]
    # Prefix-only KRR. Decay follows the actual encounter order, including
    # unbound sentences. The inverse is triangular: prediction i uses <i.
    times=np.array([*positions,len(history)])
    decay=np.exp2(-np.abs(times[:,None]-times)/24.)
    prediction=motif._forecast((1.3+gram)*decay,Y)
    clock=motif._forecast(1.3*decay,Y)[:-1]
    # Squaring the signed kernel retains event similarity but erases who
    # owned which event. Any improvement solely from subject matter must lose.
    unordered=motif._forecast((1.3+gram*gram)*decay,Y)[:-1]
    lexical=_control((*words,text),y)[positions]
    loss=np.square(prediction[:-1]-Y)
    # The best constant mix of the raw and text-only controls, evaluated
    # retrospectively, is deliberately optimistic. Its coefficients are
    # never used to predict, only to refuse an incremental association.
    def gain(idx):
        d=lexical[idx]-B[idx]
        alpha=np.clip(np.sum((Y[idx]-B[idx])*d,0)/np.maximum(1.e-12,np.sum(d*d,0)),0.,1.)
        oracle=B[idx]+alpha*d
        reference=np.minimum.reduce([np.mean(np.square(other-Y[idx]),0)
                                     for other in (oracle,clock[idx],unordered[idx])])
        return (reference-loss[idx].mean(0))/(reference+.0006)
    overall=gain(hold)
    first,last=np.array_split(hold,2)
    # The early and late checks evaluate still-unseen *at the time*
    # measurements. Do not justify an extrapolation by one recent point.
    safe=(overall>.14)&(gain(first)>.03)&(gain(last)>.03)&(gain(hold[-6:])>-.12)
    pause=(loss[-1]>np.square(B[-1]-Y[-1])*1.6+.015)&(loss[-1]>np.square(clock[-1]-Y[-1])+.012)
    weight=np.where(safe&~pause&~_reversal(sim,Y),np.clip(overall,0.,.85),0.)
    previous=np.asarray(old['prediction'],'d')
    new=np.clip(previous+weight*(prediction[-1]-previous),LOW,1.)
    result.update(holdout=len(hold),weights=weight.tolist(),prediction=new.tolist(),
                  contrast=overall.tolist(),candidate=prediction[-1].tolist())
    return result
