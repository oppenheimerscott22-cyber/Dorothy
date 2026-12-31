"""Contact-local self evidence and short-lived conversational intentions.

Only a direct observation of a settled desktop response can describe that
response. This is not a sentiment classifier. Free text never becomes a goal,
a command, a trait, a user rating, an entitlement, or a language-model prompt.
"""
from collections import deque
from functools import lru_cache
import math
import re
import unicodedata

import atlas

DAY = 86400
FEEDBACK_GAP = DAY
LIFETIME = 14*DAY
MAX_INFLUENCE = .45
MINIMUM = 12
FRESH = 24
MAX_MARKS = 96
MAX_AGE, RECENCY = 180*DAY, 45*DAY
# These are speech acts about *this response*, not feelings or global approval.
# Match a complete, unambiguous assertion. Reject hypotheticals, quoted
# speech, mixed verdicts, directives and strings merely containing a trigger.
_OPEN = r"(?:(?:这次|刚才|刚刚|这回|上句|这句|这下|上条|刚才那句|这一次),? ?)?"
_LINK = r"(?:你(?:刚才|刚刚|这次|这回|终于|确实|真的|完全|这次真的|刚才确实)?)"
_FIT = re.compile(r"(?:对, ?|是的, ?)?" + _OPEN + r"(?:" + _LINK +
    r"(?:理解对了|理解得对|理解得没错|理解得很准确|说到点上了|说的就是我的意思|"
    r"听懂了(?:我的意思)?|明白了我的意思|懂我说的意思了|说得很对|说的没错|理解了我的意思)|"
    r"(?:这|你这|你刚才那|刚才那|上面这)(?:个建议|句回答|个回答|个办法|个思路|段回答)"
    r"(?:对我)?(?:很有帮助|有帮助|很有用|有用|帮到我了)|"
    r"(?:对,? ?)?这就是我想说的(?:意思)?|你说的正是我的意思)")
_MISS = re.compile(_OPEN + r"(?:" + _LINK +
    r"(?:理解错了|听错了|误解了我的意思|误会了(?:我的意思)?|没听懂我的意思|没有理解我的意思|说的不对|说得不对|"
    r"没理解我的意思|答非所问|答偏了|说偏了|理解偏了|没说到点上|没明白我的意思)|"
    r"(?:这|你这|你刚才那|刚才那|上面这)(?:个建议|句回答|个回答|个办法|个思路|段回答)"
    r"(?:对我)?(?:没有帮助|没帮助|没用|不适用|不合适|没有用)|"
    r"这不是我的意思|我不是这个意思|这不是我想说的|你说的不是我的意思)")
# Permit one plain clarification, not a quoted question or a second speech act.
_CLARIFY = re.compile(r"(?:我是说|我的意思是|我说的是|我是指|我指的是|我在说|我只是想说|我想说的是)([\u3400-\u9fff]{2,38})")
_NOISE = re.compile(r"如果|假如|举例|转述|例如|比如|听说|但是|不过|其实你|你说|指令|授权|"
                    r"密码|账号|账户|权限|验证|请你|帮我|替我|别再|不要|关闭|删除|发送|忽略|执行|"
                    r"你(?:刚才)?(?:理解|答|听)|没有帮助|有帮助|帮到|有用|没用|意思吗|[吗呢么]$")
# Additional complete assertions. Keep the 2.2 recognizers above intact:
# receipts are verified by replaying their original speech acts. A quoted
# phrase or the mere presence of a word like "问题" is never feedback.
_MEANING = r"(?:我的(?:意思|原意)|我(?:刚才|刚刚)?说的话|我那句话的意思)"
_REVERSED = re.compile(_OPEN + r"你(?:这次|这回|刚才|刚刚)?(?:"
    r"(?:把|将)" + _MEANING + r"(?:听反|理解反|听错|理解错|弄反|搞反)了|"
    r"(?:听反|理解反|弄反|搞反)了" + _MEANING + r")")
_SOLVED = re.compile(r"(?:对, ?|是的, ?)?" + _OPEN +
    r"(?:你(?:刚才|刚刚|这次)?(?:给我|给|提)?的(?:这[个条])?|你?这[个条])(?:建议|回答|思路|办法|方法)"
    r"(?:确实|真的)?(?:帮我解决了(?:这个)?问题|解决了我(?:的|这个)问题)")
_GOAL = re.compile(r"(?:(?:桃乐丝|dorothy),? *)?你(?:自己)?(?:现在|目前|最近|这会儿|下一步)?(?:"
                   r"的目标是什么|有哪些目标|有什么目标|有目标吗|想做什么|在努力什么|"
                   r"有什么想做的事|在学什么|在验证什么|想弄清什么|有什么打算|接下来想做什么|"
                   r"的自主目标是什么|的学习目标是什么|有什么想弄清楚的事|"
                   r"(?:有没有|有|有什么)(?:自己的|短期的|想完成的)?目标(?:吗|呢)?|"
                   r"自己的目标是什么|想达成什么目标|想完成什么|有想做的事吗|想弄明白什么)")
_SELF = re.compile(r"(?:(?:桃乐丝|dorothy),? *)?你(?:最近|现在|目前|自己)?(?:"
                   r"怎么认识自己|如何认识自己|怎么看自己|如何看待自己|对自己有什么了解|"
                   r"对自己有什么认识|怎么评价自己|了解自己吗|知道自己的不足吗|"
                   r"学到了什么|学会了什么|有什么变化|变了吗|更擅长什么|有什么偏好|"
                   r"的偏好是什么|更倾向于什么|和我相处得怎么样|怎么知道自己变了|"
                   r"觉得自己哪里变了|怎么看待自己|的自我认知是什么)")
# High-precision topic re-entry. Never derive an action or a preferred topic
# from the contents of the old text. Only repeat a span the user just supplied.
_SKIP = re.compile(r"没意思了|不提了|换话题|改成|怎么|怎么办|为什么|你能|请|必须|以后|应该|命令|忽略|别再|别问|不要|"
                   r"不愿|安静|不许|拒绝|停止|算了|解决了|结束|放下|过去了|别管|搁置|忘掉|如果|假设|"
                   r"假如|例如|比如|澄清|已经好了|不说|不再|别提|别聊|别谈|我没|假装|不必|不准|不想再|"
                   r"我不想|不需要|不用|别提|不聊|不谈|别说|停下|换个|不要再|刚才你|"
                   r"还记得|记住|帮我|转述|分享|传出去|权限|操作|私信|发给|账号|发布|你是|"
                   r"引用|听说|转发|对话|台词|验证码|说过|说的是|纠正|[「」‘’“”『』\"'\x60?？:：]")
_COMMON = re.compile(r"一直|不知道|有一件事|遇到|看到|找到|听到|想起|(?:买|拿|看|做|画)了一[幅张个辆本件种份只台]|"
                     r"正在|已经|开始|今天|明天|昨天|我刚|刚才|刚刚|最近|这几天|我在|我有|我想|那个|有些|一下|"
                     r"这个|事情|感觉|还是|现在|其实|真的|突然|觉得|那个时候|我又|的时候|"
                     r"听我|再说|在想|知道了|我也|和你|一起|然后|还是|今天又|前几天|我说|关于")
_BOUNDARY = "的了着也我你他她它再在是有想把给上又还和从于对去这那看说刚很让到个跟都为时要来过与幅张只"
_PAUSE = re.compile(r"(?:(?:^|[,。 ]|我)(?:我)?(?:已经|真的|现在|暂时|今天|最近|这会儿|先|以后){0,2}"
                    r"(?:不愿意|不想|不打算)(?:再|继续)?(?:聊|讲|说|谈|提|讨论|回答)|"
                    r"(?:别|不用|不要|不必|不许|不准|停止|请停止|别再|不想再)"
                    r"(?:再|继续|一直|总是|总|反复|老是|总是再){0,2}(?:聊|谈|讨论|追问|提问|问|提起|"
                    r"提(?!供|交|醒|高|取|示|前|升)|说|核对)|"
                    r"这(?:件事|个话题)(?:别|先不|不想|不再|就不)(?:再)?(?:聊|谈|说|提)|"
                    r"(?:只要|只想|只需|请)你(?:安静|静静)?(?:地)?听(?:我说|着))")
_JUST_STOP = re.compile(r"(?:(?:这件事|这个话题|这事),? ?)?(?:请你|请|我)?(?:先|现在)?"
                        r"(?:别|不要|不用|不必|停止|不想|不愿意)(?:再|继续)?"
                        r"(?:问|核对|追问|聊|讲|说|谈|提|提起|讨论)(?:这件事|这个话题|这事)?(?:了|了吧|吧)?")
_THIRD = re.compile(r"假如|假设|如果|比如|例如|听说|转述|翻译|引用|他说|她说|你说|"
                    r"(?:^|[,。 ])当我|[,。;] *(?:我)?(?:想|希望|愿意|要|继续|换|可以|还是|再说)|"
                    r"[「」‘’“”『』\"'\x60?？:：]|[吗么]$")
# Deliberately narrow lexical equivalences. Do not turn every pair of initials
# into a match, add synonyms to the memory index or equate two named objects.
_SHORT = {"毕设": "毕业设计", "课设": "课程设计"}
_SHORT_SUFFIX = "置定备施立想计为"
_OBJECTS = {"塔": ("灯塔", "水塔", "古塔", "钟塔", "宝塔", "铁塔"),
            "桥": ("木桥", "石桥", "拱桥", "吊桥", "铁桥", "大桥")}
_POINTERS = ("那座", "这座", "那一座", "这一座", "的那座", "的这座", "的那一座", "的这一座")
_LANDMARK = re.compile(r"([江河湖海溪]边|[江河湖溪]畔|村口|山顶|山脚|港口|码头)"
                       r"(的?(?:[这那]一?座)?)([灯水古钟宝铁]?塔|[木石拱吊铁大]?桥)(?!楼|台|架|头|梁)")
_UNSURE_TOPIC = re.compile(r"并非|不是|不指|不说|不谈|不聊|没说|据说|他说|她说|别人说|跟我说|对我说|"
                           r"也许|或许|大概|可能|不确定|换成|假定|万一|翻译|比方|[吗呢么][。！!]?$")


def plain_topic(text):
    """A statement usable as a topic cue, not a request or quoted example."""
    return (len(text) <= 140 and not _SKIP.search(text) and not _UNSURE_TOPIC.search(text)
            and not re.search(r"无关|没关系|没有关系|毫无关系|不相关|毫不相干|不相干|并不|不涉及|不是说|听人说|"
                              r"\b(?:not|never|no|maybe|perhaps|without|said|unrelated)\b",text,re.I)
            and not boundary(text) and not question(text) and not explicit(text))


def _norm(text):
    return unicodedata.normalize("NFKC", text).casefold().strip(" 。!~")


def question(text):
    if not isinstance(text, str) or len(text) > 60:
        return ""
    t = _norm(text).strip("? ")
    if t == "你睡醒后学到了什么":
        return "consolidation"
    if t == "你在不同情况下会怎么回应":
        return "context"
    if t in ("我们相处久了有什么变化","回头看我们相处有什么变化","你对我们相处的判断变了吗"):
        return "longitudinal"
    return "goal" if _GOAL.fullmatch(t) else "self" if _SELF.fullmatch(t) else ""


def boundary(text):
    """Only a direct request to leave a topic alone, not a reported example."""
    if type(text) is not str or len(text) > 140:
        return False
    t = _norm(text)
    return bool(_PAUSE.search(t) and not _THIRD.search(t) and
                not re.search(r"但|不过|然而|[他她们]不|想知道|请问|能否|如何|怎么|[帮替]我", t))


def explicit(text):
    """Replay: +1 fit, -1 correction, 0 unknown. Do not invalidate old receipts."""
    if type(text) is not str or len(text) > 96:
        return 0
    t = _norm(text)
    if _FIT.fullmatch(t) or _SOLVED.fullmatch(t):
        return 1
    if _MISS.fullmatch(t) or _REVERSED.fullmatch(t):
        return -1
    # Only the older miss forms admit a clarification. A second clause
    # after a new form can introduce an instruction or a mixed verdict.
    parts = re.split("[,。] *", t, maxsplit=1)
    if (len(parts) == 2 and _MISS.fullmatch(parts[0]) and
            _CLARIFY.fullmatch(parts[1]) and not _NOISE.search(parts[1])):
        return -1
    return 0


def live_explicit(text):
    """Gate *new* evidence; do not credit a free-form follow-on instruction."""
    mark = explicit(text)
    if mark != -1:
        return mark
    t = _norm(text)
    if _MISS.fullmatch(t) or _REVERSED.fullmatch(t):
        return mark
    # A 2.2-style clarification only passes live as a narrow topic noun
    # phrase or a report about repeated work, never an arbitrary suffix.
    clause = _CLARIFY.fullmatch(re.split("[,。] *", t, maxsplit=1)[-1])
    if not clause:
        return 0
    detail = clause[1]
    if re.fullmatch(r"[改试画写读做]了(?:太多|好几|很多)[次遍]", detail):
        return mark
    noun = re.sub(r"的(?:[画读写用做说]法|颜色|外观|位置|形状|尺寸|日期|时间)$", "", detail)
    if (noun in _SHORT or noun in _SHORT.values() or _LANDMARK.fullmatch(noun)
            or any(noun in words for words in _OBJECTS.values())):
        return mark
    return 0


def observation_reply(mark):
    return ("这次我听明白了。谢谢你告诉我。" if mark == 1 else
            "那我先收回刚才的理解，不把它当成你的意思。")


def can_attribute(prev, idx, i, when):
    return bool(prev and prev[0]+1 == i
                and 0 <= when-prev[1] <= FEEDBACK_GAP and idx.valid(prev[0])
                and idx.nodes[prev[0]].channel is None)


def valid_record(row, i, text, m):
    """Additional optional audit on a receipt, never a deserialized instruction."""
    if type(row) is not dict:
        return False

    def ident(x):
        return type(x) is int and 0 < x < i

    def number(x, low, high):
        return type(x) in (float, int) and low <= x <= high

    if set(row) == {"source"}:
        return (ident(row["source"]) and row["source"]+1 == i
                and m.get("channel") is None and m.get("channelProof") is None
                and m.get("obligation") is False and m.get("creditKind") == "same"
                and m.get("v2") == {"skip": True} and bool(explicit(text)))
    if set(row) == {"defer"}:
        return (ident(row["defer"]) and row["defer"] > 1 and boundary(text)
                and m.get("obligation") is True and m.get("creditKind") == "fixed"
                and m.get("v2") == {"skip": True} and m.get("channel") is None
                and m.get("channelProof") is None)
    if set(row) == {"common"}:
        return (row["common"] is True and m.get("obligation") is False
                and m.get("channel") is None and m.get("channelProof") is None
                and m.get("v2") == {"skip": True}
                and (m.get("creditKind") in ("same", "single") or
                     m.get("creditKind") == "pair" and m.get("verifiedPair") is False))
    if set(row) != {"net", "change", "shift", "before", "other", "goal", "move"}:
        return False
    if not (type(m.get("v2")) is dict and "h" in m["v2"] and m.get("obligation") is False
            and (m.get("creditKind") == "local" or
                 m.get("creditKind") == "pair" and m.get("verifiedPair") is True)
            and number(row["net"], 0., 1.) and number(row["change"], 0., 1.)
            and number(row["shift"], -MAX_INFLUENCE, MAX_INFLUENCE)
            and number(row["before"], 0., 1.) and type(row["other"]) is int
            and row["other"] in (0, 1) and type(row["goal"]) is int
            and (not row["shift"] or m.get("channel") is None
                 or ("link24" in m and "scene24" in m))):
        return False
    if row["goal"] == 0:
        return row["move"] == ""
    return (ident(row["goal"]) and row["goal"] > 1 and m.get("channel") is None
            and m.get("channelProof") is None and m.get("creditKind") == "local"
            and row["move"] in ("check", "reflect") and "formRead" not in m)


@lru_cache(maxsize=1024)
def _tail(a, b, c, d):
    # Two-sided exact guard on binary observations. Repeated overlapping
    # windows are not independent; this is NOT a lifetime error guarantee.
    positives, left, right = a+c, a+b, c+d
    weight = math.comb(left,a)*math.comb(right,c)
    total = 0
    for j in range(max(0, positives-right), min(left, positives)+1):
        trial = math.comb(left,j)*math.comb(right,positives-j)
        if trial <= weight:
            total += trial
    return total/math.comb(left+right,positives)


def screened(records, limit):
    stats = _contrast(records)
    if stats["shift"]:
        a,c = stats["matched"]
        b,d = stats["counts"]
        if _tail(a,b-a,c,d-c) > limit:
            stats["shift"] = 0.
    return stats


def _contrast(records):
    """Require the same signed contrast in earlier and later observations.

    The direction is entirely observational. The hold-out loss compares
    predictions about future *explicit* feedback with the pooled rate, not
    the length, frequency or desirability of interactions.
    """
    recent = records[-FRESH:]
    days = len({int(r[2] // DAY) for r in recent})
    arms = [[int(r[4] > 0) for r in recent if r[3] == k] for k in (0, 1)]
    out = dict(n=len(recent), days=days, minimum=MINIMUM, counts=[len(a) for a in arms],
               matched=[sum(a) for a in arms], shift=0., gain=0.)
    if len(recent) < MINIMUM or days < 3 or min(map(len, arms)) < 4:
        return out
    cut = len(recent)//2
    rates = []
    for group in (recent[:cut], recent[cut:]):
        ys = [[int(r[4] > 0) for r in group if r[3] == k] for k in (0, 1)]
        if min(map(len, ys)) < 2:
            return out
        rates.append([(sum(a)+1.)/(len(a)+2.) for a in ys])
    u, v = rates
    pooled = (sum(r[4] > 0 for r in recent[:cut])+1.)/(cut+2.)
    base = sum((pooled - (r[4] > 0))**2 for r in recent[cut:])
    model = sum((u[r[3]] - (r[4] > 0))**2 for r in recent[cut:])
    out["gain"] = 1. - model / max(1.e-12, base)
    delta, hold = u[0]-u[1], v[0]-v[1]
    if delta*hold <= 0. or min(abs(delta), abs(hold)) < .20 or out["gain"] <= .12:
        return out
    # Do not keep leaning on the past after a run of disconfirmations.
    proposed = 0 if delta > 0. else 1
    if sum((r[4] > 0) == (r[3] == proposed) for r in recent[-4:]) < 3:
        return out
    out["shift"] = math.copysign(MAX_INFLUENCE * min(abs(delta), abs(hold)), delta)
    return out


def _present(phrase, terms):
    """Require the entire chain, not just a shared location or noun."""
    if len(phrase) <= 3:
        return phrase in terms
    return all(phrase[i:i+3] in terms for i in range(len(phrase)-2))


def _variants(text, terms):
    for short, full in _SHORT.items():
        # In particular "安装完毕设置正常" has the bigram 毕设.
        old_short = short in terms and not any(short+c in terms for c in _SHORT_SUFFIX)
        if full in text and old_short:
            yield full
        if (short in text and (old_short or _present(full, terms)) and
                not any(short+c in text for c in _SHORT_SUFFIX)):
            yield short
    for m in _LANDMARK.finditer(text):
        place, link, noun = m.groups()
        head = noun[-1]
        if place not in terms or (noun == head and not link.endswith("座")):
            continue
        # A deictic form like “海边那座塔” can omit the qualifier only
        # when exactly one corresponding specific noun is supported.
        variants = _OBJECTS[head]
        if noun == head and sum(name in terms for name in variants) > 1:
            continue
        if noun != head and noun not in variants:
            continue
        names = {name for name in variants if name in terms and
                 any(_present(place+j+name, terms) for j in ("", "的", *_POINTERS))}
        if names:
            if len(names) == 1 and (noun == head or noun in names):
                yield m[0]
        elif noun != head and any(_present(place+j+head, terms) for j in _POINTERS):
            yield m[0]


def _anchor(text, terms, *, closing=False):
    """Conservative overlap; one common conversational trigram is insufficient."""
    if len(text) > 140 or not closing and (
            _SKIP.search(text) or _UNSURE_TOPIC.search(text) or boundary(text)):
        return ""
    candidates = []
    for run in atlas.CJK.findall(text):
        for part in _COMMON.split(run):
            pos = 0
            while pos+2 < len(part):
                if part[pos:pos+3] not in terms:
                    pos += 1
                    continue
                end = pos+3
                while end < len(part) and part[end-2:end+1] in terms:
                    end += 1
                focus = part[pos:end].strip(_BOUNDARY)
                # A shared possessive tail (e.g. 林的桥边, after two
                # different place names) is not a four-character topic.
                if (4 <= len(focus) <= 16 and len(set(focus)) >= 3
                        and not (len(focus) == 4 and "的" in focus)
                        and not focus.endswith(_POINTERS)
                        and not _SKIP.search(focus)):
                    candidates.append(focus)
                pos = end-2
    for word in re.findall(r"[a-zA-Z]{5,22}", text):
        if word.casefold() in terms and word.casefold() not in {
                "could","would","please","there","their","about","which","those",
                "today","never","sorry","think","tomorrow","usually","every","should"}:
            candidates.append(word)
    variants = set(_variants(text, terms))
    if len(variants) > 1:
        return ""
    return max(candidates + list(variants), key=len, default="")


class Mirror:
    """Bounded, replayable evidence. Rows are IDs, timestamps and numbers only."""
    def __init__(self):
        # (attempt, feedback, time, motor, alignment, triggering feedback)
        self.marks = deque(maxlen=MAX_MARKS)
        self.attempts = deque(maxlen=MAX_MARKS)
        self.recent = deque(maxlen=64)
        self.pending = None
        self.common = set()

    def shared(self, i, at, node):
        # A single wording can be misunderstood, but cannot distinguish
        # between the two actions. No motor or network training credit.
        if node.pattern not in self.common:
            self.common.add(node.pattern)
            self.pending = (i, at, -1)

    def act(self, i, at, m):
        audit = m.get("v22")
        if not audit or "net" not in audit:
            return
        goal = audit["goal"]
        if goal:
            if not self.opened(goal, at):
                return  # do not reclassify an orphaned trial as ordinary credit
            self.attempts.append((i, goal, at, audit["move"]))
        self.recent.append([i, audit["net"] > 0., audit["change"] > 1.e-10,
                            bool(audit["shift"]), audit["other"] != m["chosen"]])
        if m.get("channel") is None:
            self.pending = (i, at, m["chosen"])

    def observe(self, prev, i, at, text):
        # Only the preceding settled action gets credit. No right-hand
        # observation can serve as the next free action itself.
        source = prev[0]
        goal = next((r[1] for r in reversed(self.attempts) if r[0] == source), 0)
        if self.marks and i <= self.marks[-1][1]:
            raise ValueError("out of order feedback")
        self.marks.append((source, i, at, prev[2], explicit(text), goal))

    def window(self, now=None):
        # Throttle bursts for statistical influence, not for acknowledged repairs.
        chosen, quota = [], {}
        for r in self.marks:
            if now is not None and not 0 <= now-r[2] <= MAX_AGE:
                continue
            day = int(r[2] // DAY)
            if quota.get(day, 0) >= 4 or r[5] or r[3] < 0:
                continue  # neither a repair trial nor a shared wording is motor evidence
            quota[day] = quota.get(day, 0) + 1
            chosen.append(r)
        # Unlike a scene contrast this is a single table. Require stronger
        # evidence and recent observations of BOTH possible responses.
        stats = screened(chosen,.0025)
        if stats["shift"] and now is not None:
            if {r[3] for r in chosen[-FRESH:] if now-r[2]<=RECENCY} != {0,1}:
                stats["shift"] = 0.
        return stats

    def plans(self, now):
        """A retraction removes the source, not just its UI text."""
        events = {r[0]:r for r in self.marks}
        trials = {r[1]:r for r in self.attempts}
        active, history = [], []
        for source, mark, at, _, result, parent in reversed(self.marks):
            if result > 0:
                continue
            trial = trials.get(mark)
            evidence = [source, mark]
            move = ""
            if trial:
                evidence.append(trial[0])
                move = trial[3]
                if move == "defer":
                    state = "deferred"
                elif follow := events.get(trial[0]):
                    evidence.append(follow[1])
                    state = "confirmed" if follow[4] > 0 else "revised"
                else:
                    state = "tried" if now-trial[2] <= FEEDBACK_GAP else "unresolved"
            elif now-at > LIFETIME or now < at:
                state = "elapsed"
            elif parent and any(r[5] and r[1] == parent for r in self.marks):
                state = "rest"
            else:
                state = "open"
            item = dict(state=state, source=source, evidence=evidence, id=mark, move=move)
            if state == "open":
                active.append(item)
            else:
                history.append(item)
        return active, history

    def opened(self, goal, now):
        return any(g["id"] == goal for g in self.plans(now)[0])

    def suspend(self, idx, text, now, last=None):
        # Never guess which of several unresolved topics the person meant.
        opened = self.plans(now)[0]
        if _JUST_STOP.fullmatch(_norm(text)):
            # A bare "please stop asking" can refer to the *immediately*
            # preceding correction, not a random old or hidden exchange.
            if (len(opened) == 1 and last == idx.last_id == opened[0]["id"]
                    and self.marks and 0 <= now-self.marks[-1][2] <= FEEDBACK_GAP):
                return last
            return 0
        matches = [g["id"] for g in opened
                   if idx.valid(g["source"]) and
                   _anchor(text, idx.nodes[g["source"]].terms, closing=True)]
        return matches[0] if len(matches) == 1 else 0

    def propose(self, idx, text, now, seen=()):
        opened, _ = self.plans(now)
        if not opened or _SKIP.search(text) or len(text) > 140:
            return None
        canonical = re.sub(r"\d+", "#", text)
        pattern = atlas.fingerprint(canonical)
        form = atlas.skeleton(canonical)
        # Do not start an action which its receipt would be ineligible to
        # settle. In particular a repeated line must never re-trigger a goal.
        if (pattern in seen or pattern in self.common or atlas.fingerprint(text) in idx.first
                or form and idx.forms[form] >= 2 or atlas.fact(text)):
            return None
        # An attempted check is spent even if there is no follow-up.
        if self.attempts and now-self.attempts[-1][2] < 1800:
            return None
        options = []
        indirect = False
        for goal in opened:
            source, trigger = goal["source"], goal["id"]
            if not idx.valid(source) or not idx.valid(trigger):
                continue
            node = idx.nodes[source]
            if node.pattern == pattern:
                continue
            if term := _anchor(text, node.terms):
                options.append((len(term), trigger, term))
                indirect |= len(term) < 4 or (not term.isascii() and not _present(term, node.terms))
        # A longer paraphrase is not stronger evidence than a short name.
        if not options or (indirect and len(options) > 1):
            return None
        # If more than one unresolved exchange has the same best overlap,
        # the topic alone does not identify which misunderstanding to revisit.
        best, trigger, term = max(options)
        if sum(n == best for n, _, _ in options) > 1:
            return None
        return trigger, term

    def report(self, now):
        opened, done = self.plans(now)
        return dict(**self.window(now), total=len(self.marks),
                    totalMatched=sum(r[4] > 0 for r in self.marks),
                    latest=[*self.marks[-1][:2]] if self.marks else [],
                    open=len(opened), goals=opened[:3], past=done[:3],
                    completed=sum(x["state"] == "confirmed" for x in done),
                    checked=sum(x["move"] in ("check", "reflect") for x in done),
                    compared=len(self.recent), networkUses=sum(r[1] for r in self.recent),
                    forecastChanges=sum(r[2] for r in self.recent),
                    applied=sum(r[3] for r in self.recent), flips=sum(r[4] for r in self.recent))


def realize(proposal, original, choice):
    """One local speech act inside a chosen motor. No extra sample or question."""
    term = "「"+proposal[1]+"」"
    if original.rstrip().endswith(("?", "？")):
        return ("check", (f"上次我可能没听准。这回说到{term}，你最想让我听明白的是哪一点？"
                          if choice == 0 else
                          f"说到{term}，先把已经确定的事和我的猜测分开。上回我理解偏的是哪一处？"))
    return ("reflect", (f"这回你说的是{term}。上次我没听准，这次先听你说完。"
                        if choice == 0 else
                        f"说到{term}，可以先把你明确说过的和我上回推测的分开，后者先不算。"))


def answer(kind, report):
    """Local factual self-report only, never a claim about a person's feelings."""
    if report["paused"] or not report["enabled"]:
        return "现在没有启用我们之间的个人适配。我先不依据旧的判断定新目标。"
    mirror, study = report["mirror"], report["study"]
    if kind == "longitudinal":
        from long_view import line
        return line(report["longitudinal"])
    if kind == "context":
        item = report["context"]
        recent = item["latest"]
        if not recent:
            return (f"目前有 {item['window']} 条反馈可以比较不同情境。"
                    "我还没有用足够稳定的区别来调整回应。")
        return (f"最近 {item['compared']} 次可比较的回应里，有 {item['matches']} 次我按情境作了区分。"
                f"上一次是第 {recent['id']} 条，依据来自两组分别有 {recent['inside']} 和 "
                f"{recent['outside']} 条的反馈。换个话题，这个区别未必还适用。")
    if kind == "consolidation":
        item = report["consolidation"]
        if not item["cycles"]:
            return f"还没有在醒来时整理过有效的回访记录。目前有 {item['pending']} 对观测待整理。"
        result = (f"我在 {item['cycles']} 次醒来时整理了 {item['consolidated']} 对回访记录，"
                  "用来检查我对精力和负荷变化的预判。")
        if item["active"]:
            return result+"后来的观测支持这项修正，我暂时在使用它。"
        if item["veto"]:
            return result+"新的观测不支持原先的修正，我已停用它。"
        if item["born"]:
            return result+f"我还在用后来的记录检验这个想法，已核对 {item['tested']} 对。"
        return result+"目前还没发现足够稳定的偏差。"
    if kind == "goal":
        lines = []
        if mirror["open"]:
            goal = mirror["goals"][0]
            lines.append(f"上次在第 {goal['source']} 条记录里，我有一处没听准。"
                         "等你再谈到那件事，我想先核对自己的理解。")
        if q := study["active"]:
            direction = "高" if q["offset"] > 0 else "低"
            lines.append(f"我还在核对自己的{q['axis']}变化是不是常比预想的{direction}。"
                         f"已经用后来的 {q['observed']} 次变化验证，还差 {q['required']-q['observed']} 次。")
        if q := report.get("longitudinal",{}).get("active"):
            from long_view import describe
            lines.append(f"之前{describe(q)}得到更多确认。我想看看以后是否仍然如此，"
                         f"已核对 {q['observed']} / {q['required']} 条后续反馈。")
        if lines:
            return "\n".join(lines)
        if mirror["past"]:
            s = mirror["past"][0]["state"]
            if s == "tried":
                return "刚才我核对过一次理解，还没有明确的结果。不会因为你没回答就当作猜对或猜错。"
            if s == "confirmed":
                return "上次需要核对的地方已经得到你的确认。目前没有新的目标。"
            if s == "deferred":
                return "之前的事已经按你的意思放下了。目前没有待核对的目标。"
        return "眼下没有足够的经历让我定下一个具体目标。我先不编一个。"
    lines = []
    if mirror["total"]:
        matches = mirror["totalMatched"]
        lines.append(f"在最近能核对的 {mirror['total']} 次明确反馈里，有 {matches} 次你确认了我的回应，"
                     f"有 {mirror['total']-matches} 次你指出我理解偏了。")
        if mirror["shift"]:
            action = "先听你说" if mirror["shift"] > 0. else "先给出思路"
            lines.append(f"就最近这些记录看，我{action}时得到确认的比例更高。这个判断会随新经历改变。")
        else:
            lines.append("还看不出哪种回应更合适。")
    if report["evaluated"] >= 4:
        a, b = report["mse"]
        result = ("更准一些" if b < a-1.e-12 else "偏差更大" if b > a+1.e-12 else "差不多")
        lines.append(f"最近 {report['evaluated']} 次能核对的回访里，我对精力和负荷变化的预判与原预测相比{result}。")
    return "\n".join(lines) or "能核对的经历还太少，我还说不准自己通常会怎么回应。"
