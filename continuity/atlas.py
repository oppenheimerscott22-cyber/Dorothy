"""A rebuildable, contact-local view over settled utterances. No second journal.

Only evidence (source ids & strength of overlap) enters the existing sensory path.
Neither labels, affect categories, action rewards nor a second model are defined here.
"""
from array import array
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
import hashlib
import math
import re

import episodes as ep
from providers import must, visible
from skills import checked_excerpt, private_value

DAY=86400
PAGE=7
CJK=re.compile(r"[\u3400-\u9fff]{3,}")
CHANNELS={None:"桌面","qq":"QQ","dy":"抖音"}
MODES=("all","strong","conflict","faded","changes","pins")
REQUEST=re.compile(r"^(?:回忆|查记忆|找记忆|搜索记忆)\s*[:：]\s*(.*)$",re.S)
REVISION=re.compile(r"^更正\s*(?:[#＃]\s*([1-9][0-9]{0,17}))?\s*[:：]\s*(.*)$",re.S)
RECALL=re.compile(r"^(?:你还记得|还记得|记不记得|翻一下记忆)(?:的|过)?\s*(.+?)(?:吗|呢|吧|呀)?[?？。!！]*$")
# Syntax for comparing *user-specified fields*. No dictionary of traits or values.
FACT=re.compile(r"^(?:请记住|记住|记下|记一下)?\s*[:：]?\s*我的([\w -]{1,20}?)(?:现在)?(?:是|改为|改成|[:：])\s*([^，,；;。?!？！\n]{1,90})$")
UNSURE=re.compile(r"假[如设]|如果|可能|好像|不是|并非|也许|听说|例如|比如|还是|或者|什么|[?？「」“”\"‘’]|(?:吗|呢|么|吧)$")
DIRECTIVE=re.compile(r"^(?:更正\s*(?:[#＃]|[:：])|(?:回忆|查记忆|找记忆|搜索记忆)\s*[:：])")
SECRET=re.compile(r"(?:密码|口令|验证码|私钥|密钥|银行卡号|身份证号|api[_ -]?key|password|sessionid|bearer|access[_ -]?token|cookie)\s*(?:[:=]|是|为|\s)\s*\S+",re.I)
SELECT="""select id,ts,utterance,pinned,cycles,json_extract(meta,'$.channel'),
                 json_extract(meta,'$.channelProof'),json_extract(meta,'$.atlasRevises'),
                 json_extract(meta,'$.atlasField'),json_extract(meta,'$.v22.source'),
                 json_extract(meta,'$.v22.goal')
          from current_events where kind='turn' and excluded=0 and id>? order by id"""

def directive(text):
    return bool(DIRECTIVE.match(text.strip()))


def unsafe(text):
    return private_value(text) or bool(SECRET.search(ep.norm(text)))


def saved_recall(db):
    """Read five usable pins, not five rows before filtering (desktop skill only).

    Never extend the bounded language-service history window. The original
    utterance and the full saved value both need clearance before truncating.
    Missing/filtered notes have a common, non-confirming fallback.
    """
    results=[]
    rows=db.execute("""select e.id,n.k,n.v from current_notes n
                       join current_events e on e.id=n.src
                       where e.kind='turn' and e.excluded=0 and atlas_ok(e.id)
                       order by e.id desc,n.k""")
    for i,k,value in rows:
        quote=ep.note_text(k,value)
        if unsafe(quote):
            continue
        record=checked_excerpt(db,dict(id=i,quote=quote),saved=True)
        if record:
            results.append(ep.cut(record[1],90))
            if len(results)==5:
                break
    if not results:
        return '暂时没有可以复述的收藏。可在「经历」核对原话，或说“记住：……”添加一条。'
    return '你让我记下的有：\n'+'\n'.join('· '+v for v in results)+'\n完整记录可到「经历」核对。'


def fact(text):
    value=ep.norm(text).strip().rstrip("。.!！")
    match=FACT.fullmatch(value)
    if not match or UNSURE.search(value):
        return None
    key,answer=(re.sub(r"\s+"," ",s.strip()) for s in match.groups())
    if not key or not answer or key.startswith(("一个","一些","一位","另一个","每个")):
        return None
    return key,answer


def features(text):
    # Overlapping trigrams distinguish whole phrases from common two-character
    # fragments. Bound both the stored vocabulary and work on pasted paragraphs.
    text=ep.norm(text)
    if len(text)>420:
        text=text[:210]+" "+text[-210:]
    words=ep.grams(text)
    for run in CJK.findall(text):
        words.update(run[i:i+3] for i in range(len(run)-2))
    if len(words)>128:
        words=set(sorted(words,key=lambda w:(-len(w),w))[:128])
    return frozenset(w for w in words if 1<len(w)<=48 or w.isalpha())


def fingerprint(text):
    raw=re.sub(r"[\W_]+","",ep.norm(text))
    return hashlib.blake2s(raw.encode(),digest_size=16).digest()


def skeleton(text):
    """Detect repeated multi-clause forms, independent of the subject or values."""
    parts=[p.strip() for p in re.split(r"[,;。!?\n]+",ep.norm(text)) if p.strip()]
    if len(parts)<3 or min(map(len,parts))<4:
        return None
    # Keep typed boundaries, not the user-supplied values. A form is only
    # discounted after at least three distinct submissions have the same shape.
    shape=tuple((s[:2],len(s)) for s in parts)
    return hashlib.blake2s(repr(shape).encode(),digest_size=16).digest()


@dataclass(slots=True)
class Node:
    id:int
    at:float
    pin:bool
    wake:bool
    channel:str|None
    terms:frozenset
    signature:bytes
    pattern:bytes
    form:bytes|None
    slot:tuple|None
    revised:bool
    day:int
    # At most eight independent neighbors, no stored transcript copy.
    links:dict=field(default_factory=dict)
    # No cached text: only whether this source could anchor a topic split.
    plain_topic:bool=False


@dataclass(slots=True)
class Recall:
    cue:int=0
    overlap:float=0.
    related:list=field(default_factory=list)
    shared:list=field(default_factory=list)
    exact:str=""
    issue:str=""
    revision:int=0
    correct_field:bool=False
    no_cloud:bool=False
    familiarity_source:int=0

    def annotate(self,audit):
        if self.familiarity_source:
            audit["atlasSource"]=self.familiarity_source
        if self.revision:
            audit["atlasRevises"]=self.revision
        if self.correct_field:
            audit["atlasField"]=1


class Index:
    def __init__(self):
        # An otherwise ordinary append may retract an older learning pair.
        self.revision=0
        self.nodes={}
        self.postings={}
        self.lexicon={}
        self.fields=defaultdict(list)
        self.heads=defaultdict(dict)
        self.variants=defaultdict(Counter)
        self.retired={}
        self.replaces=defaultdict(list)
        self.conflicts=set()
        self.first={}
        self.forms=Counter()
        self.local_only=set()
        self.last_id=0

    def extend(self,rows):
        import reflection
        for i,t,raw,pin,wake,channel,proof,target,by_field,*privacy in rows:
            # Older read-only index clients supply the original nine fields.
            source,goal=privacy if privacy else (None,None)
            self.last_id=i
            if (source or goal or reflection.question(raw) or reflection.explicit(raw)
                    or reflection.boundary(raw)):
                self.local_only.add(i)
                if type(source) is int and source == i-1:
                    self.local_only.add(source)
            if channel not in CHANNELS or (channel and (not isinstance(proof,str) or
                    not re.fullmatch("[0-9a-f]{64}",proof))):
                continue
            if unsafe(raw) or REQUEST.match(raw) or RECALL.fullmatch(raw):
                continue
            edit=REVISION.match(raw)
            if edit:
                if channel is not None:
                    continue
                if edit[1]:
                    if (type(target) is not int or target!=int(edit[1]) or not 0<target<i
                            or target not in self.nodes or target in self.retired):
                        # A numbered edit is evidence *about its target*, not
                        # an independent fact. Hide the orphaned branch until
                        # its missing source is restored, without splicing it.
                        continue
                elif type(by_field) is not int or by_field!=1:
                    continue
                content=edit[2].strip()
                if not content or unsafe(content):
                    continue
            else:
                if directive(raw):
                    continue
                content=raw
            terms=frozenset(self.lexicon.setdefault(w,w) for w in features(content))
            if not terms:
                continue
            slot=fact(content)
            if edit and not edit[1] and (not slot or not self.heads.get(slot[0])):
                continue
            pattern=re.sub(r"\d+","#",content)
            n=Node(i,t,bool(pin),bool(wake),channel,terms,fingerprint(content),
                   fingerprint(pattern),skeleton(pattern),slot,bool(edit),
                   datetime.fromtimestamp(t).date().toordinal(),
                   plain_topic=not slot and not edit and reflection.plain_topic(content))
            if n.form and n.signature not in self.first:
                self.forms[n.form]+=1
                if self.forms[n.form]==3:self.revision+=1
            self.nodes[i]=n
            if edit:
                if edit[1]:
                    if target in self.nodes and target not in self.retired:
                        self.retire(target,i)
                elif slot:
                    for old in list(self.heads[slot[0]]):
                        self.retire(old,i)
            if slot:
                key,value=slot
                self.fields[key].append(i)
                self.heads[key][i]=value
                variants=self.variants[key]
                variants[value]+=1
                if len(variants)==2 and variants[value]==1:
                    self.revision+=1
                    self.conflicts.update(self.heads[key])
                elif len(variants)>1:
                    self.conflicts.add(i)
            self.link(n)
            self.first.setdefault(n.signature,i)
            for term in terms:
                if term not in self.postings:
                    self.postings[term]=array("q")
                self.postings[term].append(i)

    def retire(self,i,successor):
        self.revision+=1
        self.retired[i]=successor
        self.replaces[successor].append(i)
        self.conflicts.discard(i)
        if slot:=self.nodes[i].slot:
            key,value=slot
            self.heads[key].pop(i)
            variants=self.variants[key]
            variants[value]-=1
            if variants[value]==0:
                del variants[value]
                if len(variants)==1:
                    self.conflicts.difference_update(self.heads[key])

    def rare(self,terms):
        return sorted((t for t in terms if t in self.postings),
                      key=lambda t:(len(self.postings[t]),-len(t),t))

    def template(self,n,other):
        return n.pattern==other.pattern or (n.form is not None and n.form==other.form and self.forms[n.form]>=3)

    def link(self,n):
        # Do not strengthen an experience merely by repeating or opening it.
        if n.signature in self.first:
            return
        cap=max(8,len(self.nodes)//6)
        candidates=set()
        anchors=[t for t in n.terms if len(t)>=3 and not t.isdecimal() and t in self.postings
                 and len(self.postings[t])<=cap]
        for term in self.rare(anchors)[:6]:
            hits=self.postings[term]
            candidates.update(hits[-6:])
            candidates.add(hits[0])
        if n.slot:
            candidates.update(self.fields[n.slot[0]][-6:-1])
        matches=[]
        for i in candidates:
            other=self.nodes[i]
            if i in self.retired or self.first.get(other.signature)!=i or self.template(n,other):
                continue
            shared=[t for t in n.terms & other.terms if not t.isdecimal() and len(self.postings[t])<=cap]
            same_field=bool(n.slot and n.slot==other.slot)
            ratio=len(shared)/math.sqrt(len(n.terms)*len(other.terms))
            if not shared or (ratio<.23 and not same_field):
                continue
            anchors=[w for w in shared if len(w)>=3]
            if not anchors:
                continue
            unique=self.rare(anchors)[0]
            score=ratio*(1.0 if n.day==other.day else 1.15)/(1+.12*math.log(len(self.postings[unique])))
            # A single repeated phrase can be a template, not independent evidence.
            corroborates=same_field or (ratio>=.38 and len(anchors)>=2 and len(shared)>=4)
            matches.append((score,i,unique,corroborates))
        for score,i,token,proof in sorted(matches,reverse=True)[:6]:
            n.links[i]=(score,token,proof)
            links=self.nodes[i].links
            links[n.id]=(score,token,proof)
            if len(links)>8:
                del links[min(links,key=lambda j:(links[j][0],j))]

    def valid(self,i):
        return i in self.nodes and i not in self.retired and i not in self.conflicts

    def support(self,n):
        if not self.valid(n.id):
            return 0,n.at
        days={n.day}
        seen={n.signature}
        last=n.at
        cap=max(8,len(self.nodes)//6)
        for i,(_,token,proof) in n.links.items():
            if not proof or len(self.postings[token])>cap:
                continue
            other=self.nodes[i]
            if self.valid(i) and not self.template(n,other) and other.signature not in seen and other.day not in days:
                seen.add(other.signature)
                days.add(other.day)
                last=max(last,other.at)
        return len(days),last

    def state(self,n,now):
        if n.id in self.retired:
            return "retired",0.,0
        if n.id in self.conflicts:
            return "conflict",0.,0
        days,last=self.support(n)
        life=120+90*n.wake+270*min(3,days-1)
        level=1. if n.pin else 2**(-max(0,now-last)/DAY/life)
        kind="faded" if level<.22 else "strong" if days>1 else "single"
        return kind,level,days

    def strength(self,i,now):
        if not self.valid(i):
            return 0.
        kind,level,_=self.state(self.nodes[i],now)
        return 0. if kind=="faded" else level

    def matches(self,terms,now,*,explicit=False,history=False):
        """Distinctive tokens propose candidates; every result must share actual text."""
        if not terms:
            return []
        found=set()
        total=len(self.nodes)
        # Full coverage on explicit search. Bounded candidates for continuous dialogue.
        for term in self.rare(terms)[:32 if explicit else 12]:
            ids=self.postings[term]
            if explicit or len(ids)<640:
                found.update(ids)
            else:
                found.update(ids[:64])
                found.update(ids[-576:])
        weight={w:1+math.log((total+1)/(1+len(self.postings.get(w,())))) for w in sorted(terms)}
        scale=sum(weight.values())
        out=[]
        for i in found:
            n=self.nodes[i]
            if not history and (i in self.retired or not explicit and i in self.conflicts):
                continue
            kind,level,days=self.state(n,now)
            if not explicit and level<.22:
                continue
            common=n.terms&terms
            coverage=sum(weight[w] for w in sorted(common))/scale
            similarity=len(common)/math.sqrt(len(terms)*len(n.terms))
            if len(common)==1 and len(terms)>2 and coverage<.42 and similarity<.29:
                continue
            score=.57*coverage+.43*similarity
            if not explicit:
                score*=level
            score*=1+.06*min(max(days-1,0),3)+.03*n.wake+.08*n.pin
            if score>=(.13 if explicit else .22):
                out.append((min(score,1.),i))
        out.sort(reverse=True)
        return out

    def search(self,db,query,now,*,history=False):
        # A deliberate search may also require a single glyph, or a phrase in
        # the middle of a long entry. Read the scoped journal, never a sidecar.
        if not history:
            key=ep.norm(query).removeprefix("我的").rstrip("？?。!！").removesuffix("是什么")
            if self.heads.get(key):
                return [(1.,i) for i in reversed(self.heads[key])]
        ranked=self.matches(features(query),now,explicit=True,history=history)
        literal=[]
        matched=set()
        resolved={}
        for i, in db.execute("""select id from current_events
                   where kind='turn' and excluded=0 and instr(lower(utterance),lower(?))>0
                   order by id desc""",(query,)):
            if i not in self.nodes:
                continue
            # A former keyword may now only occur in the retired source. Follow
            # the forward-only chain but never return the superseded wording as fact.
            if not history:
                source=i
                while i in self.retired and i not in resolved:
                    i=self.retired[i]
                i=resolved.get(i,i)
                resolved[source]=i
            if i not in matched:
                matched.add(i)
                literal.append(i)
        return [(1.,i) for i in literal]+[(s,i) for s,i in ranked if i not in matched]

    def raw(self,db,i):
        row=db.execute("""select utterance from current_events
                          where id=? and kind='turn' and excluded=0""",(i,)).fetchone()
        if row and i in self.nodes and not unsafe(row[0]):
            return row[0]
        return ""

    def excerpt(self,db,i):
        if not (text:=self.raw(db,i)):
            return None
        n=self.nodes[i]
        result=dict(id=i,ts=n.at,quote=ep.cut(text,140),pinned=n.pin)
        return result if checked_excerpt(db,result) else None

    def correction(self,db,edit):
        content=edit[2].strip()
        if (not visible(content) or len(content)>280 or not features(content) or unsafe(content) or directive(content)
                or RECALL.fullmatch(content) or "?" in content or "？" in content):
            return Recall(issue="请写一条可核对的更正，最多 280 字，不含私密字段、问句或指令。")
        if edit[1]:
            target=int(edit[1])
            if target not in self.nodes or target in self.retired or not (old:=self.raw(db,target)):
                return Recall(issue="这条来源已更正、排除或不属于当前对话，请重新选择。")
            if (ep.category(old) or ("",))[0]=="name" or (ep.category(content) or ("",))[0]=="name":
                return Recall(issue="要更改称呼，请直接说「我叫…」，以更新原有称呼记录。")
            return Recall(exact=f"已更正 #{target}。原话保留在经历里，今后回忆以这次更正为准。",
                          revision=target)
        slot=fact(content)
        if not slot or not self.heads.get(slot[0]):
            return Recall(issue="没有可对应的字段。请在星图里选中原话，用「更正 #编号：新内容」。")
        return Recall(exact="已更正「"+slot[0]+"」。此前的说法保留在经历里，不再作为当前依据。",
                      correct_field=True)

    def lookup(self,db,query,now):
        if not query.strip() or len(query)>160 or unsafe(query):
            return Recall(issue="请输入 1 – 160 字的回忆关键词，不含私密字段。")
        ranked=self.search(db,query,now)
        if not ranked:
            return Recall(exact="没有找到可核对的原话。可以换一个当时用过的词。")
        if ranked[0][1] in self.conflicts:
            key=self.nodes[ranked[0][1]].slot[0]
            sources=[]
            values=set()
            for i,v in reversed(self.heads[key].items()):
                if v in values:
                    continue
                sources.append(i)
                values.add(v)
                if len(sources)==4:
                    break
            intro="关于「"+key+"」有不同说法，暂不判断哪一条有效。请在星图核对："
        else:
            sources=[]
            seen=set()
            for score,i in ranked:
                n=self.nodes[i]
                if score<.55*ranked[0][0]:
                    break
                if i not in self.conflicts and n.signature not in seen:
                    sources.append(i)
                    seen.add(n.signature)
                    if len(sources)==3:
                        break
            intro="找到这些原话："
        items=[r for i in sources if (r:=self.excerpt(db,i))]
        if not items:
            return Recall(exact="来源已变动，请重新核对。")
        def excerpt(r):
            raw=self.raw(db,r["id"])
            at=raw.lower().find(query.lower())
            if at<90:
                return r["quote"]
            return "…"+ep.cut(raw[max(0,at-42):],220)
        text="\n".join(f"#{r['id']} · {ep.date(r['ts'])[:10]} 「{excerpt(r)}」" for r in items)
        # One transparent hop on a deliberate local lookup. Never infer a fact
        # from the edge or turn this secondary clue into a model prompt.
        main=self.nodes[items[0]["id"]]
        if len(items)<3 and not main.slot and self.valid(main.id) and not main.revised:
            for i,(_,token,proof) in sorted(main.links.items(),key=lambda p:(p[1][0],p[0]),reverse=True):
                other=self.nodes[i]
                if (i in sources or not proof or other.revised or not self.strength(i,now)
                        or self.template(main,other) or len(self.postings[token])>max(8,len(self.nodes)//6)):
                    continue
                if extra:=self.excerpt(db,i):
                    text+=f"\n另有相连的原话（与 #{main.id} 都提到了「{ep.cut(token,12)}」）："
                    text+=f"\n#{i} · {ep.date(extra['ts'])[:10]} 「{extra['quote']}」"
                    items.append(extra)
                    break
        return Recall(exact=intro+"\n"+text,related=items)

    def neighbors(self,db,n):
        links={}
        if n.id in self.retired:
            links[self.retired[n.id]]="更正为"
        for i in reversed(self.replaces.get(n.id,())):
            links.setdefault(i,"更正了")
            if len(links)>=5:
                break
        if n.slot:
            for i in reversed(self.heads[n.slot[0]]):
                if i!=n.id:
                    links.setdefault(i,"不同说法" if n.slot!=self.nodes[i].slot else "同一字段")
                if len(links)>=6:
                    break
        text=self.raw(db,n.id)[:280]
        for i,(_,word,_) in sorted(n.links.items(),key=lambda x:(x[1][0],x[0]),reverse=True):
            if self.valid(i) and i not in links:
                match=SequenceMatcher(None,text,self.raw(db,i)[:280],autojunk=False).find_longest_match()
                if match.size>=len(word):
                    phrase=text[match.a:match.a+match.size].strip(" ，。？！、,.:;：；")
                    while len(phrase)>2 and phrase[0] in "在的了":
                        phrase=phrase[1:]
                    word=phrase or word
                links[i]="共同片段 · "+ep.cut(word,10)
            if len(links)>=6:
                break
        if not links and self.valid(n.id):
            # Recurring boilerplate may be useful to navigate, but must not
            # acquire independent days just because a date/counter changed.
            for word in self.rare(n.terms):
                if len(word)<3 or word.isdecimal():
                    continue
                for i in reversed(self.postings[word][-16:]):
                    other=self.nodes[i]
                    if i!=n.id and self.valid(i) and self.template(n,other) and n.signature!=other.signature:
                        links[i]="相似句式 · 不计巩固"
                    if len(links)>=4:
                        break
                if links:
                    break
        return links

    def card(self,db,i,now,reason=""):
        n=self.nodes[i]
        kind,level,days=self.state(n,now)
        raw=self.raw(db,i)
        must(raw,"来源已变化，请刷新星图。")
        return dict(id=i,day=ep.date(n.at)[:10],channel=CHANNELS[n.channel],text=ep.cut(raw,280),
                    state=kind,days=days,level=round(100*level),pinned=n.pin,wake=n.wake,reason=reason,
                    canCorrect=kind!="retired" and (ep.category(raw) or ("",))[0]!="name")

    def page(self,db,q,now):
        mode,offset,focus,key=(q.get("mode","all"),q.get("offset",0),q.get("focus",0),q.get("query",""))
        must(mode in MODES and type(offset) is int and 0<=offset<2**62 and type(focus) is int and
             0<=focus<2**62 and type(key) is str and len(key)<=160,"星图查询参数不正确。")
        key=key.strip()
        must(not unsafe(key),"请勿用密钥或账号资料搜索星图。")
        counts=dict(all=len(self.nodes),strong=0,conflict=0,faded=0,changes=0,pins=0)
        chosen=set()
        for i,n in self.nodes.items():
            kind=self.state(n,now)[0]
            flags=[kind] if kind in ("strong","conflict","faded") else []
            if n.revised or kind=="retired":
                flags.append("changes")
            if n.pin:
                flags.append("pins")
            for flag in flags:
                counts[flag]+=1
            if mode=="all" or mode in flags:
                chosen.add(i)
        if key:
            if re.fullmatch(r"[#＃]\d{1,18}",key):
                ids=[int(key[1:])] if int(key[1:]) in chosen else []
            else:
                ids=[i for score,i in self.search(db,key,now,history=True) if i in chosen]
        else:
            ids=sorted(chosen,reverse=True)
        if focus not in self.nodes:
            focus=0
        offset=min(offset,(max(0,len(ids)-1)//PAGE)*PAGE)
        items=ids[offset:offset+PAGE]
        focus=focus or (items[0] if items else 0)
        links=self.neighbors(db,self.nodes[focus]) if focus else {}
        return dict(counts=counts,total=len(ids),offset=offset,limit=PAGE,
                    items=[self.card(db,i,now) for i in items],
                    center=self.card(db,focus,now) if focus else None,
                    links=[self.card(db,i,now,why) for i,why in links.items()])


class Atlas:
    """One disposable index per active desktop. Never write a derived profile file."""
    def __init__(self):
        self.clear()

    def clear(self):
        self.key=self.changes=self.version=self.db=self.index=None

    def sync(self,db,uid,peer,version):
        key=uid,peer,db.execute("pragma data_version").fetchone()[0]
        changes=db.total_changes
        if db is self.db and self.key==key:
            if self.changes==changes and self.version==version:
                return self.index
            # Only a single plain append (events + state). Any other writes, even
            # an undone pin/exclude, require rebuilding from live scoped rows.
            if changes==self.changes+2 and version==self.version+1:
                rows=db.execute(SELECT,(self.index.last_id,)).fetchall()
                if len(rows)==1:
                    self.index.extend(rows)
                    self.changes,self.version=changes,version
                    return self.index
        idx=Index()
        idx.extend(db.execute(SELECT,(0,)))
        # Exclusion invalidates learning, not privacy. Only consult the
        # current peer's linkage metadata, never the excluded utterances.
        # Covers a withdrawn desktop evaluation and a withdrawn numbered
        # correction. No older source becomes newly eligible for sharing.
        for i,source,target in db.execute("""
                select id,json_extract(meta,'$.v22.source'),json_extract(meta,'$.atlasRevises')
                from current_events where kind='turn' and excluded=1
                and json_extract(meta,'$.channel') is null"""):
            if type(source) is int and source == i-1 and source in idx.nodes:
                idx.local_only.add(source)
            if type(target) is int and 0<target<i and target in idx.nodes:
                idx.local_only.add(target)
        self.key,self.db,self.index,self.changes,self.version=key,db,idx,changes,version
        return idx

    def page(self,db,store,peer,q,now):
        must(not store.body.asleep,"请先叫醒 Dorothy。")
        must(q.get("uid")==store.uid and type(q.get("peer")) is int and q["peer"]==peer,
             "星图所属个体或对话对象已切换。")
        idx=self.sync(db,store.uid,peer,store.version)
        return idx.page(db,q,now)

    def recall(self,db,store,peer,text,now,channel_local):
        idx=self.sync(db,store.uid,peer,store.version)
        def weight(i):
            if channel_local and (i in idx.local_only or i in idx.nodes and idx.nodes[i].revised):
                return 0.
            return idx.strength(i,now)
        db.create_function("atlas_ok",1,lambda i:int(weight(i)>0.))
        def shareable(i):
            return bool(i not in idx.local_only and weight(i)
                        and idx.nodes[i].channel is None and not idx.nodes[i].revised)
        db.create_function("atlas_share",1,lambda i:int(shareable(i)))
        if channel_local and directive(text):
            return Recall(issue="记忆查询和更正只在桌面受理。")
        special=None
        if not channel_local:
            if edit:=REVISION.fullmatch(text):
                special=idx.correction(db,edit)
            elif request:=REQUEST.fullmatch(text):
                special=idx.lookup(db,request[1],now)
            elif directive(text):
                return Recall(issue="请核对更正格式：更正 #编号：新内容。")
            elif (asked:=RECALL.fullmatch(text)) and not unsafe(text):
                hits=idx.search(db,asked[1],now)
                if hits and (hits[0][1] in idx.conflicts or idx.nodes[hits[0][1]].revised or
                             not weight(hits[0][1])):
                    special=idx.lookup(db,asked[1],now)
        if special and special.issue:
            return special
        old=[]
        cue,overlap,related=ep.evidence(db,text,weight=weight,legacy=old)
        if special:
            special.cue=cue
            special.overlap=overlap
            return special
        result=Recall(cue=cue,overlap=overlap,related=related,
                      shared=[r for r in old[:3] if shareable(r["id"])])
        result.no_cloud=unsafe(text)
        if result.no_cloud:
            return result
        # The cue still belongs to the original two-region mechanism. Long-term
        # evidence may increase familiarity, never pick an action or set affect.
        scores=idx.matches(features(text),now)
        if channel_local:
            # Same bound contact: allow the scalar sensor, but do not expand
            # the automatic reply's quotation pool or expose desktop revisions.
            scores=[(score,i) for score,i in scores if not idx.nodes[i].revised]
        if scores and scores[0][0]>overlap:
            result.overlap,result.familiarity_source=scores[0]
        if channel_local:
            return result
        if scores:
            seen=set()
            combined=[]
            for _,i in scores[:10]+[(0,r["id"]) for r in related]:
                if idx.nodes[i].signature not in seen and (r:=idx.excerpt(db,i)):
                    seen.add(idx.nodes[i].signature)
                    combined.append(r)
                    if len(combined)==4:
                        break
            result.related=combined
        return result
