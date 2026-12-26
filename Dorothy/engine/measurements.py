"""Dimensional checks for source comparison, independent of knowledge or reaction.
Exact decimal scaling only. A difference is a hint to check the excerpts,
never a verdict that two claims describe the same population or object.
"""
from decimal import Decimal
import re,unicodedata

_SCALE={}
for dimension,groups in {
    'length':[(1000000,'公里 千米 km'),(1000,'米 公尺 m'),(100,'分米 dm'),(10,'厘米 公分 cm'),(1,'毫米 mm')],
    'area':[(1000000,'平方公里 平方千米 km2'),(10000,'公顷'),(1,'平方米 平米 m2')],
    'mass':[(1000000000,'吨'),(1000000,'公斤 千克 kg'),(1000,'克 g'),(1,'毫克 mg')],
    'volume':[(1000,'升 l'),(1,'毫升 ml')],
    'duration':[(86400,'天'),(3600,'小时 h'),(60,'分钟 min'),(1,'秒 秒钟 s')],
    'speed':[(5,'km/h 公里/小时 千米/小时'),(18,'m/s 米/秒')],
    'price':[(10000,'万元'),(1,'元 人民币元')],
    'degree':[(1,'°c 摄氏度')],'ratio':[(1,'%')],'count':[(1,'次')],
    'week':[(1,'周')],'year':[(1,'年')]
}.items():
    for multiple,labels in groups:
        for label in labels.split():_SCALE[label]=(dimension,multiple)

_VALUE=re.compile(r'(?<![a-z0-9.])(?<![0-9],)([+\-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*('+
                  '|'.join(re.escape(x) for x in sorted(_SCALE,key=len,reverse=True))+
                  r')(?![a-z0-9])',re.ASCII)
_BOUNDARY=re.compile(r'[，,。！？;；!?\n、]')
# Only compare like attributes where an explicit name can be located in
# the same clause. More specific expressions win ties at a shared end.
_ALIASES={
    'price':{'停车':'停车|泊车|车位','票价':'门票|票价|入场费|入园费|票款|入馆费|游览票',
        '住宿':'住宿|房价|房费','餐费':'餐费|餐标|餐券','押金':'押金|保证金',
        '交通':'车费|车票|公交票|路费','邮费':'邮费|运费|快递费','报名':'报名费|注册费',
        '租借':'租金|租赁费|租车费|租借','优惠':'优惠|折扣|减免|节省|便宜','维护':'维护费|维修费',
        '材料':'材料费|工本费','服务':'服务费|手续费','原价':'原价|旧价|定价','现价':'现价|新价|折后价'},
    'length':{'长':'全长|长度|路线|里程|路程|总长|长约|长达|步道(?=约|共|长|为|是)|长(?=[为约达是]*$)','宽':'宽度|宽约|宽达|宽(?=[为约达是]*$)',
        '高':'高度|高约|高达|高(?=[为约达是]*$)','深':'深度|水深|深(?=[为约达是]*$)','海拔':'海拔','厚':'厚度|厚(?=[为约达是]*$)',
        '距离':'距离|间距|相距|离开','半径':'半径','直径':'直径'},
    'duration':{'车程':'车程|骑行|乘车|开车|驾车','步行':'步行|步程|走路|徒步',
        '等候':'等待|排队|等候','开放':'开放|营业|开馆|展期|持续展示','停车':'停车|泊车',
        '有效期':'有效|期限|借期|保质期','工期':'施工|工期|维修|修缮','课程':'课程|上课|授课'},
    'mass':{'净重':'净重|净含量|自重|自身重量','毛重':'毛重|含包装','载重':'承重|载重|限重|载荷'},
    'volume':{'容量':'容量|容积','消耗':'用量|耗水|耗油|消耗','余量':'剩余|余量'},
    'area':{'占地':'占地','建筑':'建筑面积','使用':'使用面积|实用面积','绿地':'绿地|绿化面积'},
    'degree':{'最高':'最高|上限','最低':'最低|下限','水':'水温','空气':'气温','室内':'室温|室内'},
    'ratio':{'湿度':'湿度','浓度':'浓度','增长':'增幅|增长|上涨','降幅':'降幅|减少|下降'},
}
_PATTERNS={k:[(role,re.compile(regex)) for role,regex in groups.items()] for k,groups in _ALIASES.items()}
_AUDIENCE=re.compile('成人|成年|全价|学生|儿童|小孩|老人|老年|半价|团体|单人|双人')
_QUALIFIER=re.compile('早场|晚场|上午场|下午场|工作日|双休日|节假日|淡季|旺季|[东西南北][线段区馆]|去程|返程|单程|往返|展开后|折叠后|原装|备用')
_CONTRAST=re.compile(r'以及|还是|相比|对比|[与和、及]|(?<![a-z])vs\.?(?![a-z])')

def separate(query,a,b):
    """Two distinct subjects in the question, not two estimates of one.

    Find opposing, literal two-character anchors on the two sides of a
    conjunction. If both are present in both excerpts, defer to field checks.
    This never contributes a fact to an excerpt.
    """
    if not _CONTRAST.search(query):return False
    a,b=map(lambda t:unicodedata.normalize('NFKC',t).lower(),(a,b))
    def side(text):
        words=set(re.findall(r'(?=([\u3400-\u9fff]{2}))|(?=([a-z0-9]{2,}))',text))
        left=right=False
        for x,y in words:
            w=x or y
            left|=w in a and w not in b
            right|=w in b and w not in a
        return left,right
    pieces=_CONTRAST.split(query)
    for first,last in zip(pieces,pieces[1:]):
        x,y=side(first[-10:]);p,q=side(last[:10])
        if (x and q) or (y and p):return True
    return False

def _role(group,near):
    labels=[(m.end(),-m.start(),role) for role,regex in _PATTERNS.get(group,())
            for m in regex.finditer(near)]
    role=max(labels)[-1] if labels else ''
    if group=='degree':
        # "最高气温" vs "最低气温" share their last noun; keep the qualifier.
        side=re.findall('最高|最低|上限|下限',near)
        if side and role not in ('最高','最低'):role+=':'+side[-1]
    if group=='price':
        targets=_AUDIENCE.findall(near)
        if targets:
            target={'成年':'成人','老人':'老年','小孩':'儿童'}.get(targets[-1],targets[-1])
            role+=':'+target
    return role

def numbers(quote):
    raw=unicodedata.normalize('NFKC',quote).lower().replace('−','-')
    out={}
    matches=list(_VALUE.finditer(raw))
    for m in matches:
        s,unit=m.groups()
        if len(s)>18:continue
        value=Decimal(s.replace(',',''))
        group,factor=_SCALE[unit]
        # Don't compare a single end of a range as a point measurement.
        head=_BOUNDARY.split(raw[max(0,m.start()-28):m.start()])[-1]
        if re.search(r'\d\s*(?:[-~–—至到])\s*$',head):continue
        if re.search(r'(?:[-~–—至到])\s*$',head) and re.search(r'\d',head):continue
        if re.match(r'\s*[-~–—至到]\s*[+\-]?\d',raw[m.end():]):continue
        if s.startswith('-') and m.start() and raw[m.start()-1].isdigit():continue
        role=_role(group,head)
        # A lone value may be introduced in the previous clause or
        # annotated after it. Don't borrow a role from a list of values.
        if not role and len(matches)==1:
            named={key for key,pattern in _PATTERNS.get(group,()) if pattern.search(raw)}
            inferred={_role(group,part) for part in _BOUNDARY.split(raw)}-{''}
            if len(named)>1 or len(inferred)>1:continue
            if len(inferred)==1:role=inferred.pop()
        qualifiers=set(_QUALIFIER.findall(raw if len(matches)==1 else head))
        if len(qualifiers)==1:role+='|'+qualifiers.pop()
        out.setdefault((group,role),{}).setdefault(unit,set()).add(value*factor)
    return out

def compare_measures(hits,query=''):
    exact=set();converted=set();equivalent=set()
    for j,a in enumerate(hits):
        for b in hits[j+1:]:
            if a['origin']==b['origin']:continue
            if query and separate(query,a['view']['excerpt'],b['view']['excerpt']):continue
            left,right=a['numbers'],b['numbers']
            for (g,r),x in left.items():
                for (h,s),y in right.items():
                    field,_,facet=r.partition('|');peer,_,other=s.partition('|')
                    if h!=g or field!=peer or (facet and other and facet!=other):continue
                    X=set().union(*x.values());Y=set().union(*y.values())
                    if X==Y:
                        if x.keys()!=y.keys():equivalent.add(' / '.join(sorted(x.keys()|y.keys())))
                        continue
                    for unit in x.keys()&y.keys():
                        if x[unit]!=y[unit]:exact.add(unit)
                    if x.keys()!=y.keys():
                        converted.add(' / '.join(sorted(x.keys()|y.keys())))
    return dict(units=sorted(exact),converted=sorted(converted),equivalent=sorted(equivalent))

def shift(hits):
    """Preserve the original literal-unit view for existing clients."""
    return compare_measures(hits)['units']
