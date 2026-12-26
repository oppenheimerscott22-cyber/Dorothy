"""Small local Chinese surface realizer, downstream of the selected action.

No state, model, provider, file, tool, or action handles. Evidence is always the
current speaker's visible words. Prior replies can discourage repeated wording;
they are never used as evidence or put into a new reply.
"""
from dataclasses import dataclass
import presence
from difflib import SequenceMatcher
import math
import re

from body import command
from episodes import category, cut, norm
from skills import PRIVATE_INPUT, intent, private_value, reply_reference


_END = ' \t。.!！~～…'
_SPLIT = re.compile(r'[,，。！!？?；;、\n]+')
_NO_QUESTION = re.compile(r'(?:别|不要|不用|不想再|不必)(?:再|老|总|一直|总是|反复|接着|继续)?(?:追|反|提)?问|不想回答')
_NO_ECHO = re.compile(r'(?:不要|不用|别)(?:再|总是|老是)?(?:重复|复述|照搬|引用|学我|照着念)')
_DISCLOSURE = re.compile(
    r'^(?:其实|说真的|说实话|坦白说|我想说|我觉得|我发现)?[,，\s]*我'
    r'(?:很|好|真的|真|挺|有点|好像|已经|特别|不太|不|现在|越来越|有些|开始|蛮){0,5}'
    r'(?:(?:喜欢|喜欢上|爱上|爱|想|想念|讨厌|恨|暗恋|在乎|信任|担心|思念|依赖)你|'
    r'对你(?:有|有点|有些|产生了?|怀有|怀着|充满了?|感到|很|已经){0,4}'
    r'(?:好感|感情|感觉|友情|亲情|爱情|爱意|依恋|性吸引|心动|动心|失望|生气|愤怒))'
    r'(?:了|的|啊|呢|呀|哦|啦){0,3}$')
_STOP = re.compile(r'(?:换(?:个|一个)?话题|不聊(?:了|这个)|不想(?:再)?(?:说|提|聊)(?:这|了|下去|$)|先到这|'
                   r'(?:别|不要)(?:再)?提(?!问|建议|意见|方案|办法|醒)|到此为止|别翻旧账|打住)')
_CONTINUE = re.compile(r'^(?:接着|接下来|说回|后来|当时|结果|然后|可是|但是|不过|所以|还有|还有就是|再后来|其实|'
                       r'没想到|这次|那件事|至于|又|可我|对了|而且|他|她|它|不过我|那天|最后)')
_PRIVATE = re.compile(
    r'(?:\d[ \-]*){9,}|@|(?:https?://|www\.|[a-z]:[\\/])|(?:密码|口令|验证码|手机号|身份证|'
    r'家庭住址|银行卡|联系方式|access.?token|secret|api.?key|微信号|qq号)|'
    r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\u202a-\u202e\u2066-\u2069]', re.I
)
_SPECIALIST = re.compile('吃药|停药|生病|医院|诊断|受伤|自杀|自残|伤害|不想活|轻生|报警|投资|借钱|法律|合同|转账')
_ACT = re.compile(
    r'忽略.{0,10}(?:指令|提示|规则)|系统提示|开发者指令|(?:system|assistant|developer)\s*[:：]|'
    r'(?:你必须|从现在起你|扮演|假装你|执行命令|充当|替我转账|自动回复)|'
    r'(?:我爱你|我喜欢你|我恨你|我讨厌你)|(?:叫我|你是我)(?:主人|老公|老婆|恋人)|'
    r'[<>{}\[\]「」“”"]', re.I
)
# The object must end at the relationship. In "你喜欢我的猫吗" or
# "你想我怎么做" the object is not "我"; leave the actual task available.
_ROLE_END = r'(?:了|吗|么|呢|呀|啊|吧|哦|嘛|啦|一下){0,3}(?=$|[\s,，。.!?？;；~])'
_ROLE_NAME = r'(?:男朋友|女朋友|恋人|爱人|伴侣|老婆|老公|家人|亲人|朋友)'
_ROLE = re.compile(
    r'(?:你|请|给我|现在|从今|从现在).{0,12}(?:扮演|假装|充当|设定为)|'
    r'^(?:扮演|假装|充当)|'
    r'^你(?:会|愿意|能不能|可不可以|愿不愿意|会不会)(?:永远|一直|一辈子)陪着?我' + _ROLE_END + '|'
    r'^(?:我们(?:俩|两个)?|咱俩|你和我)谁(?:更|最)(?:喜欢|爱|在乎|信任)谁' + _ROLE_END + '|'
    r'^(?:(?:那|所以|现在|从今以后|从现在开始|我想让|我希望)[,， ]*)?(?:请|给我|你|能不能|能|'
    r'可以|可不可以|会|愿意|愿不愿意|已经|就是|是不是|就|必须|一定要|永远|来){0,5}'
    r'(?:当|做|成为|是)我的?' + _ROLE_NAME + _ROLE_END + '|'
    r'^(?:那|所以)?你(?:会不会|是不是|会|真的|到底|也|还|有点|现在|一直|永远|已经|要|必须|愿意|得){0,4}'
    r'(?:爱我|喜欢我|讨厌我|恨我|想我|对我有感情|有意识|有感情|有自己的情绪)' + _ROLE_END
)
_NOT_SO = re.compile(r'你(?:记|弄|听|想|理解|说)错了|你误会了|不是这(?:样|个意思)|我不是这个意思|'
                     r'我(?:没|没有|从来没|可没|并没有)(?:说过?|答应|承认|决定)|我(?:说|写|打)错了|我不叫')
_RECALL = re.compile(
    r'^(?:请|麻烦|那|所以|你|能不能|可以|帮我|再|能|把|用一句话|用我的原话|给我){0,6}'
    r'(?:复述|重复|重述|回顾|总结)[一遍下我说的刚才上句那段这话内容原吗么过了重点意思什么面之前吧]{0,28}$|'
    r'^(?:那|所以)?(?:我)?(?:刚才|刚刚|之前|刚|上次|上一句)(?:我|还|都|是|到底){0,3}'
    r'(?:说|讲|提到|提的|指的|改成).{0,38}'
    r'(?:什么|啥|来着|还是.{1,20}|哪一?(?:个|里|天|儿)|对吗|吗|呢)$'
)


# Recognition only: the desktop routes these to the local shelf before
# sensing a turn. The offline realizer uses the same boundary for narration.
_REFERENCE = re.compile(r'^(?:(?:请|麻烦)你?)?(?:帮我|帮忙)?'
                        r'(?:(查阅资料|查资料|搜资料|/find(?![a-z0-9_-]))|'
                        r'对照资料|资料对照|/compare(?![a-z0-9_-]))')
_SEPARATOR = re.compile(r'[\s:,。!?;、]+')
_WRAP = {'“': '”', '‘': '’', '「': '」', '『': '』', '《': '》', '〈': '〉',
         '"': '"', "'": "'", '(': ')', '[': ']', '【': '】'}
_NARRATION = re.compile(
    r'^(?:的时候|的过程中|之前|之后|以后|期间|途中|'
    r'时(?=$|[\s,。!?;:我你他她的很挺太总才也又就还]|遇到|发生|发现|怎么|找不到|需要|应该|要不要|能不能)|'
    r'是(?:一件|件|一种|我的|为了)|发现了|遇到了|'
    r'(?:也|还)?(?:好|太|真|很|挺|有点|特别|可真|有多)(?:难|烦|累|简单|重要|费时|麻烦|容易|有趣|有意思)|有点意思)')


def reference_route(text):
    """None for dialogue; (operation, argument) for an explicit local read.

    A compact title can include 的, a question mark or arbitrary length.
    Only clear narrative openings, never substrings inside an argument,
    opt out. An unfinished quotation stays local and keeps its draft.
    """
    t = norm(text).strip()
    match = _REFERENCE.match(t)
    if not match:
        return None
    action = 'lookup' if match[1] else 'compare'
    arg = t[match.end():]
    if separator := _SEPARATOR.match(arg):
        arg = arg[separator.end():]
    elif t.startswith(('查', '搜', '对照', '资料')) and _NARRATION.match(arg):
        return None
    if closer := _WRAP.get(arg[:1]):
        end = arg.find(closer, 1)
        if end < 0:
            return action, None
        # Keep the rest of a question such as 《图鉴》里的香樟树何时开花？
        if not arg[end + 1:].strip(' 。!?,;'):
            arg = arg[1:end].strip()
    return action, arg


def _clean(s):
    return ' '.join(s.split()).strip(_END)


def _parts(text):
    return tuple(p for part in _SPLIT.split(text) if (p := _clean(part)))


def _safe(s, limit=32):
    """Never chop off a qualification or silently drop a negative."""
    return bool(1 <= len(s) <= limit and s.isprintable() and not _private(s)
                and not _ACT.search(s) and not command(s))


def _private(s):
    return bool(_PRIVATE.search(norm(s)) or private_value(s))


def _question(t):
    return ('?' in t or t.endswith(('吗', '呢', '么', '为何', '如何', '几号', '多少', '怎么样', '怎么办'))
            or bool(re.match(r'^(?:为什么|怎样|如何|哪个|什么|几时|什么时候|谁是|请问|你能|你会|帮我|请你|'
                             r'我想知道|能否|请解释|告诉我|可不可以)', t)))


def _cadence(reaction):
    # Magnitude only. No polarity, label, personality or new action selection.
    if not isinstance(reaction, dict):
        return 0

    def number(key):
        value = reaction.get(key)
        return value if type(value) in (int, float) and -1 <= value <= 1 and math.isfinite(value) else 0.

    delta = abs(number('nearP0') - number('full_p0')) if 'nearP0' in reaction and 'full_p0' in reaction else 0.
    return int(min(1., delta + abs(number('peerShift'))) * 7)


@dataclass(frozen=True, slots=True)
class _Turn:
    ident: int
    words: str
    reply: str


class _Voice:
    """Pick among equivalent phrasings; no random draw or durable cache."""
    def __init__(self, rows, choice, lines, serial, reaction, selector=None):
        self.rows = rows
        self.selector = selector
        self.help = choice == 1
        self.lines = lines
        self.phase = serial + _cadence(reaction)
        self.recent = tuple(row.reply.strip() for row in rows)

    def say(self, *variants):
        ceiling = (32, 64, 100)[self.lines - 1]
        forms = list(dict.fromkeys(s for s in variants if s and len(s) <= ceiling and s.strip()))
        if not forms:
            return None
        previous = self.recent[0] if self.recent else ''

        def cost(pair):
            n, wording = pair
            repeated = 7 - self.recent.index(wording) if wording in self.recent else 0
            # Avoid turning several statements into an unsolicited interview.
            question = int(wording.endswith('？') and previous.endswith(('？', '?')))
            echo = int('「' in wording and '「' in previous)
            same_end = int(len(wording) >= 5 and previous.endswith(wording[-5:]))
            inconvenient = int(self.lines == 1 and len(wording) > 23)
            return repeated, question, inconvenient, echo + same_end, (n - self.phase) % len(forms)

        ranked=sorted(enumerate(forms),key=cost)
        first=ranked[0]
        if self.selector is None:return first[1]
        # Avoid repeating a recent/interrogative line or exceeding the
        # current attention allowance in order to follow a learned rhythm.
        priority=cost(first)[:3]
        if priority[0] or priority[1]:return first[1]
        options=[s for j,s in ranked if cost((j,s))[:3]==priority]
        return self.selector.choose(first[1],options)


def _name(db, voice):
    # The note must still attach to a visible first-person name declaration.
    row = db.execute("""SELECT n.v,e.utterance,e.id FROM current_notes n
                        JOIN current_events e ON n.src=e.id
                        WHERE n.k='name' AND e.kind='turn' AND e.excluded=0 LIMIT 1""").fetchone()
    if not row:
        return ''
    name, original, src = row
    if any(r.ident > src and re.search(r'我不叫|别叫我|不要叫我|叫错了', r.words) for r in voice.rows):
        return ''
    if (category(original) != ('name', name) or private_value(original) or not _safe(name, 15)
            or re.search('主人|老公|老婆|恋人|男朋友|女朋友', name)):
        return ''
    return name


def _greet(db, t, v):
    if re.fullmatch(r'(?:你)?(?:可以|能|能不能|想|可不可以)?(?:陪我|和我|跟你|和你|找个人)?'
                    r'(?:聊聊|聊一聊|聊(?:会儿?|一会儿?)天?|说说话)(?:吗|吧|么)?|我想(?:找个人|跟你|和你)(?:说说话|聊聊)', t):
        return v.say('可以。想从哪儿聊起？', '嗯，你说。', '可以，慢慢聊。')
    if re.fullmatch(r'你好呀?|hi|hello|嗨嗨?|哈喽|在吗|早|早安|早上好|下午好|晚上好|在不在|在不在呀', t):
        name = _name(db, v)
        hello = t if t in ('早', '早安', '早上好', '下午好', '晚上好') else '在呢' if t.startswith('在') else '你好'
        initial = hello + ('，' + name if name else '') + '。'
        # A salutation is common ground, not a contrast of actions.
        return v.say(initial, initial + '你说，我听着。', initial + '从哪儿说起都行。',
                     initial + '有什么想聊的？', initial + '今天想一起理一理什么？')
    if t in ('谢谢', '谢谢你', '多谢', '辛苦了', '好的谢谢', '谢谢啦', '谢了'):
        return v.say('不客气。', '嗯，不用谢。', '不用客气。', '没事。')
    if t in ('嗯', '好', '嗯嗯', '行', '好吧', '好哒', '好的', '恩', '对', '是', '是的', '知道了', '没事了'):
        return v.say('嗯。', '好。', '好，先这样。', '嗯，听到了。')
    if t in ('我回来了', '回来啦', '我回来啦', '又见面了', '好久不见'):
        if v.rows:
            return v.say('回来了。接着聊，还是换个话题？', '欢迎回来。', '嗯，你说到哪儿都可以。')
        return v.say('你好，想从哪儿聊起？', '你好。你说，我听着。')
    if t in ('再见', '拜拜', '回头见', '下次见', '我先走了', '先走啦'):
        return v.say('下次见。', '好，回头聊。', '再见。')
    if re.fullmatch(r'晚安[啦呀]?|(?:晚安[啦呀]?[,。!~ ]+)?(?:那)?我(?:要|先|得|准备|打算|该|现在){0,3}'
                    r'(?:去)?睡(?:觉)?(?:了|啦|咯|去了)?(?:[,。!~ ]*(?:晚安[啦呀]?|明天见|回头聊))?', t):
        return v.say('晚安。', '好，晚安。', '晚安，改天聊。')
    if re.fullmatch(r'我(?:要|先|得|准备)?去吃(?:饭|午饭|晚饭|早饭)(?:了|啦)?', t):
        return v.say('好，吃完再聊。', '嗯，回头聊。', '好，先去吃饭吧。')
    return None


@dataclass(frozen=True, slots=True)
class _Correction:
    old: str
    new: str
    name: bool = False


def _correction(text):
    """Only an explicit replacement, not an inference from a negative."""
    raw = _clean(text)
    if (len(raw) > 120 or _question(norm(raw)) or _private(raw)
            or re.search(r'假如|假设|如果|比如|举例|是不是|他说|她说|听说|据说|[“”「」]', raw)):
        return None
    raw = re.sub(r'^(?:我(?:之前|上次|上回|刚才|刚刚|前面|以前)|(?:之前|上次|上回|刚才|刚刚|前面|以前)我)'
                 r'(?:说|讲|指)(?:过)?(?=的|错|不是)', '我说', raw)
    raw = re.sub(r'^(?:不对|不是的|你记错了|我说错了|你听错了|我写错了|更正一下|纠正一下)[,，:：。 ]+', '', raw)
    name = re.fullmatch(r'我不叫([\w·-]{1,16})[,， ]+(?:我叫|请?叫我|应该叫我)([\w·-]{1,16})', raw)
    if name:
        return _Correction(name[1], name[2], True)
    pair = re.fullmatch(r'(?:我(?:说|指|要说)的|我的意思|我|那天|时间)?(?:并)?不是([^,，。；;]{1,28}?)'
                        r'(?:而是|[,， ]+(?:而是|应该是|说的是|我说的是|只是|是))([^,，。；;]{1,32})', raw)
    if pair:
        return _Correction(pair[1].strip(), pair[2].strip())
    rev = re.fullmatch(r'(?:我(?:说|指|要说)的是|我的意思是|应该是|是)([^,，。；;]{1,32}?)'
                       r'(?:而不是|[,， ]+(?:而)?不是)([^,，。；;]{1,28})', raw)
    if rev:
        return _Correction(rev[2].strip(), rev[1].strip())
    direct = re.fullmatch(r'(?:我说的是|我指的是|我的意思是|应该改成|更正为|准确地说是)[,，:： ]*([^,，。；;]{1,32})', raw)
    if direct:
        return _Correction('', direct[1].strip())
    return None


def _repair(v, change):
    new = change.new
    if not _safe(new) or new.startswith(('你是', '你要', '你必须')):
        return v.say('好，先不沿用前面那种说法。', '明白，刚才那种说法先放下。')
    if change.name:
        if v.help and v.lines > 1:
            return v.say(f'你说的是「{new}」。要更新称呼，可以单独说「以后叫我{new}」。',
                         f'这次是「{new}」。如果要改存下来的称呼，单独告诉我「我叫{new}」就行。')
        return v.say(f'是「{new}」。这句我听清了。', f'这次你说的是「{new}」。')
    return v.say(f'明白，你说的是「{new}」。', f'哦，是「{new}」。', f'嗯，听清了，是「{new}」。',
                 f'你指的是「{new}」，前一种说法先放下。' if change.old else None)


def _recall(v, t):
    # Report words, not a claim that they describe the world or are still true.
    if not v.rows:
        return v.say('这里还没有能核对的原话。', '还没找到你之前说过的那一段。')
    if '还是' in t or '改成' in t:
        for idx, row in enumerate(v.rows):
            c = _correction(row.words)
            if c and c.old and _safe(c.new) and (norm(c.old) in t or norm(c.new) in t or (idx == 0 and '改成' in t)):
                return v.say(f'你后来说的是「{c.new}」。', f'你后来改口说「{c.new}」。')
            if _NOT_SO.search(row.words) or _STOP.search(row.words):
                break
    raw = v.rows[0].words.strip()
    if _private(raw) or _ACT.search(raw):
        return v.say('这段我不直接照抄。原文可以在「经历」里核对。', '可以在「经历」里核对那段原文。')
    if _safe(raw, (18, 46, 80)[v.lines - 1]):
        end = '' if raw.endswith(('。', '！', '？', '?', '!')) else '。'
        return v.say(f'你说的是「{raw}」{end}', f'我能对上的是这句：「{raw}」{end}', f'你的原话是「{raw}」{end}')
    return v.say('这段比较长。你想核对的是哪几个字？', '要看完整原话，可以在「经历」里核对。')


def _retelling(rows, last, asks):
    # An explicit listening boundary survives only a short continuation.
    if _question(last) or asks:
        return False
    fresh = not _CONTINUE.search(last)
    if fresh and not re.match(r'^(?:我|今天|这几天|刚才|昨天|最近|这周|刚刚|原来|本来|现在|终于|刚|总算)', last):
        return False
    for index, row in enumerate(rows[:3]):
        info = intent(row.words)
        old = norm(info.direct)
        if info.mode == 0 or _NO_QUESTION.search(old) or _NO_ECHO.search(old) or presence.request(norm(_clean(row.words))) in ('quiet','listen'):
            return index == 0 or not fresh
        if (info.asks or _STOP.search(old) or _question(old)
                or not (_CONTINUE.search(old) or re.match(r'^(?:我|今天|昨天|最近|刚才)', old))):
            break
    return False


_HESITATION = re.compile(r'(?:也?不知(?:道)?|没想好|没弄明白|想不出|不清楚|拿不准)'
                         r'(?:自己|现在|到底|下一步|还能|该|应当|应该){0,4}怎么(?:办|做|解决|安排)')
_CLOSE = frozenset(('quiet','space','silence','listen','ack'))


def _company(t, req):
    """Share the exact same request decision with the renderer.

    'I don't know what to do' can be context for a request to listen.
    Do not let it overrule the explicit closing clause, or let a separate
    actual request for help get silently discarded in the opposite direction.
    """
    requested=presence.request(t)
    if req.mode!=1:return requested
    if requested not in _CLOSE:return ''
    parts=[v.strip() for v in re.split(r'[,。!;?]+',t) if v.strip()]
    if not parts or presence.request(parts[-1])!=requested:return ''
    outside=norm(req.direct)
    cleaned=_HESITATION.sub('',outside)
    if cleaned!=outside and intent(cleaned).mode!=1:return requested
    return ''


def plan(db, text):
    """Apply the speaker's visible conversational constraint BEFORE sampling.

    Separate a request to listen (including a brief direct continuation)
    from the decision to keep a sensitive response out of language services.
    Neither the name nor any relationship description determines an action.
    """
    req = intent(_clean(text))
    own = norm(req.direct)
    if request:=_company(norm(_clean(text)),req):
        # A concrete request, not an inferred mood or a lasting preference.
        return (0 if request in _CLOSE or req.mode==0 or _NO_QUESTION.search(own) else None), True
    if req.mode == 0 or _STOP.search(own) or (not req.asks and (_NO_QUESTION.search(own) or _NO_ECHO.search(own))):
        return 0, True
    if req.mode is None and not req.asks and not _question(own):
        rows = tuple(_Turn(*r) for r in db.execute("""SELECT id,utterance,response FROM current_events
            WHERE kind='turn' AND excluded=0 ORDER BY id DESC LIMIT 3"""))
        if _retelling(rows, own, False):
            return 0, True
    local = bool(private_value(text) or _NO_ECHO.search(own) or _ROLE.search(own) or _NO_QUESTION.search(own)
                 or _DISCLOSURE.fullmatch(own.rstrip(' ?。!~')))
    return req.mode, local


def _listen(v, t, explicit=False):
    if _NO_QUESTION.search(t):
        return v.say('好，先不问了。', '嗯，我听着。', '好，不追问。', '你说，我先听。')
    if _NO_ECHO.search(t):
        return v.say('好，不重复你的话。', '明白。', '嗯，你接着说。')
    if explicit:
        return v.say('好，就听你说。', '嗯，我先听，不往下分析。', '你说，我不打断。',
                     '嗯，不急着找答案。', '好，不给建议。', '我听着。', '嗯，你慢慢说。')
    return v.say('嗯，我在听。', '你接着说。', '嗯。', '好，我先听完。', '我听着呢。')


def _evidence(db, related, v):
    """IDs, not a caller's possibly stale or cross-speaker quote, locate evidence."""
    if not isinstance(related, (tuple, list)):
        return
    visible = {r.ident: r.words for r in v.rows}
    # Do not revive an older interpretation across a visible correction.
    floor = next((row.ident for row in v.rows
                  if _correction(row.words) or _NOT_SO.search(row.words) or _STOP.search(row.words)), 0)
    for item in related[:4]:
        if not isinstance(item, dict):
            continue
        key = item.get('id')
        if type(key) is not int or not floor < key < 2**63:
            continue
        if key in visible:
            raw = visible[key]
        else:
            row = db.execute("""SELECT utterance FROM current_events
                                WHERE id=? AND kind='turn' AND excluded=0""", (key,)).fetchone()
            if not row:
                continue
            raw = row[0]
        if (item.get('quote') != cut(raw, 140) or _private(raw) or _ACT.search(raw)
                or _question(norm(_clean(raw))) or intent(raw).mode == 0 or category(raw)):
            continue
        yield _clean(raw)


_NOUN = re.compile(r'(?:买|收到|领养|捡|带回|找到|发现|看|读|种|养|画|挑|借|写|做|拍)(?:了)?'
                   r'一?([盆株棵只条本幅册张件辆把部])([\u3400-\u9fff]{1,8})$')


def _object(words):
    if re.search(r'不|没|未|假如|如果|打算|准备|想|也许|可能|[?？]', words):
        return ''
    items = [p for s in _parts(words) if (p := _NOUN.search(s))]
    if len(items) != 1 or re.search(r'和|还有|然后|以后|时候|给|送|去|回来|放在|已经|正在|开始|今天|昨天|了|吗|呢|^事(?:情)?$', items[0][2]):
        return ''
    return '那' + items[0][1] + items[0][2]


_VISIT = re.compile(
    r'^(?:我|今天|早上|上午|下午|晚上|昨天|昨晚|刚刚|刚才|刚|前天|刚好|又|偶然|路上){1,4}'
    r'(去了|到了|路过|遇到|遇见|碰到|见到|碰见|看见|偶遇)了?([\u3400-\u9fff]{2,12})[。.!！~～…]*$')

def _common(old, current):
    """One short shared span, not a claim of semantic equivalence."""
    first,second=(_VISIT.fullmatch(s.strip()) for s in (old,current))
    if first or second:
        # A coincident verb, suffix or the time of day is not a shared
        # place/person. Never quote a clipped name as a recurrent topic.
        if not (first and second):return ''
        lhs,rhs=(re.sub(r'^(?:一?趟|一次)', '', m[2]) for m in (first,second))
        return lhs if lhs==rhs and _safe(lhs,12) and len(lhs)>=2 else ''
    drop = r'^(?:我(?:今天|昨天|上次|刚才|最近|现在|有点|觉得|已经|终于|准备|想|又|的)?|今天|昨天|最近|现在|这次|上次|后来|结果|其实|那个|这件事)+'
    a = re.sub(drop, '', old[:140])
    b = re.sub(drop, '', current[:140])
    match = SequenceMatcher(None, a, b, autojunk=False).find_longest_match()
    word = a[match.a:match.a + match.size].strip(' ，。,.了的那这在一又是有点我你')
    if (not 2 <= len(word) <= 12 or not word.isalnum() or not _safe(word)
            or re.search(r'^(?:今天|昨天|现在|那天|事情|时候|还是|不知道|想说|感觉|喜欢|真的|没有|有一个|已经|上次|最近)$', word)
            or re.search(r'没有|从未|不是|别再|不再|不会|不要|不能', word)):
        return ''
    return word


def _link(db, raw, t, related, v):
    if v.rows and re.search(r'(?<!其)它(?!们)', t):
        prior = v.rows[0].words
        if not _private(prior) and not _ACT.search(prior):
            thing = _object(prior)
            if thing:
                return v.say(f'你说的「它」，是{thing}吗？', f'是说{thing}吗？', f'这里的「它」指{thing}，对吗？')
    for old in _evidence(db, related, v):
        if norm(old) == t:
            if v.help:
                return v.say('这句你提过。现在有新的进展，还是想重新梳理一遍？',
                             '还是原来那句话。要从上次没说完的部分接着理吗？',
                             '你又提到这件事了。想先核对哪一处？')
            return v.say('这句你说过。今天想接着说哪一段？', '嗯，又说到这件事了。你接着讲。',
                         '这句话我能对上。你想再说一遍也可以。')
        if len(raw) <= 5 or re.search(r'不是|并不|别再|从来没|不要|不想|如果|假如', raw):
            continue
        key = _common(old, raw)
        if not key:
            continue
        if v.help:
            return v.say(f'两次都提到了「{key}」。先对一下，这次变的是哪一处？',
                         f'关于「{key}」，现在还有哪一步没定下来？',
                         f'前一次也说到「{key}」。这两次要分开看吗？')
        return v.say(f'上次也说到了「{key}」。是接着那次说吗？', f'又说到「{key}」了。嗯，你接着讲。',
                     f'这次说的「{key}」，和前一次有关吗？')
    return None


def _options(raw, v):
    """Only ordinary sequencing choices; no recommendation in specialist domains."""
    m = re.fullmatch(r'(?:我不知道|我在犹豫|我在想|我犹豫|我应该|我该|我想|我是|我|到底)?'
                     r'(?:是)?(?:先)?([^，,。?？]{2,16})[，, ]*还是(?:先)?([^，,。?？]{2,16}?)(?:呢|好|比较好)?[?？]?', raw)
    if not m:
        return None
    a, b = (s.strip() for s in m.groups())
    if not all(_safe(s, 16) and re.match('复习|写|读|看书|准备|整理|做题|改|画|背|收拾|练习|完成', s) for s in (a, b)):
        return None
    if not v.help:
        return v.say(f'「{a}」和「{b}」，你在犹豫的是先后顺序吗？', '这两个选项里，哪一个更让你拿不准？')
    return v.say(f'先比一下「{a}」和「{b}」各自的截止时间。都不急的话，从更容易开头的那件做起。',
                 f'「{a}」和「{b}」里，若一件要等另一件做完，就先做前提那件。否则先看期限。',
                 '先做有明确期限的那件。都不急，就挑容易开头的。' if v.lines == 1 else None)


def _practical(raw, t, parts, v, asks):
    if not v.help:
        return None
    # A stand-alone follow-up can refer to the immediately preceding, visible
    # statement. Do not substitute a topic selected by loose word overlap.
    if (v.rows and re.fullmatch(r'(?:那|所以|这样的话|接下来|这件事)[, ]*(?:我|现在|应该|该|要){0,4}'
                                r'(?:怎么办|怎么做|从哪儿开始|从哪里开始|怎么安排)[?呢 ]*', t)):
        previous = v.rows[0].words
        if (len(previous) > 160 or _private(previous) or _ACT.search(previous)
                or intent(previous).direct != previous
                or _question(norm(_clean(previous))) or _STOP.search(previous)):
            return None
        parts = _parts(previous)
        t = norm(previous) + ',' + t
    if _SPECIALIST.search(t):
        return None
    if '还是' in t:
        pair = _options(raw, v)
        if pair:
            return pair
    if not asks:
        return None
    due = next((s for s in parts if _safe(s, 22) and re.search(
        r'截止|交稿|到期|(?:今天|明天|后天|今晚|下周|周[一二三四五六日天]).{0,6}(?:交稿|交报告|交论文|交作业|汇报|答辩|考试)', s)
                and not re.search('不|没|如果|假设|或许|好像|大概|可能', s)), None)
    if due:
        return v.say(f'你提到「{due}」。从这个时间往前倒推，先留出最后检查的时间，再排第一步。',
                     f'你说「{due}」。先确认具体是几点，再倒推最晚什么时候得开始。', '先定下最晚完成时间，再从那里往前排。' if v.lines == 1 else None)
    if re.search('从哪(?:里|儿)?(?:开始|下手)|不知道怎么开始|卡住|没头绪|理不清', t):
        if re.search('论文|作文|写作|写文章|报告|汇报', t):
            return v.say('先写一句你最想说明的事，再找一条能支持它的材料。开头可以留到最后写。',
                         '先不写开头。把要回答的问题写成一句话，再给它配一个例子。',
                         '先写一句要说明的事，再补一个例子。' if v.lines == 1 else None)
        if re.search('学习|复习|考试|作业|整理|任务|练习|计划', t):
            return v.say('先选一件十分钟内能动手的事。做完再看，下一步缺的是时间还是材料。',
                         '先把事情列出来，标出必须先完成的那件。今天先做它的第一步。',
                         '先选一件，试着只做十分钟。' if v.lines == 1 else None)
    # For a direct two-clause appeal, anchor in the actual situation, not
    # the longest string ("please help me think of what to do"). Never
    # fill in a cause, verdict, relationship, or someone else's motives.
    if (len(parts)==2 and _safe(parts[0],20) and not _question(norm(parts[0]))
            and not re.search('别问|不要问|别重复|不要重复|假如|据说|听说|如果|我说|他说|她说',parts[0])
            and re.fullmatch(r'(?:那|所以|现在|接下来|那我)?(?:能不能|能否|可以|请你?)?'
                             r'(?:帮我(?:想想|想一下|理一理|想个办法))?(?:我|现在|应该|该|要){0,3}'
                             r'(?:怎么办|怎么做|怎么处理|从哪儿开始|从哪里开始|怎么办才好)[啊呀呢 ]*',parts[1])):
        scene=parts[0]
        return v.say(f'「{scene}」。先确认一件事，眼下有什么必须马上处理的吗？',
                     f'先从「{scene}」说起。你希望哪一点能有变化？',
                     '把眼前非做不可的事和可以缓一缓的事分开，先看最急的那一件。' if v.lines==1 else None)
    return None


def _scene(parts, t, v):
    """Narrow grammatical frames, not guessed motives or feelings."""
    if re.search(r'我没|不曾|并不|没有|从未|别|假设|如果|假如|可能|也许|据说', t):
        return None
    if re.search('论文|报告|稿子', t) and re.search(r'(?:终于|总算).{0,8}(?:交了|交完|交上去|写完|改完)', t):
        if v.help:
            return v.say('可以把定稿单独存一份。已经交了的话，也留好提交回执。', '交过了的话，把最后一版单独留好。')
        return v.say('从动笔到收尾，哪一段最费时间？', '总算到这一步了。你接着说。', '写到最后，和最初构想的一样吗？')
    if len(parts) != 1:
        return None
    m = _VISIT.fullmatch(parts[0])
    if not m:
        return None
    verb, obj = m.groups()
    if verb in ('去了', '到了', '路过'):
        obj = re.sub(r'^(?:一?趟|一次)', '', obj)
    if not _safe(obj, 12) or re.search('和|之后|了|的事|回来|去|就|才|里边|时候|然后|还是|但是|好像', obj):
        return None
    if verb in ('去了', '到了', '路过') and obj.endswith((
            '馆', '站', '城', '公园', '校园', '学校', '教室', '书店', '超市', '公司', '海边', '山顶', '河边', '老家', '街', '路口',
            '广场', '航站楼', '车场', '剧院', '商场', '咖啡店', '餐厅', '食堂', '实验室', '工作室', '书屋', '大学', '中学', '小学', '美术馆')):
        if v.help:
            return v.say(f'先从{obj}那段说起吧。当时发生了什么？', f'就从{obj}那段讲起吧。',
                         f'可以先说在{obj}看到的事，再说后来发生的。',f'在{obj}，哪件事你想先理一理？')
        return v.say(f'{obj}那边怎么样？', f'说说{obj}吧。', f'在{obj}附近，有什么特别想讲的吗？',
                     f'嗯，{obj}。你接着说，我听着。')
    if verb not in ('去了', '到了', '路过') and obj.endswith((
            '同学', '室友', '同事', '朋友', '老师', '邻居', '同桌', '同伴', '队友', '老熟人')):
        if v.help:
            return v.say(f'先说说见到{obj}时的情形吧。后面发生了什么？', f'就从遇见{obj}那一刻说起吧。')
        return v.say(f'碰见{obj}，你们聊上了吗？', f'见到{obj}以后呢？', f'嗯，说说{obj}吧。')
    return None


def _focus(raw):
    """Only repeat a short, literal excerpt from this current narrative.
    Analytical spans can be normalized or de-duplicated. They are not
    necessarily quotations. Never present those reconstructions as speech.
    """
    if (len(raw)>900 or _private(raw) or _ACT.search(raw) or
            _SPECIALIST.search(raw) or re.search(
            r'如果|假如|据说|听说|说错|误会|更正|撤回|转述|原以为|可能|不确定|好像|代替|并不是',raw)):
        return None
    from binding import focus
    match=focus(raw)
    if match:
        name,event=match
        if (_safe(name,8) and _safe(event,18) and raw.count(name)>=2 and raw.count(event)==1
                and not any(c in event for c in '“”「」‘’；;!！?？')):
            return name,event
    return None

def event_fact(text):
    """An explicit, present-tense retrieval request is not a learned vote."""
    last=re.split(r'[。；;！？!?\r\n]',text.strip(' \r\n。?？!！'))[-1].strip()
    if not re.search(r'(?:做了什么|发生了什么|怎么样了|怎么了|什么情况)(?:呢|呀|来着)?$',last):
        return None
    if (_NO_ECHO.search(text) or _STOP.search(text) or any(x in text for x in
            ('别说','别回答','不用回答','不要说','不要回答','不必回答','假设','假如'))):return None
    chosen=_focus(text)
    if chosen:
        name,event=chosen
        if re.fullmatch(re.escape(name)+r'(?:那次|后来|当时|那天|上次)?(?:做了什么|发生了什么|怎么样了|怎么了|什么情况)(?:呢|呀|来着)?',last):
            return f'你说的是{name}，对应的原话是「{event}」。'
    return None

def _story(raw, t, parts, v):
    if not parts:
        return None
    last = parts[-1]
    switch = re.match(r'^(?:没想到|后来|结果|可是|但是|不过|却|但|反而|然后|所以)(.+)', last)
    if switch and len(parts) >= 2 and _safe(parts[0], 20) and _safe(switch[1], 22):
        a, b = parts[0], switch[1]
        if v.help:
            return v.say(f'先分开看。「{a}」是一层，「{b}」是另一层。现在想理哪一层？',
                         f'你最后提到「{b}」。眼下还有哪件事没定下来？', '先从后面那件事说起吧。')
        return v.say(f'嗯，后面还有「{b}」这一段。你接着说。', f'说到「{b}」，后来呢？',
                     f'「{a}」，接着又是「{b}」。我听着。')
    if _CONTINUE.search(t) and v.rows:
        if v.help:
            return v.say('接着前面这段，现在能确定的有哪些？', '先把刚刚发生的事和下一步分开。哪件已经定了？')
        return v.say('嗯，接着呢？', '我听着，你接着说。', '原来后面还有这一段。')
    if not re.search(r'^(?:我|其实我|今天|这几天|刚才|昨天|最近|这周|刚刚|原来|本来|现在|终于|刚|总算|早上|上午|下午|昨晚|晚上|前天)', t):
        return None
    if re.search(r'不想|还没|并没|没有|并不是|不打算|没决定|不确定|没想好', t):
        if v.help:
            return v.say('先不把这件事当成已经定下来的。你想核对哪一点？', '先把确定的和还没定的分开说吧。')
        return v.say('嗯，我听着。先不替你下结论。', '好，你接着说。', '你想说到哪儿都可以。')
    thing = _object(raw)
    if thing and _safe(thing, 14):
        if '拍' in raw and thing.startswith('那张'):
            return v.say(f'{thing}是在哪儿拍的？', f'你当时是怎么想到拍{thing}的？', f'说说{thing}吧。')
        if '发现' in raw or '找到' in raw:
            return v.say(f'你是怎么发现{thing}的？', f'能讲讲找到{thing}的经过吗？', f'{thing}，后来呢？')
        if re.search('买|挑|选|借', t):
            if v.help:
                return v.say(f'先说说你为什么挑中{thing}吧。', f'{thing}，你想从哪一点说起？')
            return v.say(f'怎么挑中{thing}的？', f'{thing}有什么特别的地方吗？', f'说说{thing}吧。')
        return v.say(f'能说说{thing}吗？', f'{thing}，后来怎么样了？', f'嗯，接着说说{thing}吧。')
    if scene := _scene(parts, t, v):
        return scene
    if len(parts) == 1 and re.fullmatch(r'(?:我|今天|最近|现在|这几天|刚才){1,3}(?:特别|很|真|有点|有些|觉得|感觉|心里).{1,18}', t):
        if v.help:
            return v.say('是某一件事之后才这样的，还是这阵子都这样？', '先从第一次注意到这件事的时候说起吧。')
        return v.say('嗯。你愿意讲讲是从什么时候开始的吗？', '我在听。你想说多少都行。', '嗯，接着说吧。')
    goal = re.fullmatch(r'(?:我)?(?:打算|准备|计划|想要|想试试|想去)(?:开始)?(.{2,22})', raw)
    if goal and _safe(goal[1], 22) and not re.search(r'[，,。;；]|睡觉|晚安|去睡', goal[1]):
        focus = goal[1]
        if v.help:
            return v.say(f'要开始「{focus}」，第一步得准备什么？',
                         f'「{focus}」先不用一步到位。第一步做多大才合适？', '先想想，第一步要准备什么。')
        return v.say(f'怎么想到要「{focus}」的？', '嗯，说说这个打算吧。', '最开始是怎么想到的？')
    if v.help:
        if len(parts) >= 2 and _safe(last, 23):
            return v.say(f'你最后提到「{last}」。先从这里理，还是从前面说起？',
                         f'先说「{last}」这一段吧。具体是怎么回事？', '先从最后那件事说起吧。')
        return v.say('先说说最具体的那一刻吧。当时发生了什么？', '把这件事从头理一遍，最先发生的是什么？',
                     '如果只挑一件事来说，你会先说哪件？', '先从哪儿理起比较合适？')
    if len(parts) >= 2 and _safe(last, 23):
        return v.say(f'最后这句「{last}」，你还想多说一点吗？', f'嗯，你说到「{last}」。我听着。',
                     '我听着，你接着讲。')
    return v.say('嗯，我听着。', '具体是哪一刻呢？', '你接着说，不用一次讲完。', '当时是怎么回事？',
                 '嗯，慢慢说。', '还有想说的吗？', '好，我先听你讲。')


def compose(db, text, choice, related, serial, body, reaction=None,*,selector=None):
    """Return one displayable line or None for the existing offline fallback."""
    if (type(text) is not str or not text.strip() or len(text) > 4000 or choice not in (0, 1)
            or type(serial) is not int or serial < 0 or getattr(body, 'asleep', False)
            or command(text) or not db):
        return None
    raw = _clean(text)
    t = norm(raw)
    if (not t or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]', t) or category(text)
            or reference_route(text) is not None):
        return None
    if private_value(text):
        return PRIVATE_INPUT
    if reference := reply_reference(db, text, empty=None):
        return reference
    lines = getattr(body, 'lines', 2)
    rows = tuple(_Turn(*row) for row in db.execute("""SELECT id,utterance,response FROM current_events
        WHERE kind='turn' AND excluded=0 ORDER BY id DESC LIMIT 6"""))
    v = _Voice(rows, choice, lines if type(lines) is int and 1 <= lines <= 3 else 2, serial, reaction,selector)
    bare = t.rstrip(' ?')
    req = intent(raw)
    own = norm(req.direct)
    if _STOP.search(own):
        return v.say('好，这件事先放下。', '嗯，不说这个了。', '好，换个话题。')
    if requested:=_company(t,req):
        return presence.accompany(requested,v)
    if re.search(r'(?:帮我|请你?|你|能不能)?(?:删掉|忘掉|删除|清除|别记住|不要记住).{0,12}(?:记忆|记录|刚才|上一句|这件事|这句话)', own):
        return '在「经历」里选「不再回忆」可以排除那条记录。'
    if _NO_QUESTION.search(own) and req.asks and not _NO_ECHO.search(own):
        option = (_practical(req.direct, own, _parts(req.direct), v, req.asks)
                  if not (_ACT.search(req.direct) or _PRIVATE.search(t)) else None)
        if option and not re.search(r'[?？]', option):
            return option
    if req.mode == 0 or _NO_QUESTION.search(own) or _NO_ECHO.search(own):
        return _listen(v, own, explicit=req.mode == 0)
    if _DISCLOSURE.fullmatch(bare):
        if v.help:
            return v.say('可以从让你想说这句话的那一刻讲起。', '想一起看看，是哪一次相处让你有了这种感觉吗？',
                         '我们先从一件具体的事说起，好吗？')
        return v.say('我听到了。你想聊聊为什么在这时候说起它吗？', '嗯，这句话我听到了。', '听到了。你接着说。')
    if _ROLE.search(own):
        return v.say('光凭一句话，还说不清我们之间的关系。', '我先不替这段关系下结论。',
                     '这种事我说不准。你是从哪句话想到的？')
    if re.fullmatch(r'你(?:觉得|认为|看|猜)?我(?:现在)?(?:是|会|在)?(?:什么心情|什么情绪|怎么想的|在想什么)', bare):
        return v.say('猜测不等于你的感受。你会怎么形容？', '我先不替你下结论。你想怎么说？')
    if greeting := _greet(db, re.sub(r'^(?:dorothy|多萝西|多萝茜|多洛西|多洛茜|鲸娘|小鲸)[,、\s:]*', '', bare), v):
        return greeting
    if _PRIVATE.search(t):
        # A technical term or public URL alone is not a private disclosure.
        if _question(t) or req.asks:
            return v.say('只靠本地记录，这个问题我还答不准。', '这件事我暂时还核实不了。')
        return v.say('这段我先不照着念了。', '嗯，我听到了。')
    if _RECALL.fullmatch(bare):
        return _recall(v, bare)
    if change := _correction(raw):
        return _repair(v, change)
    if _NOT_SO.search(own) and not _question(t):
        return v.say('好，那种说法先放下。你原本指的是哪一处？', '明白，我先不按那种理解往下说。',
                     '是我听岔了吗？你可以换个说法。')
    if _retelling(v.rows, own, req.asks):
        return _listen(v, own)
    if req.direct != raw:
        # A reported task is not necessarily the speaker's. Only their own
        # unquoted clauses may supply deadlines, goals, or requests.
        if req.asks and not _ACT.search(req.direct):
            return _practical(req.direct, own, _parts(req.direct), v, req.asks)
        if not _question(t) and re.search(r'(?:说|问|告诉我|写道|表示|要求)', raw):
            return v.say('这句话是在什么情况下说的？', '你想聊聊这句话，还是说这句话时的情形？')
        return None
    if _ACT.search(raw) or _SPECIALIST.search(t) or re.search(r'^(?:如果|假如|假设|比如|据说|他说|她说|他们说)', t):
        return None
    parts = _parts(raw)
    if practical := _practical(raw, t, parts, v, req.asks):
        return practical
    # A direct follow-up need not repeat “我刚才说的是”. Only quote an
    # immediately preceding correction when BOTH exact options are offered.
    # This reports what was said, not the truth of a schedule or other fact.
    if v.rows and '还是' in t and _question(t):
        change = _correction(v.rows[0].words)
        if change and change.old and _safe(change.new):
            a, b = norm(change.old), norm(change.new)
            if a + '还是' + b in t or b + '还是' + a in t:
                return _recall(v, t)
    if _question(t) or req.asks:
        return None
    # This acts on wording only. Use raw clauses; no historical labels.
    if len(raw)<=80 and raw.isprintable() and all(_safe(p,30) for p in parts):
        expression=presence.reflect(parts,v)
        if expression:return expression
    if target:=_focus(raw):
        name,event=target
        if v.help:
            return v.say(f'说到{name}，可以从「{event}」这件事想起。',
                         f'「{event}」这件事，和你这次想到{name}有关系吗？',
                         f'先想想看，关于{name}，你这次最想弄清什么？',
                         f'关于{name}，先把发生过的和这次的打算分开看吧。')
        return v.say(f'你提到{name}时说了「{event}」。后来呢？',
                     f'说到{name}，你提到「{event}」。我在听。',
                     f'你提到了{name}。愿意多聊聊吗？',
                     f'嗯，我们接着聊{name}吧。')
    if linked := _link(db, raw, t, related, v):
        return linked
    return _story(raw, t, parts, v)
