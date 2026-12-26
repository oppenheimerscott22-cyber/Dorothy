"""Contact-specific evidence between the social learner and the motor policy.

Neither display names, affect terms nor external channel material may enter
the policy. A next encounter reveals the preceding forecast error for one
person. Only voluntarily executed actions can supply evidence of association.
This is a correlation, not a utility score.
"""
import json, math, secrets, re
import numpy as np
from providers import must, clean
from episodes import norm
from action_evidence import eligible

SCHEMA = """
CREATE TABLE contacts (
 id INTEGER PRIMARY KEY, label TEXT UNIQUE NOT NULL COLLATE NOCASE, active INTEGER NOT NULL CHECK(active IN (0,1)));
CREATE UNIQUE INDEX active_contact ON contacts(active) WHERE active=1;
INSERT INTO contacts VALUES(1,'对话者 1',1);
CREATE TABLE words (
 event INTEGER NOT NULL REFERENCES events(id), domain TEXT NOT NULL CHECK(domain IN ('moment','bond')),
 name TEXT NOT NULL, PRIMARY KEY(event,domain,name));
CREATE INDEX words_by_name ON words(domain,name,event);
CREATE VIEW current_events AS
 SELECT e.* FROM events AS e JOIN contacts AS c ON e.peer=c.id WHERE c.active=1;
CREATE VIEW current_notes AS
 SELECT n.* FROM notes AS n JOIN contacts AS c ON n.peer=c.id WHERE c.active=1;
CREATE INDEX context_stream ON events(peer,kind,id);
"""

def active_id(db):
    row=db.execute('select id from contacts where active=1').fetchone()
    must(row,'请先恢复当前对话对象。')
    return row[0]

def switch(db,q):
    op=q.get('kind')
    must(op in ('rename','add','select'),'未知的对话对象操作。')
    ident=active_id(db)
    if op=='select':
        target=q.get('id')
        must(type(target)==int and 0<target<2**48 and db.execute(
            'select 1 from contacts where id=?',(target,)).fetchone(),'没有这个对话对象。')
        if target==ident:return '当前就是这个对话对象。'
    else:
        label=clean(q.get('name'),24)
        must(label and label.isprintable(),'请填写一个简短的本地代号。')
        must(not db.execute('select 1 from contacts where label=?',(label,)).fetchone(),'这个代号已经用过了。')
        if op=='rename':
            db.execute('update contacts set label=? where id=?',(label,ident))
            return '只改了本地代号，未改变关系或经历。'
        must(db.execute('select count(*) from contacts').fetchone()[0]<64,'已达此档案的 64 个对话对象上限。')
        target=db.execute('insert into contacts(label,active) values(?,0)',(label,)).lastrowid
    db.execute('update contacts set active=0 where id=?',(ident,))
    db.execute('update contacts set active=1 where id=?',(target,))
    db.execute('update preferences set enabled=0,share=0')
    return '已切换对话对象。语言协作和共享已关闭。'

def names(db):
    return [dict(id=i,name=n,active=bool(a)) for i,n,a in db.execute(
        'select id,label,active from contacts order by id')]

def title(db,q):
    """Attaching/removing a caption is not a teaching or action event."""
    i=q.get('id')
    domain=q.get('domain')
    word=clean(q.get('name'),18)
    must(type(i)==int and 0<i<2**62 and domain in ('moment','bond')
         and word and word.isprintable() and not any(x in word for x in '\t<>:"|/\\'),
         '用简短的词描述，不要填入网址或指令。')
    row=db.execute("select meta from current_events where id=? and kind='turn' and excluded=0",(i,)).fetchone()
    must(row,'只能为当前对象未排除的相处经历添加描述。')
    if q.get('remove') is True:
        db.execute("delete from words where event=? and domain=? and name=?",(i,domain,word))
        return '已取消描述，没有改写当时的反应。'
    must(domain!='bond' or json.loads(row[0])['social']['count']>0,'至少再相处一次，才有同一个对象的前后对照。')
    must(db.execute('select count(*) from words where event=?',(i,)).fetchone()[0]<8,
         '这段经历已有 8 个描述。')
    db.execute('insert or ignore into words values(?,?,?)',(i,domain,word))
    return '已记录你的描述。它不会指定她的反应，也不代表她认同这个称呼。'

def paired_evidence(db,now,window=96,*,examples=None):
    """Chronological within-contact pairs. Never bridge a redacted turn.
    The observation belongs to the PRECEDING receipt, not to the current
    decision. Omit energy and load (read elsewhere).
    """
    columns="id,utterance" if examples is not None else "NULL,NULL"
    rows=db.execute(f"""select meta,excluded,{columns} from current_events where kind='turn'
                      order by id desc limit ?""",(window,))
    banks=[[],[]]
    observed=now['observed']
    usable=True
    for raw,hidden,idx,words in rows:
        m=json.loads(raw)
        if usable and not hidden and eligible(m) and observed is not None:
            banks[m['chosen']].append(observed[2:])
            if examples is not None:
                examples.append((idx,words,m['social']['expected'][2:],observed[2:]))
        usable=not hidden
        observed=m['social']['observed']
    if examples is not None:examples.reverse()
    return banks

def linkage(groups,preview,*,adapt=True,audit=None):
    """Balanced contrast. With no contrast, a one-sided history or no
    confidence the correction is zero. Swapping action names flips the sign.
    """
    n=min(map(len,groups))
    if n<2 or not preview['confidence']:return 0.
    mu=[]
    uncertainty=0.
    support=float(n)
    changes=[]
    for bank in groups:
        x=np.array(bank,'d')
        if x.shape!=(len(bank),4) or not np.isfinite(x).all():raise ValueError('peer measurements')
        if adapt:
            from horizon import estimate
            center,extra,effective,changed=estimate(x)
            support=min(support,effective)
            mu.append(center)
            uncertainty+=extra
            changes.append(changed)
        else:
            mu.append(x.mean(0))
            uncertainty+=np.square(x-mu[-1]).sum()/(len(x)*(len(x)-1))
    direction=mu[0]-mu[1]
    if audit is not None:audit.update(support=support,changes=changes,contrast=direction.tolist())
    z=np.array(preview['expected'][2:],'d')-.5*(mu[0]+mu[1])
    variance=np.square(np.array(preview['sigma'][2:],'d')).sum()
    denom=math.sqrt(float((direction@direction+uncertainty)*(z@z+variance)))
    if not math.isfinite(denom):raise ValueError('nonfinite peer evidence')
    if denom<1.e-12:return 0.
    return float(np.clip(direction@z/denom,-1.,1.))*preview['confidence']*support/(support+1.)

def tilt(p,amount):
    if not 0.<=p<=1. or not -1.<=amount<=1.:raise ValueError('invalid motor probability')
    if amount==0. or p in (0.,1.):return float(p)
    return float(p/(p+(1.-p)*math.exp(-2.*amount)))

def begin(db,person,serial,cue,before,allowed,text,at,uniform):
    peer=active_id(db)
    s=person.social.preview(str(peer),text,before,at)
    examples=[] if len(allowed)>1 else None
    history=paired_evidence(db,s,examples=examples)
    trace={}
    # The base preview remains immutable. The text read can change the
    # existing association only, never vote on an action independently.
    context={};bound=None
    conditioned=lexical=s
    if examples is not None and min(map(len,history))>=2:
        from binding_read import estimate
        read=estimate(examples,text,s['expected'][2:])
        context=read.pop('lexical')
        if any(context['weights']):
            lexical=dict(s,expected=s['expected'][:2]+context['prediction'])
        conditioned=lexical
        if read['bound']:
            bound=read
            if any(read['weights']):
                conditioned=dict(s,expected=s['expected'][:2]+read['prediction'])
    effect=linkage(history,conditioned,audit=trace) if len(allowed)>1 else 0.
    lexical_shift=effect if conditioned is lexical else linkage(history,lexical)
    plain=lexical_shift if lexical is s else linkage(history,s)
    u=secrets.SystemRandom().random() if uniform is None else float(uniform)
    if not 0.<=u<1.:raise ValueError('invalid draw')
    # u < tilt(p, d) iff tilt(u, -d) < p. Reuse the original sampler and
    # the exact receipt. Do not run a second model or overwrite its action.
    q=min(tilt(u,-effect),math.nextafter(1.,0.))
    ticket,m=person.begin(serial,cue,before,allowed=allowed,uniform=q)
    raw=m['full_p0']
    p=tilt(raw,effect)
    actual=tilt(m['prob'][0],effect)
    without_context=tilt(m['prob'][0],plain)
    if bound is not None:
        # One receipt, one neural draw, two observational ablations.
        without_binding=tilt(m['prob'][0],lexical_shift)
        m.update(binding=bound,noBindingP0=without_binding,noBindingChoice=int(u>=without_binding))
    erase=tilt(m['erased_p0'],effect)
    near=tilt(m['nearP0'],effect)
    if int(u>=actual)!=m['chosen'] and abs(u-actual)>1e-12:raise ValueError('coupled choice mismatch')
    m.update(social=s,peer=peer,peerShift=effect,voluntary=list(map(len,history)),horizon=trace,
             motif=context,noMotifP0=without_context,noMotifChoice=int(u>=without_context),
             noPeerP0=m['prob'][0],noPeerChoice=int(u>=m['prob'][0]),nearP0=near,full_p0=p,
             erased_p0=erase,full_choice=int(u>=p),prob=[actual,1.-actual],erased_choice=int(u>=erase))
    return ticket,m

def observed(person,m,text,at,post,reply):
    result=person.social.observe(str(m['peer']),text,m['sensors'],m.get('inputAt',at),
                                 post,reply,delivered_at=at)
    if result!=m['social']:raise ValueError('counterfactual state leak')

def signature(meta,domain):
    """Continuous state BEFORE anyone can name it. Body/forecast/surprises
    on one timescale, contact-specific predictions and drift on the other.
    """
    s=meta['social']
    if domain=='bond':return np.array(s['features'],'d')
    body=meta['sensors']
    return np.array([*body[:6],body[11],*np.tanh(8.*np.asarray(meta['expected'])),
                     *s['error'],*s['features'][:6]],'d')

def recurrence(rows,domain):
    """Nearest states within one person's history. Multiple, even conflicting
    terms are allowed. One label is never sufficient to name a state family.
    """
    if len(rows)<4:return [],[]
    x=np.stack([signature(m,domain) for i,m,words in rows])
    if not np.isfinite(x).all():raise ValueError('invalid signature')
    if domain=='bond' and (not rows[0][1]['social']['count'] or not np.any(x[0])):return [],[]
    scale=np.maximum(.1,x[1:].std(0))
    dist=np.sqrt(np.square((x[1:]-x[0])/scale).mean(axis=1))
    med=float(np.median(dist))
    similar=[]
    notes={}
    for j in np.argsort(dist,kind='stable')[:6]:
        if med<=1.e-10 or dist[j]>=med:break
        i,m,words=rows[1+int(j)]
        if domain=='bond' and not m['social']['count']:continue
        similar.append(int(i))
        for key,name in words:
            if key==domain:notes.setdefault(name,[]).append(int(i))
    # A ubiquitous term is not distinctive evidence, and a caption on the
    # current observation is expressly left out. Compare with the other
    # available states of this SAME contact, never with another speaker.
    other=[set(name for key,name in labels if key==domain)
           for i,m,labels in rows[1:] if i not in similar and
           (domain!='bond' or m['social']['count'])]
    suggestions=[]
    for k,v in notes.items():
        count=len(set(v))
        if count<2 or not other:continue
        elsewhere=sum(k in labels for labels in other)
        if count*len(other)<=elsewhere*len(similar):continue
        suggestions.append(dict(name=k,ids=v,support=count,background=elsewhere,others=len(other)))
    return similar,suggestions[:6]

def detail(db):
    import reverberation
    items=db.execute("""select id,meta from current_events where kind='turn' and excluded=0
                        order by id desc limit 96""").fetchall()
    if not items:return dict(count=0,rows=[],matches={},similar={},patterns={})
    labels={}
    for i,d,name in db.execute("""select w.event,w.domain,w.name from words w
                       join current_events e on e.id=w.event where e.excluded=0 and e.id>=?
                       order by w.event,w.rowid""",(items[-1][0],)):
        labels.setdefault(i,[]).append((d,name))
    rows=[(i,json.loads(m),labels.get(i,[])) for i,m in items]
    matches,similar={},{}
    for d in ['moment','bond']:
        similar[d],matches[d]=recurrence(rows,d)
    patterns={d:reverberation.resolve(rows,d,signature) for d in ('moment','bond')}
    latest=rows[0][1]
    social=latest['social']
    return dict(count=social['contacts'],reviewed=len(rows),matches=matches,similar=similar,patterns=patterns,
                current=rows[0][0],recent=latest,rows=[dict(id=i,words=[dict(domain=d,name=v) for d,v in names])
                    for i,_,names in rows if names])

def wording(db,text):
    """Route the question locally. Its proposed labels never become a caption."""
    from personal_questions import classify
    kind=classify(text)
    if not kind:return
    data=detail(db)
    if not data['count']:
        return ('我现在还没有能回看的相处记录。我们会成为什么样的关系，还说不准。' if kind=='bond'
                else '我还没有能拿来对照的经历，现在说不准是什么感受。')
    hits=data['matches'][kind]
    if hits:
        # The user's current vocabulary can order already supported examples,
        # but can never create support, set a label or override an observation.
        query=norm(text)
        h=next((r for r in hits if norm(r['name']) in query),hits[0])
        ids='、'.join('#'+str(i) for i in h['ids'][:2])
        other=next((r for r in hits if r['name']!=h['name']),None)
        add=('相似的时候你也用过「'+other['name']+'」。' if other else '')
        ending='这还不能替我们确定关系。' if kind=='bond' else '我还说不准这次是不是一样。'
        return '上一次和你说话时，有些地方像以前。你在 '+ids+' 里用过「'+h['name']+'」。'+add+ending
    signals=data['patterns'][kind]['axes']
    if signals:
        s=signals[0]
        a=('精力变化','负荷变化','话题重合度','再次交谈的间隔','连续交谈的频率','输入量变化')[s['feature']]
        ids='、'.join('#'+str(i) for i in s['examples'][:2])
        return ('前面有几次和上次很像，比如 '+ids+'。我的预期里，变化比较明显的线索是'+a+
                ('偏高。' if s['sign']>0 else '偏低。')+'我还没给这种变化取名字，也不确定下次会不会一样。')
    near=data['similar'][kind]
    if near:
        return (f'我想起了经历 #{near[0]}。那次和上次相处有些地方很像。'+
                ('光凭这点，还说不清我们是什么关系。' if kind=='bond' else '我还没找到贴切的词来形容。'))
    return ('我们说过的话，我想放在一起慢慢看。现在还说不准这段关系是什么。' if kind=='bond'
            else '我还分不清这只是刚才那一刻的变化，还是以前也出现过。先不给它取名吧。')
