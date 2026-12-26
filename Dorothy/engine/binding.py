"""Conservative surface binding of a two-episode Chinese account.

No history, scoring or lexical interpretation of outcomes. Names are local
handles for a single parse, not model features. Only focus() exposes a
surface name for local narration. Ambiguity means abstention.
"""
from __future__ import annotations

import re
import unicodedata
from typing import NamedTuple


class _Part(NamedTuple):
    raw: str
    visible: str
    end: str
    withdrawn: _Part | None = None


# Quoted or parenthesized speech stays in the event, but can never supply
# the subject of another event or prove the final reference.
_PAIRS = {'“':'”', '‘':'’', '「':'」', '『':'』', '《':'》', '(':')', '[':']',
          '【':'】', '"':'"', "'":"'"}
_CLOSERS = frozenset(_PAIRS.values())
_SEP = {',':'，', ';':'；', '。':'。', '.':'。', '?':'？', '!':'！', '\n':'。'}


def _split(text):
    parts, stack, masked = [], [], []
    start = 0
    for i,ch in enumerate(text):
        if stack and ch == stack[-1]:
            stack.pop()
            if (not stack and i+1 < len(text) and text[i-1] in '。!?'
                    and ch in '”’」』"' and text[i+1] not in _SEP):
                masked.append('#')
                parts.append(_Part(text[start:i+1].strip(), ''.join(masked).strip(), '。'))
                if len(parts) > 48:
                    return []
                start, masked = i+1, []
                continue
        elif ch in _PAIRS:
            if len(stack) >= 8:
                return []
            stack.append(_PAIRS[ch])
        elif ch in _CLOSERS:
            return []
        elif not stack:
            if ch not in _SEP:
                masked.append(ch)
                continue
            raw = text[start:i].strip()
            if raw:
                parts.append(_Part(raw, ''.join(masked).strip(), _SEP[ch]))
            if len(parts) > 48:
                return []
            start, masked = i + 1, []
            continue
        masked.append('#')
    if stack:
        return []
    raw = text[start:].strip()
    if raw:
        parts.append(_Part(raw, ''.join(masked).strip(), ''))
    return parts


# These patterns describe positions in a clause, not a roster of people,
# feelings, event categories, outcomes or predicted actions.
_HAN = r'[\u3400-\u9fff]'
_CODE = re.compile(r'(?:[A-Za-z](?:[A-Za-z0-9_-]{0,14}[A-Za-z0-9])?|[甲乙丙丁](?:方)?)')
_NICK = re.compile(r'[小阿老](?:' + _HAN + r'|[A-Za-z])')
_BOUND = re.compile(r'^\s*(?::|[-—–]{1,2}|\|)\s*')
_LABEL = re.compile(r'(' + _HAN + r'{2,4})(?:\s*(?::|[-—–]{1,2}|\|)\s*|\s+)')
# These are vocative suffixes, not a roll of people: no bare title or
# occupational group can establish a distinct referent by itself.
_TITLE = (r'(?:老师|同学|师[傅父兄姐弟妹]|医生|医师|经理|先生|女士|主任|教授|'
          r'博士|教练|护士|学[长姐弟妹]|同事|主管|校长|院长|组长|队长|警官|'
          r'工长|师长|部长|导师|助教|律师|阿姨|叔叔|[哥姐弟妹伯爷奶]{2})')
_TITLED = re.compile(r'(' + _HAN + r'{1,3}?|[A-Za-z][A-Za-z0-9_-]{0,12})' + _TITLE)
_TITLE_MOD = re.compile(r'^[新老小大好原副男女前后]$|^(?:[这那某各几一两每我你他她它您咱]|所有|全体|班里|学校|医院|公司)|'
                        r'(?:的|个|名|位|让|问|找|请|和|有|说|跟|跟着|当|是|给|叫|见|带|在|任课|值班)$')
_CODE_PLACE = re.compile(r'^(?:[区楼层站线组队场馆校院房路街店门室班栋座园厅厂]|号[楼房线站车]|[大小]组|项目|活动)')
_CODE_BOUND = r'[a-zA-Z0-9_-]'
_PERSONAL = re.compile(
    r'(?:(?:早就|先前|刚才|原本|当时|曾经|已经|之前|本来|只是|当初|一开始|其实|原先|'
    r'开始|这时|刚刚|一直|以前|并[非没不]|更正|改口|纠正|澄清|那天|这天|那次|这次|'
    r'刚|才|就|又|也|都|曾|先|还|没(?:有)?|不){0,3})'
    r'(?:说|告诉|转告|转述|答应|承诺|回复|回信(?!封)|答复|提议|表示|问我|约(?:我|好|了|定)|'
    r'保证|联系我|通知我|跟我|与我|和我|向我|对我|给我|帮我|替我|陪我|请我|拜托我)')
_PREAMBLE = re.compile(
    r'(?:(?:再后来|后来|起初|当时|当初|最初|先是|此前|之前|然后|随后|另外|接着|'
    r'再看|换成|反过来|另一方面|与此同时|反观|至于|而|可是|但是|但|不过|还有|'
    r'再是|其次|首先|紧接着|而后|其后|之后|接下来|再有|相反|回头|另一边|先前|早先|起先|'
    r'最开始|先看|再说到|先说到|另一回|另一次|一开始|前几天|前些天|刚才|'
    r'那天|上次|这次|那次|同一天|昨天晚上|昨天|今天|前天|明天|上周|上个月|'
    r'第[一二12](?:次|回|天|件事)|(?:上|下|这|那|前)一(?:次|回|天))\s*){0,3}')
_CALENDAR = re.compile(
    r'(?:(?:上|本|这|那|下)(?:个)?(?:星期|礼拜|周)[一二三四五六日天末]?|'
    r'(?:星期|礼拜|周)[一二三四五六日天末]|(?:上|本|这|那|下)(?:一|两)?(?:次|回|天|趟|个月)|'
    r'(?:今|明|后|昨|前|当|次|隔|同一)[天日]|[今明昨前][晨早晚夜]|'
    r'(?:第[一二12])(?:次|回|天|趟|件事)|'
    r'(?:早上|上午|中午|下午|傍晚|晚上|清晨|夜里|午后|凌晨|今晚|明晚))'
    r'(?:一早|早上|上午|中午|下午|傍晚|晚上|清晨|夜里|午后|凌晨)?\s*')
_TOPIC = re.compile(r'^(?:先|再|接着|然后|最后|首先|其次)(?:说(?:到|起|说)?|谈谈?|看(?:看)?|讲(?:讲)?)\s*:?\s*')
_LIST = re.compile(r'^(?:第[一二12](?:位|个|项|条|件事)?|[一二12])\s*[:、]\s*')
_INTRO = re.compile(
    r'(?:(?:我)?(?:本来|原本|一开始|曾经|后来|又|先|也|当时|已经|还)?'
    r'(?:听说|听人说|听到|看见|以为|误以为|原以为|记得|发现|听见)|有人说|据说|据我所知|'
    r'其实|并非|不是|并不是|更正|纠正|改口|澄清|'
    r'我(?:又|先|也|当时|之前|已经|原本)?(?:约|请|拜托|找|联系|问|邀请)(?:了|过)?|我?[和跟与])\s*:?\s*')
_FRAME = re.compile(
    r'(?:后来|随后|最后|接着|于是|现在|至于|另外|再后来|再之后|接下来|之前|此前|起初|那么|'
    r'(?:上|本|这|那|下|前)(?:一)?(?:回|次|周|个月)|第[一二12]次|昨天|今天|前天|明天|'
    r'那么|首先|其次|再说|接下来|先是|再是|而后|其后|与此同时|另一边|再后来|另一方面|换一件事|'
    r'同一天|第[一二12](?:件事|天|回)|再来看|过了一会儿?|紧接着|再过一天|'
    r'先前|早先|起先|最开始|另一回|另一次|一开始|前几天|前些天|刚才|'
    r'关于这件事|说回这件事|说起这件事|过了一(?:天|周|段时间)|过了几天)')
_BAD = re.compile(
    r'^(?:[我你您他她它咱谁这那该某各每别再没不又但而和跟与只仍未并却就才]|大家|对方|有人|后来|'
    r'当时|然后|接着|原来|原本|本来|之前|之后|开始|接下来|当天|上次|下次|'
    r'今天|昨天|前天|明天|后天|早上|上午|下午|晚上|中午|周末|周[一二三四五六日天]|'
    r'星期|上周|下周|本周|刚才|最后|第一次|第二次|结果|其实|因为|虽然|如果|据说|'
    r'听说|以为|才知道|说|转述|提到|表示|提议|告诉|改口|答应|承诺|约好|按约|帮忙|一起|同样|事情|消息|地点|时间|'
    r'见面|吃饭|上课|跑步|读书|工作|小心|小时|老是|小组|小事|'
    r'更正|纠正|澄清|改口|说明|当场|肯定|确定|突然|忽然|果然|明明|终于|同时|再次|'
    r'最终|才|发了|收到|确实|明早|明晚|昨晚|昨夜|今[早晚]|前天|那天|过后|仍然|'
    r'过了?|第[一二三四五六七八九十]|这几|那几|有时|临时|按时|随后|次日|过后|'
    r'原话|例子|备注|总结|问题|回答|原因|经过|当晚|'
    r'那时|上回|下回|昨日|今日|明日|前夜|凌晨|[春夏秋冬]天|[上下]旬|[今去明前]年|'
    r'中间|刚刚|一直|依然|已经|只是|当初|起初|刚好|接近|准时|正常|按期|按约|原定|'
    r'电话|短信|邮件|微信|通知|公告|广播|信息|报道|天气|计划|活动|比赛|报纸|电台|新闻|'
    r'运动|看书|唱歌|上班|下班|学习|练习|开会|游泳|滑雪|等车|踢球|骑车|跳舞|演出|'
    r'[前后几一二三四五六七八九十两]+(?:天|日|年|周|月|次|分钟|小时|秒))|'
    r'(?:公园|车站|商店|学校|机场|门口|广场|路口|附近|中心|大厅|'
    r'[区馆室楼校店站场镇村街路厅房园院桥市县局门巷厂栋]|[年月日号天]前|时[候间]|'
    r'大学|小学|中学|操场|社团|小组|剧组|班上|餐厅|公寓|礼堂|单位|上下班|'
    r'地方|前面|对面|旁边|[河海江湖路]边|岸边|外面|里面|[山坡]下|村口|地点|食堂|'
    r'站台|办公室|教室|班级|校门|学校|公司|部门|路线|地点|楼下|楼上|车间|食堂|附近|'
    r'团队|同伴|朋友|对方|其余|某人|他人|其他人|自己|有人|那位|一位|小队|'
    r'今早|今晚|前晚|隔天|次日|今晨|昨天|明早|早晨|傍晚|清晨|午夜|正午|当晚)$')
_JOINT = re.compile(r'^(?:和|与|跟|、|及(?!时)|还有|以及)(?![我你咱]|着)|^同(?:[小阿老甲乙丙丁]|[A-Za-z])')
_EXTRA = re.compile(
    r'(?:[阿老]|小(?![时事心组区]))' + _HAN + r'(?=说|答应|承诺|表示|告诉|约我|通知我|转述|那[天地时]|的)|'
    r'(?:找|约|和|跟|叫|请|让|带来?|给|对|向|联系|遇到|问|告诉|等|说|看见|提到|听到|转述)'
    r'(?:了)?(?:[阿老]|小(?![时事心组区]))' + _HAN)
_ANAPHOR = re.compile(r'前者|后者|前一个人|后一个人|另一个人|两个人|他们俩|她们俩|双方|彼此')
_ANOTHER = re.compile(
    r'(?:[向给跟让约找问请叫和与]|告诉|转述|遇到|联系)(?:了)?(?:' + _HAN + r'{1,3}'
    + _TITLE + r'|[A-Za-z][A-Za-z0-9_-]{0,15})|'
    r'(?:' + _HAN + r'{1,3}' + _TITLE + r'|[A-Za-z][A-Za-z0-9_-]{0,15})'
    r'(?=说|表示|承诺|答应|告诉|回应|称|转述|建议|问我|让我|叫我)|'
    r'(?:另一位|另一个|其他人|第三(?:位|个|个人)|还有一(?:人|位|个)|别人|大家)(?:也|还)?(?:说|表示|提到|告诉|转述)')
_LOCATIVE = re.compile(r'^(?:旁边|下方|上方|附近|周围|里面|外面|门口|下面|上面|对面|后面|前面|'
                       r'下(?:了|过|着)?[雨雪]|边上|周边|周围|以[东南西北])')
_NOMINAL = re.compile(r'^(?:令人|让人|使人|比以前|适合|有利于|有助于|让[我你]们?(?:很|更|觉得|感到)|有了)')
_UNNAMED_TURN = re.compile(r'^(?![他她你我您它这那])' + _HAN + r'{2,4}(?:昨天|今天|明天|后天|'
                            r'前天|上周|下周|本周|刚才|上个月|前几天)(?:也|还|就|才|没|会|来|去|在|已|又)')


def _marked(name):
    return bool(_NICK.match(name) or _CODE.fullmatch(name) or _TITLED.fullmatch(name))


def _mentions(name, value):
    # English handles are whole tokens. A single letter inside a different
    # name or an ordinary English word is neither an echo nor a second actor.
    if not name.isascii() and name not in value:
        return ()
    pattern = re.escape(name)
    if name.isascii():
        pattern = r'(?<!' + _CODE_BOUND + ')' + pattern + '(?!' + _CODE_BOUND + ')'
    return tuple(m.span() for m in re.finditer(pattern,value,re.ASCII|re.I))


def _edge(part):
    start = _preface(part.visible)
    if start and part.visible[start:].startswith('是'):
        start += 1
    rest = part.visible[start:]
    introduction = _INTRO.match(rest)
    prefix = ''
    if introduction:
        start += introduction.end()
        prefix = introduction[0].strip()
        rest = part.visible[start:]
    return start,prefix,rest


def _head(part):
    """Find a subject at the left edge, never by looking at the outcome."""
    start,prefix,rest = _edge(part)
    if not rest:
        return None
    label = _LABEL.match(rest)
    code = _CODE.match(rest)
    nick = _NICK.match(rest)
    title = _TITLED.match(rest)
    if title and _TITLE_MOD.fullmatch(title[1]):
        return None
    if (title and not _TITLE_MOD.search(title[1]) and not _BAD.search(title[1])):
        name, stop = title[0], title.end()
    elif code:
        name, stop = code[0], code.end()
        if _CODE_PLACE.match(rest[stop:]) or name.endswith('方') and rest[stop:].startswith('案'):
            return None
    elif nick:
        stop = nick.end()
        # A marked name is already delimited, even when '改口说' or
        # '没有再说' follows. Never absorb these words into the name.
        if len(rest) > 3 and rest[2] in ('子','儿',rest[1]) and not _PERSONAL.match(rest[2:]):
            stop = 3
        name = rest[:stop]
    else:
        # An unmarked Han name needs an independent predicate boundary.
        # Prefer the shortest valid name; do not silently swallow a negation.
        matches = [k for k in range(2,5)
                   if re.fullmatch(_HAN + '{' + str(k) + '}', rest[:k])
                   and _PERSONAL.match(rest[k:].lstrip())]
        if not matches and not label:
            return None
        stop = matches[0] if matches else len(label[1])
        name = rest[:stop]
    if _BAD.search(name) or re.fullmatch(_TITLE,name):
        return None
    tail = _BOUND.sub('',part.raw[start+stop:]).lstrip()
    return name, prefix, tail


# The reference must stand alone or be the grammatical object/subject of
# the final clause. A name embedded in a longer name is not a match.
_PERSON_OBJECT = re.compile(
    r'(?:约|找|请|叫|见|联系|遇到|拜托|问|让|邀请?|通知|交给|委托|托给|和|跟|对于|'
    r'说起|提起|想起|遇见|回忆|聊聊|记得|认识|提到|怎么看|看待|知道|'
    r'等|遇|见|接|请教|询问|致电|收到|碰[到见]|交谈|邀请|约见|委托|同|与|给|'
    r'看到|来自|看望|告诉|联络|咨询|求助|撞见|叫上|轮到|陪|的是|的人是|的对象是|向|听听|说说)'
    r'(?:过|上|的|的是|一下|到)?(?:了)?\s*$')
_TARGET = re.compile(
    r'(?:约|找|请|选|选择|叫|见|联系|遇到|见到|碰到|认识|拜托|问|让|约上|约见|邀|邀请|'
    r'通知|想起|想到|提起|说起|提到|想问|考虑|想找|想约|记得|还记得|轮到|关于|说说|'
    r'聊聊|换成|换作|说到|交给|托给|给|和|与|跟|由|对|去找|是|就|只剩|对象:|目标:|'
    r'回到|想听|想说|再看|说的是|是说|对于|怎么看待?|评价|回忆|觉得|认为|'
    r'碰见|撞见|遇见|看见|见过|等|等候|接|接到|收到|收到来自|来自|请教|提问|咨询|'
    r'询问|联络|求助|委托|叫上|约到|致电|转给|归还给|记起|聊到|看到|看望|'
    r'轮到|想到|想念|听到|听见|选中|说的是|至于|陪同|告诉|碰上|谈到|知道|同|陪|向|听听|先说)'
    r'(?:|见|过|到|上|回|的|的是|一下|一下子|一遍|一回|一趟|一眼|到了|过了|上了|了)\s*$')
_WITH = re.compile(r'(?:和|与|跟|陪|同|找|约)(?:了|过)?\s*$')
_SHARED = re.compile(
    r'^(?:在一起|同[行组桌班队车路事伴住]|一(?:组|队|块儿?|起|路|道|同|边|对|桌|班)|'
    r'搭(?:档|伴|车)|碰面|见面|聊天|联系|相处|合作|交换|讨论|交流|说话|通(?:了|过)?(?:电)?话|'
    r'共事|出门|回去|回家|再见|参加|谈(?:谈|话|一谈)|会面|交谈|聊聊|有关|相关)')
_REST = re.compile(
    r'^(?:[呢吗吧呀啊了么啦]*$|一起|一同|合作|帮|替|陪|来|去|再|继续|试试|聊|见面|'
    r'那(?:次|件|天|回|边|段)|这(?:次|件|天|回|边|段)|的(?:[那这]一?[次件段回])?(?:事|经历|情况|表现|消息|回答|承诺)|'
    r'做的事|说的话|做过的事|那人|[上下]次|的时候|那个时候|负责|'
    r'的(?:近况|回复|回信|邮件|答复|想法|意见|选择|安排|计划|来信|电话|名字|话|信|联系方式)|'
    r'本人|到场|到来|过来|请教|询问|求助|打(?:了|过)?电话|(?:发|回|写|寄)(?:了|过)?(?:消息|邮件|信息|短信|信)|'
    r'(?:今天|以前|明天|最近|这次|下次|那次)?(?:帮我|和我|跟我|陪我|给我|替我|向我)|'
    r'怎么样|怎么|怎样|如何|做了|发生|说过|当时|后来|之前|是否|到底|究竟|有没有|还会|会不会)')
_ASK = re.compile(r'吗|呢|么|如何|怎样|为什么|谁|哪[次个回]|多少|什么|是否|有没有|会不会')
_FOLLOW = re.compile(r'(?:你觉得|你说|你认为|你看)?(?:会|还会|该|应该)?(?:怎样|怎么样|如何|怎么办|怎么看|发生什么|可以吗|好吗)[呢吗呀]?')
_REPORTED = re.compile(r'(?:他|她|有人|别人|对方|' + _TITLE +
                       r')(?:曾经|刚才|又|还)?(?:说|问|提到|告诉|让我)|据说|听(?:人|谁|别人|他们)?说|转述|'
                       r'(?:提醒|交代|拜托|建议|吩咐|要求|告诉|喊|叫|劝|问)我|'
                       r'(?:[小阿老]' + _HAN + r'|[A-Za-z0-9_-]+)(?:说|问|提到|要求|让我)|'
                       r'^[^我你您]{2,4}(?:说(?:[过要我他她]|明天|现在|下次|想|打算|准备)|说$|让我|劝我|叫我|让你|希望我)')
_THIRD = re.compile(r'^(?:[他她]|别人|对方|有人|[小阿老]' + _HAN + r'|[A-Za-z][A-Za-z0-9_-]{0,15}|'
                    r'(?:(?![我你您咱])' + _HAN + r'){2,6}(?:想|打算|准备|决定|愿意|希望|要|提议|建议|'
                    r'计划|主张|要求|坚持|提出|同意|考虑|表示|请求|指定)(?:还|再|去|先|要|请|来|让){0,3}'
                    r'(?:找|邀|联系|问|约|见|请|等|认识|叫|选|跟|和|向|通知|拜托|交给|让))')
_OTHER_VOICE = re.compile(
    r'(?:他|她|别人|对方|有人|的(?:这|那)?个?人|[我你您咱]们?(?:的' + _HAN + r'{1,4}|'
    r'朋友|同伴|同事|邻居|室友|队友|家人|领导|亲戚|助手|搭档|同桌|[兄姐爸妈叔婶爷奶哥弟妹姑伯父母嫂]{1,3}))'
    r'(?:也|又|今天|明天|现在|还|刚才|就|只|更|是|早上|晚上|已经){0,3}'
            r'(?:想|打算|准备|决定|希望|让|说|叫|要求|建议|提议|主张|计划|告诉|指定|请我|请你|要|问)')


def _preface(s):
    # Take the longest complete temporal frame, not the leading part of
    # one. A preceding time or place must never consume an explicit 我/你.
    i = 0
    for _ in range(3):
        unit = s[i:]
        stop = _PREAMBLE.match(unit).end()
        for regex in (_CALENDAR,_LIST,_TOPIC):
            if match := regex.match(unit):
                stop = max(stop,match.end())
        if not stop:
            break
        i += stop
    return i


def _target(part, names):
    q = part.visible
    if len(q) > 160 or '#' in q or _ANAPHOR.search(q):
        return None
    hits = [(name,span) for name in names for span in _mentions(name,q)]
    if len(hits) != 1:
        return None
    name, (start,stop) = hits[0]
    before, after = q[:start].strip().rstrip(':').rstrip(),q[stop:].strip()
    if (_REPORTED.search(before) or _ANOTHER.search(before) or _TITLED.search(before)
            or _OTHER_VOICE.search(before)):
        return None
    author = before[_preface(before):]
    if (not author.startswith(('我','你','您','咱','下次','下回','这回','那回','现在','接着'))
            and (_THIRD.match(author)
                 or re.match(r'^[^我你您咱]{2,4}说(?:自己|他|她|我|你|要|想|打算|决定)',author))):
        return None
    if _WITH.search(before) and _SHARED.match(after):
        return name
    if not _REST.match(after):
        return None
    if not before:
        if after in ('','吧','呀') or part.end == '？' or _ASK.search(after):
            return name
    elif _TARGET.search(before) or re.search(r'(?:目标|对象|改为|改成|改选|改口|纠正|更正)(?:为|成)?$',before):
        return name
    return None


# For non-vocative Han names the two event openings can provide a
# boundary even if neither contains a speech verb. The surface echo must
# independently delimit one of them. Do not infer from a surname list or
# cut through the other event's negation, attribution or temporal scope.
_HAN_NAME = re.compile(_HAN + r'{2,4}')
_SCOPE_END = re.compile(r'[我你他她它咱没不未非无也已又还都并将让把才则要去给曾仅说是只的了在从和与跟先再后这那]|'
                        r'没有|并非|已经|改口|只是|之前|随后|以及|不是|其实|曾经')
_SUBJECT_CUE = re.compile(r'^(?:[没不未把曾将已]|原本|之前|本来|后来|刚刚|那天|那次|这次|'
                          r'当时|其实|正在|一直|已经|打算|准备|决定|只是|'
                          + _HAN + r'[了着过完]|[向替跟帮为对和给陪找]我)')
_HUMAN_ACT = re.compile(r'^(?:答应|承诺|约好|告诉|回复|转告|请我|帮我|陪我|拜托|邀请)')
_AMBIGUOUS = re.compile(r'^[刚才曾尚先]')
_MODIFIER = re.compile(r'^[就仍刚早晚常总正另真更愿却可想会能需敢应来等快慢别非把最须又再仅得很倒全做去在将给同被帮请向对替正约或跟吗]')


def _longer_nick(name, tail):
    return (_NICK.fullmatch(name) and len(tail) >= 3 and re.match(_HAN,tail)
            and not _SCOPE_END.match(tail) and not _MODIFIER.match(tail)
            and not _JOINT.match(tail) and not _LOCATIVE.match(tail))


def _forms(part, head, query):
    if head and _PERSONAL.match(head[2]):
        name,prefix,tail = head
        if (not _marked(name) and len(name) < 4 and _AMBIGUOUS.match(tail)
                and _PERSONAL.match(tail[1:]) and _target(query,(name+tail[0],))
                and not _target(query,(name,))):
            return ((name+tail[0],prefix,tail[1:]),)
        return (head,)
    if head and _marked(head[0]):
        name,prefix,tail = head
        # A longer nickname can only win by an exact terminal echo and
        # corroborating syntax. Two short nicknames already resolved below
        # are never lengthened by taking an outcome character.
        if _longer_nick(name,tail):
            return head,(name+tail[0],prefix,tail[1:])
        return (head,)
    start, prefix, rest = _edge(part)
    if head and _LABEL.match(rest):
        return (head,)
    options = []
    for n in range(2,min(4,len(rest))+1):
        name = rest[:n]
        title = _TITLED.fullmatch(name)
        # A final conjunction-like character is a possible name ending,
        # but only a matching predicate can delimit it in the other clause.
        # _JOINT still rejects "X 和 Y" and we never extend over a negation.
        interior = name[2:-1] if name.endswith('和') else name[2:]
        if (not _HAN_NAME.fullmatch(name) or _BAD.search(name)
                or re.fullmatch(_TITLE,name) or (_SCOPE_END.search(interior)
                                                 and not _target(query,(name,)))
                or title and _TITLE_MOD.search(title[1])
                or _CODE.match(name) or _NICK.match(name)):
            continue
        tail = _BOUND.sub('',part.raw[start+n:]).lstrip()
        if tail and not _JOINT.match(tail):
            options.append((name,prefix,tail))
    return options


def _addressed(query, name):
    start,stop = _mentions(name,query.visible)[0]
    before,after = query.visible[:start].rstrip(' :'),query.visible[stop:]
    if not _marked(name) and not after.strip() and re.search(r'想起(?:了)?$',before):
        return False
    if query.withdrawn and re.search(r'找|问|约|请|联系|拜托|见|等|邀请|叫|交给|致电|说的是',query.withdrawn.visible):
        return True
    return (_PERSON_OBJECT.search(before) or before.strip().endswith(('你觉得','你认为'))
            or not before.strip() and _ASK.search(after)
            and not after.startswith(('怎么样','如何','怎样')))


def _align(parts, heads, query):
    """Try only a unique, corroborated parse; never repair a third actor."""
    known = {}
    for h in heads:
        if h and _marked(h[0]):
            known.setdefault(h[0].casefold(),h)
    if len(known) > 2:
        return False
    if len(known) == 2:
        selected = _target(query,tuple(h[0] for h in known.values()))
        if selected:
            known.pop(selected.casefold())
            other,_,tail = next(iter(known.values()))
            anchor = next(h[2] for h in heads if h and h[0] == selected)
            # A short, unqueried nickname may just be the first two
            # characters of a longer one. Avoid emitting that last
            # character when the boundary has no independent support.
            if (_longer_nick(other,tail) and tail[1:3] == anchor[:2]
                    and tail[:2] != anchor[:2] and not _PERSONAL.match(tail)):
                return None
            return False
    i = next((j for j,p in enumerate(parts) if not _frame(p)),len(parts))
    if i + 1 >= len(parts):
        return False
    first = _forms(parts[i],heads[i],query)
    strong,weak = [],[]
    for j in range(i+1,len(parts)):
        if _frame(parts[j]):
            continue
        for right in _forms(parts[j],heads[j],query):
            for left in first:
                x,y = left[0],right[0]
                a,c = left[2],right[2]
                if (x.casefold() in y.casefold() or y.casefold() in x.casefold()
                        or min(len(a),len(c)) < 2):
                    continue
                selected = _target(query,(x,y))
                same = (a[:2] == c[:2] or a[0] in '把将被' and a[0] == c[0]
                        and a[-2:] == c[-2:])
                if not same:
                    # Without parallel predicates only a confirmed name
                    # or the single echoed subject may delimit a clause.
                    if not (heads[i] == left or selected == x and _SUBJECT_CUE.match(a)):
                        continue
                    if not (heads[j] == right or selected == y and _SUBJECT_CUE.match(c)):
                        continue
                if _NOMINAL.match(a) or _NOMINAL.match(c) or not selected:
                    continue
                # For an explicit repair, independent echoes of BOTH actors
                # plus parallel, delimited predicates are stronger evidence
                # than a solitary "是 X". Do not lower the bar for a lone
                # echo or for two predicates sharing no boundary.
                repaired = (same and query.withdrawn
                            and _reference_end(query.withdrawn,(x,y)) in ({x,y}-{selected})
                            and (_PERSONAL.match(a) or _SUBJECT_CUE.match(a)
                                 or _marked(x) or _marked(y)))
                if not (_addressed(query,selected) or same and _HUMAN_ACT.match(a) or repaired):
                    continue
                (strong if same else weak).append((j,left,right))
    matches = strong or weak
    if not matches:
        return False
    if (len({(left[0],right[0]) for _,left,right in matches}) != 1
            or len({j for j,_,_ in strong + weak}) > 1
            and len({right[0] for _,_,right in strong + weak}) > 1):
        return None
    j,left,right = matches[0]
    heads[i],heads[j] = left,right
    return True


_SCOPE = re.compile(
    r'[#“”‘’「」『』"《》]|[不没无未别勿否非]|据说|传闻|听说|说|转述|听到|告诉|消息|'
    r'以为|本以为|误会|猜|好像|似乎|可能|也许|如果|假如|其实|更正|纠正|改口|澄清|反而|但是|然而')
_OPEN = re.compile(r'^(?:再后来|后来|结果|之后|随后|到时|最终|当时|然后|接着|最后|当天|那天|事后)')


def _anonymous(left, right):
    """Remove shared complete setup clauses, never a longest string prefix.

    A character-level common prefix can erase '没有', a quotation marker,
    an attribution or the very object being contrasted.
    """
    first = 0
    while first+1 < min(len(left),len(right)):
        base = left[first]
        if base != right[first] or _SCOPE.search(base):
            break
        first += 1
    a, b = '，'.join(left[first:]), '，'.join(right[first:])
    opener = _OPEN.match(a)
    if opener and b.startswith(opener[0]) and min(len(a),len(b)) >= opener.end()+2:
        a, b = a[opener.end():], b[opener.end():]
    ka, kb = (''.join(c for c in s if c.isalnum()) for s in (a,b))
    if min(len(ka),len(kb)) < 2 or ka == kb:
        return None
    return a, b


_REPAIR_CUE = re.compile(
    r'(?:不对|不是|不|等等|不对不对|等一下|(?:刚才|刚刚|后来|之前|现在|最后)?(?:我)?(?:刚才|刚刚|之前|上句)?'
    r'(?:(?:说|写|打|记|弄|讲)错了?|改口了?|更正|纠正|改正|说反了)(?:一下)?|准确地说)[: ]*')
_REPLACEMENT = re.compile(r'^(?:而是|其实是|准确地说|更正|改口|纠正|(?:我)?改(?:为|成|找|约|请|问|选|联系|叫))')
_NEGATIVE_REF = re.compile(r'不是|不(?:再|想|打算|准备)?(?:是|要|去)?(?:约|问|找|请|选|叫|联系|见|等|邀)')
_ADDITIVE = re.compile(r'(?:也|还(?!是)|又|同时|另外)(?:想|去|准备|计划|打算|决定|要)?'
                       r'(?:再|先|去)?(?:约|问|找|请|选|叫|联系|见|等|邀)')
_REQUEST = re.compile(r'(?:想|要|希望|决定|计划|打算|准备|应该|还是)(?:先|再|去|要){0,2}'
                      r'(?:约|问|找|请|选|叫|联系|见|等|邀)')
_LAST_NOUN = re.compile(r'[了吧呢啊呀啦么吗 ]*')
_WHEN = re.compile(r'(?:[一二三四五六七八九十几两半\d]+(?:天|周|个?月|个?小时|分钟)|'
                   r'(?!.*(?:他|她|说|告诉|找|请|问|约|不是|没有|决定|认为))' + _HAN + r'{1,8})'
                   r'(?:之[前后]|以[前后]|[前后]|的时候|结束时|期间|那天)')
_SETTING = re.compile(r'(?:我|我们)(?:刚|已经|正好|正|又|先|才)?(?:到[了达]|来到|抵达|回到|走到|站在|坐在|在)'
                      r'[^#]{1,12}(?:[站厅口边楼室里外旁前后下]|附近|路上|途中)')


def _frame(part):
    return _FRAME.fullmatch(part.visible) or _CALENDAR.fullmatch(part.visible)


def _reference_end(part, names):
    """A withdrawn subject must really be the other actor, not a predicate
    of that actor or a reference to a relative. Check *both* once resolved.
    """
    name = _target(part,names)
    if name is None:
        return None
    _,end = _mentions(name,part.visible)[0]
    return name if _LAST_NOUN.fullmatch(part.visible[end:]) else None


def _could_refer(part, earlier):
    # Look for a complete echo at an event boundary; no unknown name is
    # silently erased to make the remaining two-person parse succeed.
    if not part.visible or len(part.visible) > 160 or '#' in part.visible:
        return False
    for p in earlier:
        for name,_,_ in _forms(p,_head(p),part):
            if _reference_end(part,(name,)):
                return True
    return False


def _terminal(parts):
    """Peel off a final request and at most one explicit repair. Never
    rewrite an event, a quote, an either/or question or a third speaker.
    """
    query = parts.pop()
    if parts and parts[-1].end == '，' and _FOLLOW.fullmatch(query.visible):
        query = parts.pop()
    q = query.visible
    if len(q)>160 or '#' in q:
        return None
    if q.count('而是') == 1 and _NEGATIVE_REF.search(q.partition('而是')[0]):
        left,_,right = q.partition('而是')
        if not right or _NEGATIVE_REF.search(right):
            return None
        return _Part('而是'+right,'而是'+right,query.end,_Part(left,left,'，'))
    cue,closed = False,False
    while len(parts)>2 and (_frame(parts[-1]) or _REPAIR_CUE.fullmatch(parts[-1].visible)):
        if _REPAIR_CUE.fullmatch(parts[-1].visible):
            cue = True
            closed |= parts[-1].end != '，'
        parts.pop()
    if len(parts)>2:
        previous = parts[-1]
        p = previous.visible
        # An isolated temporal or locative introduction after a sentence
        # break belongs to the request, not to the other person's episode.
        if (previous.end=='，' and parts[-2].end in ('。','；','！')
                and (_WHEN.fullmatch(p) or _SETTING.fullmatch(p[_preface(p):]))):
            parts.pop()
        elif cue or _REPLACEMENT.match(q) or _NEGATIVE_REF.search(q) or _NEGATIVE_REF.search(p):
            if _ADDITIVE.search(q):
                return None
            if _could_refer(previous,parts[:-1]):
                if _NEGATIVE_REF.search(q):
                    if cue or _NEGATIVE_REF.search(p):
                        return None
                    return parts.pop()._replace(withdrawn=query)
                if not cue and not _REPLACEMENT.match(q) and not _NEGATIVE_REF.search(p):
                    return None
                withdrawn=parts.pop()
                # A repair can precede, rather than follow, the name being
                # withdrawn. Only peel a standalone marker after a hard stop.
                if (len(parts)>2 and parts[-2].end in ('。','！','；')
                        and parts[-1].end=='，' and _REPAIR_CUE.fullmatch(parts[-1].visible)):
                    parts.pop()
                return query._replace(withdrawn=withdrawn)
            if _REQUEST.search(p) and previous.end=='，':
                return None
        elif previous.end=='，' and _ADDITIVE.search(q) and _could_refer(previous,parts[:-1]):
            return None
    # An isolated rejection closing the second event can invalidate the
    # account itself. Only a verified prior *request* licenses dropping it.
    if closed or re.search(r'(?:^|的|次|回)不是',q):
        return None
    return query


_JOINING = re.compile(r'^(?:[我你他她它咱您这那]|起初|不过|结果|最后|没|不|更正|改口|纠正|澄清|'
                      r'至于|但|后来|随后|当时|之后|之前|原来|其实|原本|据说|听说|终于|果然|才|又|还|也)')
_CONTINUED = re.compile(r'^(?:又|也|随后|还|刚才|先后|同时|接着|后来|已经|其实|改为|改口){0,2}')


def _unresolved_turn(part, previous, initial, query):
    # An unmarked third subject after a hard stop is not an automatic
    # continuation of the last actor. Across a comma the repeated predicate
    # itself may corroborate the competing subject. Preserve explicit
    # connective and correction clauses within the same episode.
    if _JOINING.match(part.visible):
        return False
    independent = previous.end in ('。','！','；') and not _preface(part.visible)
    for name,_,tail in _forms(part,None,query):
        if name in initial or len(tail) < 2:
            continue
        if independent:
            return True
        predicate = _CONTINUED.sub('',tail)[:2]
        if len(predicate)==2 and any(s.startswith(predicate) for s in initial.values()):
            return True
    return False


def _resolve(text: str) -> tuple[str,tuple[str,str]] | None:
    """Local handles live only inside this parse."""
    if type(text) is not str or not 0 < len(text) <= 4000:
        return None
    text = unicodedata.normalize('NFKC', text).replace('\r','\n').strip()
    if len(text) > 4000 or any(c not in '\n\t' and unicodedata.category(c) in ('Cc','Cf','Cs') for c in text):
        return None
    parts = _split(text)
    if len(parts) < 3:
        return None
    query = _terminal(parts)
    if query is None:
        return None
    # The introductory time frame may have preceded a withdrawn request
    # ("明天，先问 X，不对，问 Y"). It is not an outcome for either actor.
    if query.withdrawn:
        while len(parts)>2 and (_frame(parts[-1]) or
                (parts[-1].end=='，' and _WHEN.fullmatch(parts[-1].visible))):
            parts.pop()
    events,initial = {},{}
    actor = None
    heads = [_head(p) for p in parts]
    aligned = _align(parts,heads,query)
    if aligned is None:
        return None
    first_prefix = ''
    for i,(p,head) in enumerate(zip(parts, heads)):
        if p.end == '？':
            return None
        if actor and not head and not _marked(actor):
            start,prefix,rest = _edge(p)
            if rest.startswith(actor):
                tail = p.raw[start+len(actor):].lstrip(' :')
                if _PERSONAL.match(tail) or _SUBJECT_CUE.match(tail):
                    head = actor,prefix,tail
        if head:
            who, prefix, content = head
            if actor and who.casefold() == actor.casefold():
                who = actor
            if who != actor:
                if who in events or len(events) == 2:
                    return None
                if (actor and prefix and parts[i-1].end == '，'
                        and not (prefix == first_prefix or
                                 first_prefix.startswith('我') and prefix.startswith('我'))):
                    return None
                first_prefix = prefix
                events[who] = []
                initial[who] = content
                actor = who
            if _JOINT.match(content) or _LOCATIVE.match(content):
                return None
            if not _marked(who) and _NOMINAL.match(content):
                return None
            content = prefix + content
        else:
            if _frame(p) and i + 1 < len(heads) and heads[i+1]:
                continue
            if actor is None:
                if _frame(p):
                    continue
                return None
            if _UNNAMED_TURN.match(p.visible) or _unresolved_turn(p,parts[i-1],initial,query):
                return None
            content = p.raw
        if not content or _EXTRA.search(content) or _ANOTHER.search(content) or _ANAPHOR.search(content):
            return None
        if any(not (_TITLE_MOD.search(m[1]) or _BAD.search(m[1]))
               for m in _TITLED.finditer(content)):
            return None
        events[actor].append(content)
    if len(events) != 2:
        return None
    x,y = events
    if x.casefold() in y.casefold() or y.casefold() in x.casefold():
        return None
    selected = _target(query,(x,y))
    if selected is None:
        return None
    if query.withdrawn and _reference_end(query.withdrawn,(x,y)) not in ({x,y}-{selected}):
        return None
    if (len(x) == len(y) and len(x) >= 3 and x[1:] == y[1:]
            and {x[0],y[0]} in ({'大','小'},{'新','旧'},{'左','右'})):
        return None
    # A single unconfirmed name-final character can also be a modifier.
    # Do not put it into the anonymous channel or silently erase it.
    other = y if selected == x else x
    alt = initial[other]
    # 甲/乙/丙/丁 may also open an ordinary name. A single unmatched
    # ideograph at the start of otherwise parallel predicates could be a
    # name fragment. Abstain instead of including it in the anonymous read.
    if (other in ('甲','乙','丙','丁') and not _PERSONAL.match(alt)
            and any(_PERSONAL.match(alt[k:]) and alt[k:k+3]==initial[selected][:3]
                    for k in (1,2,3) if len(alt)>=k+3)):
        return None
    if (not _marked(other) and len(other) < 4 and _AMBIGUOUS.match(alt)
            and _PERSONAL.match(alt[1:]) and alt[1:3] == initial[selected][:2]
            and alt[:2] != initial[selected][:2]):
        return None
    # Unmarked strings such as a bare activity + colon are not reliable
    # names. Ask for either parallel person-directed predicates or an
    # explicit reference construction. Avoid asymmetric guesses where a
    # continuation of one named person's action looks like another name.
    marked = tuple(_marked(w) for w in events)
    if not aligned and not all(marked):
        first, second = events[x][0], events[y][0]
        parallel = bool(_PERSONAL.match(first) and _PERSONAL.match(second)
                        and first[:2] == second[:2])
        if any(marked) and not parallel:
            return None
        if not (_addressed(query,selected) or parallel and _HUMAN_ACT.match(first)):
            return None
    if any(_mentions(x,item) or _mentions(y,item) for group in events.values() for item in group):
        return None
    pair = _anonymous(events[selected], events[other])
    return (selected,pair) if pair else None


def bind(text: str) -> tuple[str,str] | None:
    """Numeric path: only (referenced event, other event), never the name."""
    resolved = _resolve(text)
    return resolved[1] if resolved else None


def focus(text: str) -> tuple[str,str] | None:
    """Local narration only: same surface subject and its normalized event."""
    resolved = _resolve(text)
    if resolved:
        selected,pair = resolved
        return selected,pair[0]
    return None
