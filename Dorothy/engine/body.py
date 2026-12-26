"""Deterministic body clock and the 12-channel boundary of the trained network.
No language model can call these methods. State advances on accepted events,
not on UI frames. Times are Unix seconds, movement is monotone on clock rollback.
"""
import math, re, unicodedata
from dataclasses import asdict, dataclass, replace

def bound(v): return max(0.,min(1.,float(v)))
def sat(v,k):return v/(v+k)

COMMANDS={
    'sleep':('睡','睡觉','去睡觉','快睡觉','睡吧','睡觉吧','睡啦','去休息','休息吧','去睡吧','先睡吧','去睡觉吧','睡觉啦',
             '去睡','休息一下吧','去休息吧','该睡了','睡一觉','睡一觉吧','该睡觉了','睡觉了','快去睡','快去睡觉','睡觉去','先睡觉','早点睡','早点睡吧','sleep','/sleep'),
    'wake':('醒','醒醒','睡醒','醒来','醒醒啦','叫醒','起床','起床啦','起来吧','起床吧','快醒醒','醒一醒','叫醒你','起床了',
            '唤醒','唤醒你','醒来吧','快起来','快起床','醒醒吧','起来啦','醒一醒吧','睡醒啦','该起床了','该醒了','wake','/wake'),
    'feed':('喂食','喂饭','吃饭','吃饭吧','吃饭啦','来吃饭','开饭了','开饭','吃东西','给你吃饭','吃点东西',
            '来吃吧','吃吧','该吃饭了','快来吃饭','吃饭了','吃点东西吧','吃饭去','快吃饭','过来吃饭','喂你吃饭','feed','/feed')
}
_NAME=re.compile(r'^(?:dorothy|多萝西|多萝茜|多洛西|多洛茜|鲸娘|小鲸)[,、\s:]*')
_DIRECT={
    'sleep':re.compile(r'(?:先|快|早点|早些|该|现在)?(?:去)?(?:睡一会儿?|睡会儿?|睡一觉|睡觉|休息一下|休息一会儿?|休息|睡)(?:去吧|吧|啦|去啦|喽|咯)'),
    'wake':re.compile(r'(?:快|该|赶快|快点)?(?:起床|醒一醒|醒醒|醒来|起来)(?:吧|啦|喽|咯)|该(?:起来|醒来|起床)了|快(?:点)?(?:起来|起床|醒醒|醒来)'),
    'feed':re.compile(r'(?:来|快|快来|赶紧|该|趁热|先|过来)?(?:吃点儿?(?:东西|饭|饭菜)?|吃一口|吃饭|吃)(?:吧|啦|喽|咯)|(?:趁热|快来|快|过来)(?:吃|吃点儿?|吃饭)'),
}
# A second clause must make sense as context for that *same* command.
# An unsupported clause, contradiction or request for another task vetoes
# the whole parse. Do not pick out imperatives from a narrative or quote.
_ASIDE={
    'sleep':re.compile(
        r'晚安(?:啦|哦)?|做个好梦|(?:等你醒了|明天|明早|睡醒了?)(?:我们)?再(?:聊|说|见)|'
        r'(?:现在|时间|天色)?(?:已经|都|太|很)?(?:不早|晚|很晚|夜深|天黑)了|'
        r'我(?:一会儿?|稍后|等下|待会儿?|马上)(?:再|就|也)?(?:去)?睡(?:觉)?|'
        r'我(?:把)?[^你他她说写叫问听让劝喊讲想梦别没不]{1,19}(?:好|完)(?:我)?(?:再|也|就)(?:去)?睡(?:觉)?'),
    'wake':re.compile(
        r'早(?:安|上好)(?:呀|啊)?|天(?:都|已经)?亮(?:了|啦)|太阳(?:都|已经)?(?:出来了|晒屁股(?:了|啦))|'
        r'新的一天开始了|闹钟(?:都|已经)?响了|早(?:饭|餐)(?:都|已经)?(?:做好|准备好|好)了'),
    'feed':re.compile(
        r'(?:我)?(?:给你|帮你|为你)(?:特意)?(?:准备|留|做|盛|带|煮|买|热|端)(?:好|了|来){1,2}'
        r'(?:(?:半|一|两|三|几)?(?:小|大)?[杯份碗盘盒块个点片])?(?:(?:小米|南瓜|红豆|绿豆|燕麦|杂粮|八宝|热|清|蔬菜|蛋|鸡蛋|番茄|鱼|牛肉|猪肉|海鲜|肉|米|炒|白|烤|全麦|奶油|水果){0,3}(?:粥|汤|饭|面条?|包子|点心|饼干|馒头|饺子|水果|面包|蛋糕|早餐|晚餐|午餐|东西))|'
        r'(?:饭菜?|早饭|早餐|午饭|晚饭|粥|菜|汤)(?:都|已经)?(?:做好|准备好|煮好|好|热好)了|趁热|小心烫'),
}
_REPORTED=re.compile(r'["“”‘’「」『』《》?()<>:;]|台词|转述|复述|如果|假如|要是|举例|翻译|'
                     r'是不是|能不能|想让|听说|说过|告诉|喊我|他说|她说|劝我|叫我|我说|不要|不用|并非|别|等一下|算了')


def _direct(s):
    s=re.sub(r'^(?:请你|请|你先|你)\s*','',s)
    s=s.rstrip(' \t!。.~呀啊')
    for key,alts in COMMANDS.items():
        if s in alts:return key
    return next((kind for kind,pattern in _DIRECT.items() if pattern.fullmatch(s)),None)


def command(text):
    """Care requires a direct imperative. In particular, a greeting is never enough."""
    s=_NAME.sub('',unicodedata.normalize('NFKC',text).strip().casefold())
    if item:=_direct(s):return item
    if len(s)>94 or _REPORTED.search(s):return None
    clauses=[v.strip() for v in re.split(r'[,。!.~\n]+',s) if v.strip()]
    if not 2<=len(clauses)<=4:return None
    # Single-word fragments acceptably name buttons in isolation but are
    # ambiguous inside prose. Multi-clause requests need a firmer signal.
    active={v:k for v in clauses if (k:=_direct(v))}
    if len(set(active.values()))!=1:return None
    if not any(v.startswith(('你','请','快','趁热','过来','来吃','该')) or
               v.endswith(('吧','啦','咯','喽','醒醒','醒一醒')) for v in active):return None
    kind=next(iter(active.values()))
    if all(v in active or _ASIDE[kind].fullmatch(v) for v in clauses):return kind
    return None

@dataclass
class Body:
    at:float
    energy:float=.90
    battery:float=1.
    pressure:float=.35
    satiety:float=.85
    strain:float=0.
    quiet:float=0.
    asleep:bool=False
    last_turn:float=0.
    last_meal:float=0.
    nights:int=0
    reviewed:int=0
    last_sleep:float=0.
    def __post_init__(self):
        if any(type(x) not in (float,int) or not math.isfinite(x) or not 0<=x<=1 for x in
               (self.energy,self.battery,self.pressure,self.satiety,self.strain)): raise ValueError('body range')
        if any(type(x) not in (float,int) or not math.isfinite(x) or not 0<=x<253402300799
               for x in (self.at,self.last_turn,self.quiet,self.last_meal,self.last_sleep)): raise ValueError('time')
        if type(self.asleep) is not bool or any(type(x)!=int or x<0 for x in (self.nights,self.reviewed)):
            raise ValueError('sleep state')
    @property
    def load(self):
        return bound(.45*self.pressure+.35*(1-self.battery)+.20*self.strain)
    def project(self,ts):
        t=max(self.at,float(ts))
        hours=(t-self.at)/3600
        if not hours:return replace(self)
        slow=0 if self.asleep else min(hours,max(0.,2-self.quiet))
        pressure=(self.pressure*math.exp(-hours/4.2) if self.asleep else
                  1.-(1-self.pressure)*math.exp(-hours/18.2))
        full=bound(self.satiety-hours/(22 if self.asleep else 14))
        # A meal changes available energy. Do not penalize the same deficit
        # a second time as a fixed preference in a motor or language layer.
        energy=.9+(self.energy-.9)*math.exp(-hours/(2 if self.asleep else 6))
        return replace(self,at=t,pressure=pressure,battery=bound(self.battery+.008*slow+.09*(hours-slow)),
                       energy=energy,satiety=full,quiet=self.quiet+hours,
                       strain=self.strain*math.exp(-hours/(.8 if self.asleep else 2.5)))
    def care(self,kind,turns):
        if self.asleep:
            if kind!='wake':return self,'请先叫醒 Dorothy。'
            return replace(self,asleep=False,nights=self.nights+1,reviewed=turns),'醒来了。'
        if kind=='wake':return self,'已经醒着了。'
        if kind=='sleep':
            return replace(self,asleep=True,last_sleep=self.at),'已入睡。叫醒后才能继续聊天或吃饭。'
        if kind=='feed':
            if self.satiety>=.98:return self,'已经吃饱了。'
            if self.last_meal and self.at-self.last_meal<120:return self,'刚吃过，过一会儿再喂吧。'
            amount=min(.45,1.-self.satiety)
            return replace(self,satiety=bound(self.satiety+amount),energy=bound(self.energy+.22*amount),
                           last_meal=self.at),'吃过了，饱腹感已更新。'
        raise ValueError('unknown care event')
    def sense(self,text):
        if self.asleep:raise ValueError('asleep')
        # Incoming stimulus is measured by information volume, never by
        # sentiment, morality, user identity or online praise.
        size=min(1.,len(text.strip())/140.)
        return replace(self,battery=bound(self.battery-.07*(.08+.70*size)),
                       strain=bound(self.strain+.014*size),quiet=0.)
    def after(self,delivered):
        n=len(delivered.strip())
        if not n or self.asleep:raise ValueError('invalid receipt')
        size=min(n,140)/140.
        cost=.006+.0001*min(n,140)
        return replace(self,energy=bound(self.energy-cost),satiety=bound(self.satiety-cost*.22),
                       battery=bound(self.battery-.07*(.06+.72*size)),quiet=0.,last_turn=self.at,
                       strain=bound(self.strain+.015*size))
    @property
    def lines(self):
        # Resource limit, not an evaluation of the other speaker.
        reserves=min(self.energy,self.battery*.65+.35,1.-self.pressure*.65,
                     .50+self.satiety*.5,1.-self.load)
        return 1 if reserves<.38 else 2 if reserves<.63 else 3
    def sensors(self,overlap,counts,age,contacts):
        low,high=sorted(sat(int(c),4.) for c in counts)
        gap=bound((self.at-self.last_turn)/86400) if self.last_turn else 0.
        return [self.battery,self.energy,self.pressure,self.load,bound(overlap),(self.lines-1)/2.,
                low,high,sat(max(0,age),20.),sat(contacts,20.),sat(self.reviewed,20.),gap]
    def summary(self):
        return {**asdict(self),'load':self.load,'budget':self.lines}
