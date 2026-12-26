"""Personal episodic recall. Only the speaker's words can become a quoted
memory. No machine-generated replies, inferences or traits become source facts.
"""
import collections, math, unicodedata, re, json, hashlib
from datetime import datetime
from action_evidence import eligible
from providers import visible, must

def norm(text):return unicodedata.normalize('NFKC',text).casefold()
def cut(s,n=56):
    s=' '.join(s.split())
    return s if len(s)<=n else s[:n-1]+'…'

def grams(text):
    s=norm(text)[:4000]
    words=re.findall(r'[\u3400-\u9fff]+|[a-z0-9]+',s)
    out=set()
    for w in words:
        if w.isascii() or len(w)<2:out.add(w)
        else:out.update(w[i:i+2] for i in range(len(w)-1))
    return out

def distance(a,b):
    return len(a&b)/math.sqrt(max(1,len(a)*len(b)))

def day(t):return datetime.fromtimestamp(t).strftime('%m月%d日')
def date(t):return datetime.fromtimestamp(t).strftime('%Y-%m-%d %H:%M')

# Short Chinese imperatives can be exactly as long as personal names.
# Restrict this extra disambiguation to bare "叫" constructions: deliberate
# quotes, '/name' and explicit '我的名字是' retain their own syntax.
_CALLEE = re.compile(
    r'(?:[哥姐弟妹叔伯姑姨爷奶舅婶]{2}|阿姨|外婆|外公|儿子|女儿|父亲|母亲|邻居|'
    r'师傅|师父|同桌|护士|护工|前台|保洁|保姆|维修工|店员|助理|经理|跑腿|快车|专车)')
_CALL_TASK = re.compile(
    r'(?:回[家去校来屋]|进[门来屋]|出[去来]|上[车楼班学课台]|下[车楼班学课台]|离开|开车|停车|'
    r'修[车理灯门]|修水管|修电脑|搬[家走开]|送[餐水货饭]|接[我人送]|让路|等[等我人]|'
    r'交(?:作业|卷|钱|费)|值班|开会|起立|坐下|闭嘴|签[名字]|排队|跑步|收拾|安静|回话|'
    r'唱歌|跳舞|洗[碗衣澡]|还[书钱]|加班|请假|做饭|收钱|送货|集合|出发|背书|读书|'
    r'回电|回信|回消息|接电话|起床|上床|睡吧|放学|回房|关[门窗灯]|开[窗灯])$')


def name_declaration(text):
    """'叫' also means summon, tell, order food or hail a car. Ambiguous
    narration must not replace a prior nickname or exclude its receipt.
    A deliberately quoted or delimited nickname can be longer than 4 Hanzi.
    """
    match=re.fullmatch(r'(?:请?记住[：:,， ]*)?(我叫|我的名字是|我的名字叫|以后请?叫我|请叫我|叫我|/name)([：: ]*)(.{1,26})',text)
    if not match:return None
    prefix,space,raw=match.groups()
    if prefix=='/name' and not space:return None
    name=raw.strip()
    quoted=bool(name) and (name[0],name[-1]) in [('“','”'),('「','」'),('"','"'),('‘','’')]
    if quoted:name=name[1:-1].strip()
    if not re.fullmatch(r'[\w· \-]{1,24}',name) or not any(c.isalpha() and visible(c) for c in name):return None
    if re.search('什么|啥|吗|怎么|不是|叫什么|的时候|是吧|能不能|叫我|干嘛|哪个|来着|对不对',name):return None
    if prefix=='/name' or quoted:return name
    if name in ('保密','秘密','个人隐私','个秘密','一个秘密','不能说','不告诉你','个谜','个代号'):return None
    if re.search('以后|一起|起床|睡觉|吃饭|喂食|醒醒|还是|之前|刚才|再说|别忘|一下|一声|昨[天晚]|明[天早晚]|今天|现在|等会|晚上|上午|下午',name):return None
    if prefix in ('我叫','叫我','请叫我','以后叫我','以后请叫我'):
        task=_CALL_TASK.search(name)
        if task and (task.start() or prefix!='我叫'):return None
        if prefix=='我叫' and _CALLEE.match(name):return None
        if re.match(r'(?:了|个|过|着|醒|起来|外卖|快递|出租|代驾|网约|辆|一[个位辆份下]|同学|老师|朋友|同事|爸|妈|家人|司机|服务员|你|我|他|她|它|人家|别人|咱|大家|谁|什么)',name):return None
        if re.search(r'帮|去|找|带|别|来[吧啊呀]?$|告诉|过来|回来|准备|发给|拿|交给|给|买|明早|打车|起名|不要|吃|喝|出门|打扫|开门|起身|打电话|做|看|在|打|写|叫|怎么办|[了过着么呢吧]$',name):return None
        if name in ('车','餐','人','服务','救护车','警察','医生','保安','货拉拉','滴滴','奶茶','披萨','咖啡','外送','早点','一下子'):return None
        if not space and re.search(r'[\u3400-\u9fff]',name):
            if len(name)>4 or ' ' in name:return None
    return name

def category(t):
    """Explicit, conservative first-person declarations only. Last correction wins."""
    t=t.strip().rstrip('。.！!')
    if not t or any(x in t for x in ('?','？','如果','假如','比如','假设','我不是','我不叫','他说','她说')):return None
    name=name_declaration(t)
    if name:return 'name',name
    z=re.fullmatch(r'(?:请|帮我)?(?:记住|记下|记一下|记得[：:])[：:,， ]*(.{1,280})',t,re.S)
    if z and not z[1].startswith(('我吗','吗','不','什么','了','我叫什','之前')):
        value=' '.join(z[1].split())
        if visible(value):return 'note:'+hashlib.sha256(value.encode()).hexdigest()[:20],value
    return None

def note_text(kind,value):
    if kind=='name':return '称呼：'+value
    if kind.startswith('history:'):return '历史原话（不是设置称呼）：'+value
    return value

def manual_item(i,utterance):
    # Starring a passage in the history view is not a fresh declaration.
    item=category(utterance)
    key='history:' if item and item[0]=='name' else 'manual:'
    return key+str(i),cut(utterance,280)

def evidence(db,text):
    """Incremental two-bucket assignment. A cue names a region, never a person or role.
    A fixed working set bounds cost; older exact matches and saved notes remain searchable.
    """
    key=grams(text)
    records=db.execute("""SELECT id,ts,utterance,cue,pinned,cycles FROM current_events
                           WHERE kind='turn' AND excluded=0 ORDER BY id DESC LIMIT 240""").fetchall()
    current={r[0]:r for r in records}
    for r in db.execute("""SELECT id,ts,utterance,cue,pinned,cycles FROM current_events
                           WHERE kind='turn' AND excluded=0 AND pinned=1 ORDER BY id DESC LIMIT 240"""):
        current[r[0]]=r
    # Retrieve even old, unpinned material by longest fragments. Bound both scan and output.
    fragments=sorted((w for w in key if len(w)>1),key=lambda x:(-len(x),x))[:5]
    if fragments:
        sql="SELECT id,ts,utterance,cue,pinned,cycles FROM current_events WHERE kind='turn' AND excluded=0 AND ("
        sql+=' OR '.join(['instr(utterance,?)>0']*len(fragments))+') ORDER BY id DESC LIMIT 64'
        for r in db.execute(sql,fragments):current[r[0]]=r
    scored=[]
    clusters=[[],[]]
    for i,ts,body,c,pinned,cycles in current.values():
        a=distance(key,grams(body))
        clusters[c].append(a)
        if a>0:
            score=a*(1.+.16*pinned+.04*math.log1p(min(16,cycles)))
            scored.append((score,i,ts,body,pinned))
    scores=[sum(sorted(c,reverse=True)[:3])/min(3,len(c)) if c else 0. for c in clusters]
    # If neither region has evidence, occupy the less represented one.
    cue=(int(scores[1]>scores[0]) if scores[1]!=scores[0] else int(len(clusters[0])>len(clusters[1])))
    scored.sort(reverse=True)
    overlap=max((max(c,default=0) for c in clusters),default=0)
    related=[dict(id=i,ts=t,quote=cut(u,140),pinned=bool(p)) for s,i,t,u,p in scored[:4] if s>=.19]
    return cue,overlap,related

def save_note(db,i,item):
    if not item:return
    k,v=item
    prev=db.execute('select src,v from current_notes where k=?',(k,)).fetchone()
    if prev and prev[0]!=i:
        # The current index can move. An earlier receipt, its captions and
        # both adjacent measurements do not become invalid on repetition.
        db.execute('delete from notes where src=?',(prev[0],))
        db.execute('update events set pinned=0 where id=?',(prev[0],))
        if k=='name' and v!=prev[1]:
            # Retire previous declarations of this name, not mentions,
            # other contacts or passages deliberately kept as history.
            # Hide their annotations too, until explicitly restored.
            prior=db.execute("""select id,utterance from current_events where
                id<? and kind='turn' and excluded=0 and pinned=0 and instr(utterance,?)>0""",
                (i,prev[1])).fetchall()
            db.executemany('update events set excluded=1 where id=?',
                [(j,) for j,t in prior if j==prev[0] or category(t)==('name',prev[1])])
    db.execute('insert or replace into notes(k,v,src,peer) select ?,?,id,peer from current_events where id=?',(k,v,i))
    db.execute('update events set pinned=1,excluded=0 where id=?',(i,))

def pinned(db,n=24):
    return [dict(id=i,ts=t,quote=note_text(k,v)) for i,t,k,v in db.execute(
        'select src,ts,k,v from current_notes join events on src=events.id where excluded=0 order by src desc limit ?',(n,))]

def edit(db,i,op):
    row=db.execute("select utterance,pinned,excluded from current_events where id=? and kind='turn'",(i,)).fetchone()
    if not row:raise ValueError('entry')
    if op=='include':
        if row[2]:db.execute('update events set excluded=0 where id=?',(i,))
        return
    must(op not in ('pin','unpin') or not row[2],'这条经历已排除，请先恢复回忆。')
    if op=='pin':
        if not row[1]:save_note(db,i,manual_item(i,row[0]))
        return
    must(op in ('unpin','exclude'),'未知的经历操作。')
    db.execute('delete from notes where src=?',(i,))
    if op=='exclude':db.execute('delete from words where event=?',(i,))
    db.execute('update events set pinned=0,excluded=? where id=?',(int(op=='exclude'),i))

def timeline(db,key='',filter='all',before=0,n=65):
    clauses=['id<?',"(kind!='turn' or peer=(select id from contacts where active=1))"]
    vals=[before or 2**62]
    if key:
        clauses.append('(instr(lower(utterance),lower(?)) or instr(lower(response),lower(?)))')
        vals.extend([key,key])
    if filter=='pins':clauses.append('pinned=1')
    if filter=='chat':clauses.append("kind='turn'")
    if filter=='care':clauses.append("kind!='turn'")
    if filter=='hidden':clauses.append('excluded=1')
    sql="""SELECT id,kind,ts,utterance,response,meta,pinned,excluded,cycles
           FROM events WHERE """+' AND '.join(clauses)+' ORDER BY id DESC LIMIT ?'
    out=[]
    for i,k,t,u,r,m,p,x,c in db.execute(sql,[*vals,n+1]):
        meta=json.loads(m)
        labels=[dict(domain=domain,name=name) for domain,name in db.execute(
            'select domain,name from words where event=? order by rowid',(i,))]
        out.append(dict(id=i,kind=k,ts=t,stamp=date(t),text=u,reply=r,pinned=bool(p),excluded=bool(x),
                          labels=[] if x else labels,parked=bool(x and labels),
                          contacts=meta.get('social',{}).get('contacts',0),
                        cycles=c,mode=meta.get('chosen',-1),creditKind=meta.get('creditKind',''),
                        via=meta.get('via',''),sources=meta.get('sources',[])))
    return dict(items=out[:n],more=len(out)>n)

def trend(db):
    """A description with sample sizes, not a point score for a moral trait."""
    rows=db.execute("select id,meta from current_events where kind='turn' and excluded=0 order by id desc limit 64").fetchall()
    if not rows:return {'recent':[],'counts':[0,0],'changes':0,'peerChanges':0,'motifReads':0,'motifChanges':0,'possible':0,'constrained':0,'same':0,'single':0,'audit':{},'free':{}}
    metas=[json.loads(s) for _,s in rows]
    autonomous=[q for q in metas if eligible(q)]
    counts=[sum(q['chosen']==c for q in autonomous) for c in [0,1]]
    forced=sum(bool(q['obligation']) for q in metas)
    same=sum(q.get('creditKind')=='same' for q in metas)
    forms=[q['formRead'] for q in autonomous if q.get('formRead')]
    current=next((r for r in forms if r['prefer'] is not None and not r['rest']),None)
    return dict(recent=[round(q['prob'][0],5) for q in reversed(autonomous[:28])],
                counts=counts,changes=sum(q['full_choice']!=q['erased_choice'] for q in autonomous),
                peerChanges=sum(q['chosen']!=q['noPeerChoice'] for q in autonomous),
                motifReads=sum(any(q.get('motif',{}).get('weights',[])) for q in autonomous),
                motifChanges=sum(q.get('noBindingChoice',q['chosen'])!=q.get('noMotifChoice',q['chosen']) for q in autonomous),
                bindingReads=sum(any(q.get('binding',{}).get('weights',[])) for q in autonomous),
                bindingChanges=sum(q['chosen']!=q.get('noBindingChoice',q['chosen']) for q in autonomous),
                bindingSeen=sum('binding' in q for q in autonomous),
                possible=len(autonomous),constrained=forced,same=same,
                single=len(metas)-len(autonomous)-forced-same,audit=metas[0],
                forms=dict(eligible=len(forms),reads=sum(r['prefer'] is not None and not r['rest'] for r in forms),
                           changes=sum(r['changed'] for r in forms),last=current),
                free=autonomous[0] if autonomous else {})

def pattern_report(db):
    t=trend(db)
    if t['possible']<4:return '现在可以自由选择的经历还太少，我先不把这几次反应当成习惯。'
    p=sum(t['recent'])/len(t['recent'])
    return (f'最近 {len(t["recent"])} 次能自己选怎么回应时，我先听你说的平均概率是 {p:.0%}。'
            f'最近 {t["possible"]} 次里，如果暂时不读已巩固的记忆，用同一个随机数，'
            f'会有 {t["changes"]} 次选得不一样。这还不是固定的性格。')
