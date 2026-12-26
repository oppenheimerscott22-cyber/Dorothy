"""Question-to-source comparison. No external call, synthetic quotation or
change to a personal state. Search hints never become learned experiences.
"""
from collections import Counter
import math,re,unicodedata
from providers import Invalid,clean
from measurements import compare_measures,numbers as _numbers,shift as _shift

_HAN=r'[\u3400-\u9fff]'
_QUERY=re.compile(
    r'能不能帮我|可不可以|请帮我|能否告诉我|我想知道|麻烦你|请问|麻烦|告诉我|介绍一下|查一查|查一下|'
    r'什么样|为什么|哪一些|有什么|如何|什么|时候|哪些|怎么|怎样|多少|哪种|哪个|是否|有没有|可以吗|'
    r'好吗|到底|一般|大概|大约|一下|吗|呢|呀|啊|的|在|\s+')
_PARTS=re.compile(_HAN+'+|[a-z0-9]+(?:[._-][a-z0-9]+)*',re.I)
_ENGLISH={'a','an','the','of','which','what','when','where','why','are','is','who','how','please','does','do','to','in','for'}
# Generic query language, not facts or a source classifier. A facet may
# up-rank a passage only after independent original subject words match.
_FACETS=[(re.compile(question),re.compile(answer)) for question,answer in (
    ('开门|开馆|开园|开放|营业|开放时间|开业|入场|进去|能进','开门|开放|开放时间|营业|开馆|开园|开始|入场|开放时段'),
    ('关门|闭馆|关馆|闭园|打烊|结束|截止|最晚|停止','闭馆|结束|关闭|关门|闭园|打烊|停止|截止|最迟|最晚'),
    ('几点|何时|什么时候|时间|哪天|周几|几月|日期|星期几|啥时候','[0-9一二三四五六七八九十]{1,4}[:点年月日时]|星期|每周|周[一二三四五六日天]|全天'),
    ('多久|多长时间|用时|多长的时间|多会儿|几分钟|几个小时|几天','\\d\\s*(秒|分钟|小时|天|日)|时长|用时|耗时|需要'),
    ('多远|几公里|里程|长度|全长|多长|几米|距离','\\d\\s*(?:[厘毫千公]?米|公里|km)|里程|全长|路程|长度|距离'),
    ('多少钱|价钱|价格|费用|收费|怎么收|贵不贵|票价|付费|几块|多少元|要钱','\\d\\s*(?:元|块)|价格|票价|费用|付费|免费|收费|免票'),
    ('在哪里|在哪儿|哪边|在哪|地址|哪层|哪一层|几楼|哪里|怎么走|地点|上哪','位于|地址|旁边|入口|层|楼|街|路口|门外|对面|方向'),
    ('可以|允许|能不能|可不可以|是否|禁止|行不行|需不需要','不得|不可|不许|可以|仅限|允许|禁止|必须|提前|无需|不用|不能|需要'),
    ('需要带|准备什么|证件|手续|需要什么|材料|带什么','携带|凭|出示|提交|证明|登记|证件|材料|准备|手续'),
    ('多重|重量|多大|几公斤|容量|温度|几度|速度|面积|多高|多宽','\\d\\s*(?:毫升|升|千克|公斤|克|米|度|公顷|平方|km/h|m/s|°c)'),
)]
_FILLER=re.compile('什么时候|现在|当时|今天|每天|这边|平时|那边|地方|能不能|可不可以|行不行|一般|要不要|需要|通常|可以|几时|几个|几点|多长|多久|多少|一共|在哪|一次|一下|想问|怎么|大概|那里|这里|请问|是不是')
_AMBIGUOUS={'营业','时间','开放','开始','结束','还有','地址','位置','在哪','是不是','能否','能不','不能','入场','需要','可以','要多','一天','那里','门票','如何','允许','每天'}
# Local spelling/search hints, never substitutions in the quoted passage.
# One similarity or a matching title is not evidence for a subject.
_LEXICAL=tuple(re.compile(s) for s in (
    '启用|开通|启动|开启','停止|暂停|关闭|停用','领取|取回|提取|取件|拿回','归还|退回|还给',
    '地址|地点|位置|方位','报名|登记|注册|填表','寄放|存放|寄存|收纳','预定|预约|预订',
    '通知|公告|通告','讲座|讲演|演讲','自习|自修','入场券|门票|戏票','打折|折扣|优惠',
    '搬迁|迁往|迁移|迁至','维护|维修|修理|检修','单车|自行车|脚踏车','公交|公车|巴士',
    '车站|站台|站点','行李|箱包','快递|包裹','信箱|邮箱','影片|电影|放映','打印|印刷',
    '室外|户外|露天','文件|文档','证件|证书','说明书|使用手册','开关|按键|按钮','顶灯|灯光|照明',
    '更换|替换|换掉','图片|照片|相片|相册','公寓|住房|住宅','衣服|衣物|服装','清洁|清理|清洗','立即|立刻|马上',
    '温室|暖房','浇水|补水','乐队|乐团','朗读|朗诵','彩排|排练','背心|马甲','座椅|椅子|凳子|马扎',
    '呼吸|换气|通气','电源|供电','消毒|杀菌','用途|作用','注意事项|须知','费用|花费|收费|价钱'))
_DISCARD=set('的了着和与及或在这那要怎么哪什么几多吗呢吧去来过把是到能可用该需要下给我你他它们中时后前上里一有比只想会为之不再还找看得个让应位置方面做将请才么最也刚现放说没有')

def _cues(text):
    return {w for w in text if '\u3400'<=w<='\u9fff' and w not in _DISCARD}

def _soft(scope,overlap,anchors,focus,relations,answer):
    """Weak, local hints only. The result is still a contiguous quotation.
    Never fill an empty list based solely on general place/time words.
    """
    body=overlap&anchors
    specific={w for w in body if len(_cues(w))>=2 or w.isascii()}
    if not focus and not specific:return None
    shared=focus&_cues(scope)
    aliases=[v.group(0) for group in relations if (v:=group.search(scope)) and v.group(0) not in overlap]
    support=len(shared)
    if not ((len(specific)>=2 and support>=3) or
            (specific and support>=4 and (answer or len(body)>=2 or aliases)) or
            (len(aliases)>=2 and (shared or answer)) or
            (aliases and support>=4 and answer and 2*support>=len(focus)) or
            (support>=5 and 2*support>=len(focus) and answer)):
        return None
    # Do not count a non-contiguous hint as an exact phrase in the result.
    shown=sorted(specific) or sorted(set(aliases)) or sorted(shared)
    return (len(specific)+.7*len(aliases)+support/max(1,len(focus))+.15*answer,shown[:8])

def _norm(text):
    return unicodedata.normalize('NFKC',text).casefold()

def _words(raw,*,query=False):
    t=_norm(raw)
    if query:t=_QUERY.sub(' ',t)
    terms=set()
    for w in _PARTS.findall(t):
        if re.match(_HAN,w):
            if len(w)>1:terms.update(w[j:j+2] for j in range(len(w)-1))
        elif len(w)>1 and w not in _ENGLISH:terms.add(w)
    return terms

_NUMERIC_TOKEN=re.compile(
    r'[+＋−﹣－\-]?[ \t\u3000]{0,2}\d+(?:[,，.．:：/／]\d+)*(?:[Ee][+\-]?\d+)?'
    r'(?:[ \t\u3000]{0,3}(?:公里[／/]小时|千米[／/]小时|米[／/]秒|[kc]m[／/]h|m[／/]s|'
    r'平方(?:千米|公里|米)|立方米|摄氏度|人民币元|[千毫厘分公]米|公里|公尺|公分|公顷|平米|'
    r'万元|千元|千克|公斤|毫克|毫升|小时|分钟|秒钟|年度|[％%‰℃°]C?|[吨升克米元年月周日天秒次度]|[a-zA-Z]+\d?))?')

def _passages(text):
    """Adjacent sentences stay together, with punctuation and negation.
    Never concatenate unrelated hits; at most 240 contiguous characters.
    A long unbroken sentence has overlapping windows instead of a hard cut.
    """
    if len(text)<=240:
        if text.strip():yield text.strip()
        return
    ends=[m.end() for m in re.finditer(r'[。！？!?;；\n]+',text)]
    nums=[m.span() for m in _NUMERIC_TOKEN.finditer(text)]
    start=0
    while start<len(text):
        stop=min(start+240,len(text))
        if stop<len(text):
            natural=next((e for e in reversed(ends) if start+142<=e<=stop),None)
            if natural:stop=natural
        # Both edges must respect the original signed numeric token and unit.
        # Keep scheduling the *untrimmed* window so even a 300-digit run
        # cannot stall progress. Do not join the two sides or add an ellipsis.
        left,right=start,stop
        for a,b in nums:
            if a>=stop:break
            if a<start<b:left=b
            if a<stop<b:right=a
        chunk=text[left:right].strip()
        if len(chunk)>=4:yield chunk
        if stop>=len(text):break
        center=start+(stop-start)//2
        start=next((e for e in ends if center<=e<stop-25),center)

def _question(query):
    text=_norm(query)
    terms=_words(query,query=True)
    if not text.strip() or not terms:
        raise Invalid('请在问题里给出具体对象，例如「香樟树雨后有什么变化？」。')
    facets=[(q,a) for q,a in _FACETS if q.search(text)]
    # Retain the entity around question words. E.g. "图书馆几点开门"
    # leaves "图书馆", which must occur in an approved passage.
    reduced=text
    for q,_ in facets:reduced=q.sub(' ',reduced)
    anchors=(_words(_FILLER.sub(' ',reduced),query=True)&terms)-_AMBIGUOUS
    if not anchors:anchors=terms-_AMBIGUOUS or terms
    return terms,anchors,[a for _,a in facets]

# A contrasting name is negative evidence, never a reason to return a row.
# Distinguish positions/versions inside an otherwise identical noun; avoid
# treating ordinary differences of wording as different objects.
_PAIRS=('东西南北','大小','左右','前后','内外','上下','新旧','高低','轻重','长短',
        '甲乙丙丁','一二三四五六七八九十','红橙黄绿青蓝紫白黑','早中晚')
_HEADS='山河湖海湾港岛滩坡峰岭谷池桥林村镇街巷路道区段站线门馆坊园院室厂店厅场团楼台阁亭塔廊仓岸寨坪库'
_CODE=re.compile(r'(?<![a-z0-9])([a-z]|\d{1,4})(号线|号楼|号馆|路车|路公交|型|款)')
def _subjects(query):
    subjects=[]
    reduced=_FILLER.sub(' ',_QUERY.sub(' ',query))
    for q,_ in _FACETS:reduced=q.sub(' ',reduced)
    for run in re.findall(_HAN+'{2,}',reduced):
        run=run.lstrip('请问想去听看从到把帮查坐乘让咱给我那个')
        for i,ch in enumerate(run):
            for group in _PAIRS:
                if ch not in group:continue
                # Require two neighbours, or a complete short noun such as 东门.
                n=2 if len(run)==2 and i==0 and run[-1] in '门岸桥区站厅仓楼' else 3
                for j in range(max(0,i-n+1),min(i+1,len(run)-n+1)):
                    s=run[j:j+n];k=i-j
                    if len(_cues(s[:k]+s[k+1:]))<n-1:continue
                    alt=s[:k]+'['+group.replace(ch,'')+']'+s[k+1:]
                    subjects.append((s,re.compile(alt),True))
        head=next((run[:j+1] for j in range(2,min(8,len(run)))
                   if run[j] in _HEADS and (j+1==len(run) or run[j+1] not in _HEADS)),'')
        if head and len(_cues(head))>=3:
            protected={i for p in _LEXICAL for m in p.finditer(head) for i in range(m.start(),m.end())}
            for j in range(len(head)):
                if j in protected:continue
                unit='['+_HEADS+']' if j==len(head)-1 else _HAN
                subjects.append((head,re.compile(head[:j]+unit+head[j+1:]),False))
    return set(_CODE.findall(query)),tuple(dict.fromkeys(subjects))

def _different(subjects,query,title,text):
    codes,names=subjects
    if not names and not codes:return False
    title=_norm(title);body=_norm(text)
    if codes:
        seen=set(_CODE.findall(body)) or set(_CODE.findall(title))
        if not seen&codes and {v for _,v in codes}&{v for _,v in seen}:return True
    for wanted,other,opposed in names:
        if wanted in body:continue
        m=other.search(body)
        if not m and wanted not in title:m=other.search(title)
        if not m or m[0] in query:continue
        if opposed:return True
        # A one-character near name without an explicit contrast requires
        # stronger evidence: repeated in title and body, or a leading name.
        if any(c in _DISCARD for c in set(m[0])-set(wanted)):continue
        if m[0] in body and (m[0] in title or body.startswith(m[0])):return True
    return False

# A last, deliberately narrow rescue. A named thing, all requested
# qualifiers and the requested kind of value must occur in one clause.
# This is not an extra scorer for rows the ordinary reader already found.
_OBJECT=tuple(re.compile(s) for s in (
    '自行车|脚踏车|单车','(?:公交车?|公车|巴士|公共汽车)(?!站|车站)','行李|箱包|背包|旅行箱|箱子',
    '快递柜|自提柜|取件柜','包裹|快件|快递(?!柜)','讲座|讲演|演讲|报告会|听报告',
    '电影|影片|放映|观影','自修室?|自习室?','外借书|借来的书|图书|书籍','读者证|借书证|借阅证',
    '乐团|乐队','朗读|朗诵','温室|暖房|花房','背心|马甲','衣裳|衣服|衣物|服装',
    '座椅|椅子|马扎|凳子','升降机|电梯','水壶|水杯|水瓶','电池|电芯|蓄电池','照片|相片',
    '步道|栈道|步行道','游泳池|泳池|泳馆|游泳馆','雨具|雨衣|雨伞'))
_CONTEXT=tuple(re.compile(s) for s in (
    '头班|首班|最早|第一(?:趟|班)','末班|尾班|最后一(?:趟|班)|收班|收车|最晚',
    '大人|成人|(?<!未)成年人','未成年|小孩|儿童|娃娃|小朋友|孩子','冬季|冬天','夏季|夏天',
    '押金|保证金','票价|票钱|门票|入场券|免票','外借|借来的书','电量|充满|充电',
    '水温|水的温度','室温|室内温度','气温|空气温度','承重|载重|载荷','净重|自重|自身重量',
    '大号|大型','小号|小型','左侧|左边|左仓','右侧|右边|右仓',
    '灌溉|补水|浇水|浇一次水','暂时放|寄存|存放|寄放|保管','取件|领取|拿回|领回|取回',
    '骑行|骑车|骑单车|骑自行车|骑脚踏车','租用|租借|租赁|想租','排练|彩排','清洁|清洗|手洗',
    '等候|排队|要等|等待','开门|开馆|营业|开放','关门|闭馆|关闭|打烊',
    '室外|户外|露天','室内|屋内','晚间|夜间|夜晚|晚上|夜里','周末|双休日'))
_VALUE=tuple((re.compile(q),re.compile(r'(?:\d{1,9}(?:\.\d+)?|[一二三四五六七八九十百两半]+)\s*(?:'+u+')'))
    for q,u in (
    ('几时|几点|什么点|啥点|何时|什么时候|啥时候|营业时间|开放时间',r':\d\d|[点时]'),
    ('多久|多长时间|几个?(?:小时|分钟|钟头|天)|耗时|用时|时长','分钟|小时|个小时|钟头|刻钟|秒|天'),
    ('多少钱|票价|价钱|几块|收费|费用|保证金|押金|多贵','元|块钱?'),
    ('多远|全长|几公里|路程|长度|多少米',r'(?:公里|千米|米|km)(?!\s*/)'),
    ('多重|多沉|重量|几公斤|几斤|多少克','千克|公斤|克|斤|kg'),
    ('几度|多少度|温度|水温|气温','摄氏度|度|°c'),('容量|多少升|几毫升|多少毫升','毫升|公升|升|ml')))
_OTHER=re.compile('|'.join(p.pattern for p in _OBJECT)+'|车站|站台|商店|会议|餐厅|午餐|步行|纪念品')
def _extra(query,rows):
    values=[v for q,v in _VALUE if q.search(query)]
    objects=[p for p in _OBJECT if p.search(query)]
    if len(values)!=1 or len(objects)!=1:return []
    context=[p for p in _CONTEXT if p.search(query)]
    # Do not strip a missing proper name, ordinal or other distinctive word.
    rest=query
    for p in objects+context+[q for q,_ in _VALUE]+[_FILLER,_QUERY]:
        rest=p.sub(' ',rest)
    if re.search('[a-z0-9]',rest) or any(len(_cues(w))>=2 for w in _words(rest)):return []
    found=[]
    for i,sid,name,title,text,url,at in rows:
        if not objects[0].search(_norm(text)):continue
        best=None
        for quote in _passages(text):
            scope=_norm(quote)
            for part in re.split('[。!?;,、\n]',scope):
                noun=objects[0].search(part)
                if not noun or any(not p.search(part) for p in context):continue
                value=values[0].search(part,noun.end())
                if not value:continue
                bridge=part[noun.end():value.start()]
                if len(bridge)>(16 if context else 6) or _OTHER.search(bridge):continue
                shown=list(dict.fromkeys([noun[0]]+[p.search(part)[0] for p in context]))
                # Prefer the overlapping window with room for the complete
                # range/compound duration. Do not rewrite or join excerpts.
                offset=scope.find(part)
                margin=min(offset+noun.start(),len(scope)-offset-value.end())
                gain=len(shown)+1/(1+len(bridge))+min(30,margin)/1000
                if not best or gain>best[0]:best=(gain,quote,shown[:8])
        if best:
            gain,quote,shown=best
            found.append(dict(gain=gain,origin=sid,numbers={},view=dict(id=i,source=name,title=title,
                excerpt=quote,url=url,created=at,weak=True,match=shown)))
    return found

def compare(db,query,*,hints=False):
    query=clean(query,120)
    if type(hints) is not bool:raise Invalid('请选择是否额外查看字词线索。')
    terms,anchors,facets=_question(query)
    normalized=_norm(query)
    subjects=_subjects(normalized)
    focus=_cues(_FILLER.sub(' ',_QUERY.sub(' ',normalized)))
    relations=[p for p in _LEXICAL if p.search(normalized)]
    result=dict(compare=True,hints=hints,query=query,results=[],sources=0,units=[],converted=[],equivalent=[])
    if not db.execute("select 1 from sqlite_master where type='table' and name='inbox_items'").fetchone():
        return result
    counts=Counter();choices=[];weak=[];spares=[];excluded=set()
    for i,sid,name,title,text,url,at in db.execute("""select i.id,s.id,s.label,i.title,i.excerpt,i.url,i.created
            from inbox_items i join inbox_sources s on i.source_id=s.id
            where i.status='approved' and s.muted=0 order by i.id desc limit 600"""):
        if _different(subjects,normalized,title,text):excluded.add(i)
        elif hints:spares.append((i,sid,name,title,text,url,at))
        matched=set()
        header=terms&_words(title)
        phrases=[];clues=[]
        for quote in _passages(text):
            words=_words(quote)
            overlap=words&terms
            scope=_norm(quote)
            answer=sum(bool(f.search(scope)) for f in facets)
            hint=_soft(scope,overlap,anchors,focus,relations,answer) if hints else None
            if hint:clues.append((hint[0],quote,hint[1]))
            if not overlap or not (overlap&anchors):continue
            matched|=overlap
            phrases.append((quote,words,overlap,answer))
        if clues and i not in excluded:
            gain,quote,shown=max(clues,key=lambda x:x[0])
            weak.append(dict(gain=gain,origin=sid,numbers={},
                view=dict(id=i,source=name,title=title,excerpt=quote,url=url,created=at,
                          weak=True,match=shown)))
        if not matched:continue
        counts.update(matched)
        choices.append((i,sid,name,title,url,at,header,phrases))
    if not choices and not weak and not spares:return result
    weights={w:1.+math.log((len(choices)+1.)/(counts[w]+1.)) for w in terms}
    total=math.fsum(weights.values())
    def strength(keys):return math.fsum(weights[k] for k in sorted(keys))/total
    candidates=[]
    for i,sid,name,title,url,at,header,phrases in choices:
        if i in excluded:continue  # Preserve the original IDF of every surviving row.
        scored=[]
        for quote,words,overlap,answer in phrases:
            compatible=header|overlap
            # Support a short named object plus a changed way of asking.
            # Neither title words nor a possible answer marker can stand alone.
            covered=compatible&anchors
            literal=len(compatible)>=min(2,len(terms)) and len(compatible)*4>=len(terms)
            indirect=(answer and len(covered)>=min(2,len(anchors)) and
                      len(covered)*4>=len(anchors))
            if not (literal or indirect):continue
            if len(terms)>2 and len(overlap)<2 and not (answer or (header&anchors)):continue
            fit=answer/max(1,len(facets))
            gain=(strength(overlap)+.30*strength(anchors&overlap)+.18*strength(header)+
                  .38*fit+.02*len(overlap)/max(1,len(words)))
            scored.append((gain,quote,words,overlap))
        if not scored:continue
        gain,quote,words,overlap=max(scored,key=lambda r:r[0])
        candidates.append(dict(gain=gain,origin=sid,numbers=_numbers(quote),words=words,
              view=dict(id=i,source=name,title=title,excerpt=quote,url=url,created=at,match=sorted(overlap)[:8])))
    if spares and not candidates and not weak:weak=_extra(normalized,spares)
    selected=[];sources=set();quoted=set();seen=set()
    allow_hints=not candidates or re.search(r'分别|各自|各有|各是|对比|相比|[、与和]',normalized)
    for pool in (candidates,weak if allow_hints else []):
        limit=4 if pool is candidates else min(4,len(selected)+2)
        while pool and len(selected)<limit:
            best=max(pool,key=lambda c:(c['gain']*(.62 if c['origin'] in sources else 1.),
                                       c['view']['id']))
            pool.remove(best)
            # A tiny edit can reverse meaning, even when nearly every term overlaps.
            fingerprint=''.join(_norm(best['view']['excerpt']).split())
            if fingerprint in quoted or best['view']['id'] in seen:continue
            quoted.add(fingerprint);seen.add(best['view']['id']);selected.append(best);sources.add(best['origin'])
    # Weak references are shown separately. They cannot trigger a numeric
    # comparison, even when the quotation happens to contain a number.
    strong=[h for h in selected if not h['view'].get('weak')]
    result.update(results=[h['view'] for h in selected],sources=len(sources),**compare_measures(strong,normalized))
    return result
