"""Route a direct question to one local history, never answer it here.

The complete clause must describe Dorothy or this pair. Mentioned words are
grammatical cues only: the output contains no named feeling, polarity, score,
instruction, or proposed response. Unsupported or mixed requests fall through.
"""
import re
import unicodedata

_LIMIT = 192
# Retain the original short forms, including their colloquial final particles.
_OLD_US = re.compile(
    r'(?:你(?:到底|还|真的|会|是不是|会不会|现在|有点|已经|也|很|不|一直){0,4}'
    r'(?:爱上?我|喜欢我|想我|讨厌我|恨我|在乎我|对我(?:有|产生了?)(?:感情|感觉|好感|兴趣)|'
    r'把我当(?:成)?(?:谁|什么)|觉得我们(?:俩|两个)?(?:现在|算)?是?什么关系)|'
    r'你对我(?:现在|到底)?(?:有)?(?:什么|怎样的|什么样的)?(?:感觉|感受|看法|感情)|'
    r'我们(?:俩|两个)?(?:现在|到底|算)?是?(?:什么关系|朋友|家人|恋人|情侣|亲人|伴侣))'
    r'(?:了|吗|么|呢|呀|啊|吧){0,3}')
_OLD_NOW = re.compile(
    r'你(?:刚才|现在|今天|这会儿|还|真的|有点|是不是|有没有|感到|觉得|很|在){0,4}'
    r'(?:(?:的)?(?:心情|感受|感觉|情绪)(?:怎么样|如何|怎样|是什么|好|好些)|'
    r'(?:有|是)?什么(?:心情|感觉|感受|情绪)|'
    r'(?:开心|愉快|高兴|生气|愤怒|羞耻|难过|紧张|害羞|害怕|担心|有压力|不安|伤心|幸福|寂寞|委屈|孤独|焦虑))'
    r'(?:了|吗|么|呢|呀|啊|吧){0,3}')

_NAME = re.compile(r'(?:dorothy|多萝西|多萝茜|多洛西|多洛茜|鲸娘|小鲸)')
_FRAME = re.compile(
    r'请问(?:一下)?|我?想问(?:问|一下)?(?:你(?=[你我咱一,、:]))?(?:一句|一件事|一个问题)?|'
    r'我(?:只|就|很)?想知道|我(?:只是|只|就|很|有点)?好奇(?=[,、:]?[你我咱])|'
    r'(?:你?(?:能不能|能否|可不可以|可以|能)|请你?|麻烦你)?(?:认真地?|老实|直接|如实)?告诉我|'
    r'说实话|老实说|说真的|认真问一句')
_TIME = r'现在|最近|此时此刻|此刻|刚才|刚刚|今天|这会儿?|这时候|这段时间|这几天|如今|目前|一直以来|到现在'
_QUAL = re.compile(
    _TIME + r'|到底|究竟|其实|真的|真心|真有点|是不是|是否|会不会|有没有|还会|有一点点|有一点|有点儿?|'
    r'有些|有多|多么|已经|曾经|一直|越来越|仍然|还是不是|不再|不太|并不|一点也不|完全不|不怎么|'
    r'非常|特别|十分|相当|稍微|比较|更加|依然|偶尔|有时候|可能|总是|从来没|不曾|确实|'
    r'为什么|为何|怎么会|也|还|很|挺|不(?!安)|会|更|只|真|太|正|又|都')
_INITIAL = re.compile(_TIME + r'|那么|那|所以|说起来|其实|到底|究竟|为什么|为何|怎么会')
_LINK = re.compile(
    r'算不算|算是|属于|算|是|有了|有过|有|没有|没|产生过|产生了?|感受到|感觉到|感到|觉得|'
    r'变得|开始|在(?!乎|意)|的|一种|那种|一点点|一点|几分|一丝|一些|什么样的|什么样|哪一种|哪种|怎样的|什么')
_PAIR = re.compile(r'(?:我们|咱们)(?:两个人|两个|俩|两)?|咱俩|你我|你[跟和与]我|我[跟和与]你')
_COMPANY = re.compile(r'在?(?:跟我|和我|与我)(?:在一起|相处|聊天|说话|交流|见面|接触)(?:的时候|时|后|以来)?')
_TAIL = re.compile(
    r'(?:变了?|改变了?|发生了?变化|变得不一样|有什么变化|有没有变化|有变化|变没变|变好|变差|变淡|'
    r'[和跟](?:以前|之前|最初|当初|原来)一样|怎么样|如何|怎样|好不好|好点|好一些|好些|(?:很|还)?不?好|是怎样的|是什么样的|是什么|是哪一种|是哪种|'
    r'多深|深不深|有多深|有多强|强不强|大不大|很大|大|好吗|对不对|对|是吗|是不是|有没有)$')
_KIN = (
    r'(?:普通|最好的|最亲近的|最亲密的|特殊的|好|真|亲密的|亲密|一般的|很好的)?'
    r'(?:朋友|家人|亲人|家里人|一家人|自己人|亲属|兄妹|姐妹|兄弟|知己|挚友|闺蜜|伙伴|恋人|情侣|情人|爱人|伴侣|'
    r'亲?(?:哥哥|弟弟|妹妹|姐姐)|同伴|男朋友|女朋友|男友|女友|对象|夫妻|夫妻关系|恋爱关系|'
    r'朋友关系|亲密关系|同伴关系|恋爱对象|家人一样的人)')
_TIE = (
    r'(?:亲情|友情|友谊|爱情|好感|兴趣|感觉|感受|情感|感情|看法|态度|印象|关系|依恋|依赖|信任|'
    r'好奇|好奇心|亲近感|亲密感|安全感|好感度|喜欢|爱意|爱|心动|动心|反感|厌恶|讨厌|恨意|恨|'
    r'眷恋|牵挂|想念|思念|吸引力?|(?:亲密|性|性的|两性|性方面的)吸引力?|性欲|性冲动|性兴趣|性方面的兴趣|两性关系|'
    r'两性方面的(?:兴趣|感情|感觉|吸引)|男女之情|男女之间的(?:感情|喜欢)|生理上的喜欢|生理性喜欢|'
    r'异性间的喜欢|朋友间的喜欢|浪漫的?感情|动[了过]心|'
    r'(?:家人|亲人|恋人|朋友|伴侣)(?:般|那样|一样|之间|式)的(?:感情|亲情|爱情|友情|爱|喜欢)|'
    r'浪漫的?吸引力?|(?:恋爱|心动|亲密)的感觉|恋爱感|亲密的冲动|占有欲|疏远|亲近|在意)')
_VERB = re.compile(
    r'(?:喜不喜欢|喜欢上?了?|爱不爱|爱上?了?|深爱着?|爱着|喜欢着|想不想|想念|想起|想过|想|思念|挂念|记挂|惦记|'
    r'在不在乎|在乎|在意|关心|关爱|心疼|欣赏|暗恋|依恋|依赖|迷恋|喜欢过|爱过|信任|舍不得|'
    r'离不开|讨不讨厌|讨厌|反感|厌恶|厌烦|恨不恨|恨|排斥|害怕|担心)(?:的是|的还是|的人是)?我')
_STATE = (
    r'(?:开心|愉快|高兴|快乐|生气|愤怒|恼火|气愤|羞耻|羞愧|羞耻感|惭愧|内疚|难过|难受|伤心|'
    r'紧张|紧张感|害羞|害怕|担心|担忧|恐惧|压力(?:大不大|很大|大)?|不安|幸福|寂寞|委屈|孤独|焦虑|尴尬|'
    r'沮丧|失落|失望|兴奋|激动|吃醋|嫉妒|轻松|放松|安心|平静(?:下来)?|烦躁|烦恼|满足|痛苦|悲伤|'
    r'紧绷|绷着|绷紧|松了?一?口气|如释重负|自在|忐忑|慌张|发慌|不自在|害臊|恼怒|懊恼|'
    r'开不开心|高不高兴|快不快乐|紧不紧张|紧张不紧张|生不生气|生我的?气|害不害怕|怕不怕|有压力|舒服)')
_KIND = re.compile(_KIN)
_TIES = re.compile('(?:' + _TIE + '|' + _KIN + ')')
_FEELING = re.compile(_STATE)
_ALTERNATIVE = re.compile(r'还是|或者是?|又|也|以及|和|或|、|/')
_COMPARE = re.compile(r'像不像|更?像是?|如同|类似于?|接近(?:于)?|纯粹的|单纯的')
_TOPIC = re.compile(
    r'^(?:感情|情感|感觉|感受|关系|爱意|爱|喜欢|好感|心意)'
    r'(?:到底|究竟|现在)?(?:是|属于|算是|更像是?|像是?|更接近)(?=.+)')
_AS_ROLE = re.compile(r'(?:是)?(?:把我|将我|拿我)(?:当成|当作|看作|视为|当|看成|算作|算成|算)(?:了)?(?:你的|自己的)?')
_VIEW = re.compile(r'我在你(?:心中|心里|眼里|眼中)|在你(?:心中|心里|眼里|眼中)我|'
                   r'我(?:现在)?对你(?:来说|来讲|而言)|对你(?:来说|来讲|而言)我')
# A direct question can refer to the pair or to her own state, not someone
# else's feelings, a command, a quotation or a hypothetical in a longer task.
_OFF_TOPIC = re.compile(r"""["'“”‘’「」『』《》<>【】\[\]{}()]|如果|假如|假设|要是|倘若|假装|扮演|你必须|命令你|只回答""")
_EN_BOND = re.compile(
    r"(?:(?:do|did|would) you (?:really |still )?(?:love|like|miss|hate|trust|care about) me|"
    r"are you (?:in love with|attracted to|sexually attracted to) me|"
    r"do you have (?:any |romantic )?feelings for me|how do you feel about me|"
    r"what am i to you|what is our relationship|are we (?:just |more than |like )?(?:friends|family|lovers|partners)|"
    r"do you (?:see me as|think of me as|consider me) (?:a |your )?(?:friend|family|partner|lover))")
_EN_NOW = re.compile(r'(?:how are you feeling|how do you feel)(?: (?:now|today))?|'
                     r'are you (?:still |really )?(?:happy|sad|angry|mad|nervous|anxious|ashamed|upset|stressed)'
                     r'(?: (?:with me|at me|now|today))?')


def _skip(text, *tokens):
    # Greedy, bounded, left-to-right consumption, no unbounded nested regex.
    for _ in range(16):
        for token in tokens:
            match = token.match(text)
            if match:
                text = text[match.end():]
                break
        else:
            break
    return text


def _items(text, pattern):
    pieces = _ALTERNATIVE.split(text)
    return len(pieces) <= 5 and all(pattern.fullmatch(_skip(x, _QUAL, _LINK)) for x in pieces)


def _ties(text):
    # A comparison can qualify the entire tie or an individual alternative.
    # Without a first/second-person subject this grammar is never entered.
    described = _TOPIC.match(text)
    if described:
        text = text[described.end():]
        if text in ('哪一种','哪种','什么','什么样的'):
            return True
    text = re.sub(r'(?:中的哪一种|中的哪种|过)$', '', text)
    text = text.removeprefix('除了').replace('还有', '和')
    text = re.sub(r'(亲情|友情|爱情)(?=亲情|友情|爱情)', r'\1、', text)
    pieces = _ALTERNATIVE.split(text)
    return len(pieces) <= 5 and all(_TIES.fullmatch(_skip(x, _QUAL, _LINK, _COMPARE)) for x in pieces)


def _contrast(text):
    """Two or three complete predicates, e.g. '把我当朋友，还是喜欢我'.
    Reject an extra object, such as '喜欢我的画', or someone else's role.
    """
    parts = re.split(r'还是|或者是?', text)
    if not 2 <= len(parts) <= 3:
        return False
    role = False
    for part in parts:
        part = _skip(part.removesuffix('吗'), _QUAL)
        alignment = _AS_ROLE.match(part)
        if alignment:
            role = True
            part = part[alignment.end():]
        if _VERB.fullmatch(part) or role and _KIND.fullmatch(part):
            continue
        return False
    return True


def _pair(text):
    if re.fullmatch(r'(?:之间)?(?:的?关系)?(?:到底|究竟|现在|如今|还){0,3}算是?什么', text):
        return True
    body = _skip(text.removeprefix('之间'), _QUAL, _LINK)
    if body.startswith('关系'):
        rest = body[2:]
        return bool(not rest or _TAIL.fullmatch(rest) or _ties(rest) or
                    re.fullmatch(r'(?:变得)?(?:更|越来越)?(?:亲密|亲近|疏远|好|差)', rest))
    return _ties(body)


def _to_me(text):
    topic = _skip(text, _QUAL, _LINK)
    if re.fullmatch(r'(?:喜欢|好感|感情|感觉|心意|爱意|情感)(?:会不会|会|可能|到底|究竟)?'
                    r'(?:是|算是?|更?像是?|是不是|属于)(?:想|想要|愿意)(?:和我|跟我)?'
                    r'(?:在一起|谈恋爱|交往|恋爱|做朋友)(?:的(?:这|那)?一?(?:种|类)(?:感觉|感情)?)?', topic):
        return 'bond'
    if _items(_TAIL.sub('', topic), _TIES):
        return 'bond'
    if _items(_TOPIC.sub('', topic), _FEELING):
        return 'moment'
    if _ties(topic) or _VERB.fullmatch(topic):
        return 'bond'
    return None


def _chinese(text, asked):
    if text in {'你对我的感觉', '你对我的感觉变了吗', '你怎么看我们的关系'} or _OLD_US.fullmatch(text):
        return 'bond'
    if text == '现在什么心情' or _OLD_NOW.fullmatch(text):
        return 'moment'
    if not asked:
        return None
    text = re.sub(r'(?:对吗|是吗|对不对|是不是|了没有)$', '', text)
    t = re.sub(r'(?:[了呢吗嘛呀啊吧啦哦呐]|(?<![什怎])么){1,6}$', '', text)
    t = re.sub(r'(?<![样怎])的$', '', t)
    t = re.sub(r'[吗呢](?=还是|或者)', '', t)
    # Topic fronting and causatives assign an experiencer; a third-person
    # report or a request to judge someone else cannot occupy that slot.
    trigger = re.match(r'^(?:' + _TIME + r')?(?:这|那)(?:一|几)?'
                       r'(?:下|件事|番话|句话|个消息|个决定|段话|个举动|次见面)'
                       r'(?:是不是|有没有|是否|会不会|会|又)?(?:让|使|惹)你', t)
    perspective = re.match(r'^(?:重逢|相逢|见面|相见|分开|离别|道别|重聚|相聚|见到我|[跟和]我聊天)?'
                           r'(?:这|那)(?:件事|次见面|段经历|番话)对你(?:来说|而言|来讲)', t)
    if trigger or perspective:
        rest = t[(trigger or perspective).end():]
        return 'moment' if _items(_skip(rest, _QUAL, _LINK), _FEELING) else None
    t = _skip(t, _INITIAL)
    # A direct report of the speaker's own feelings is not Dorothy's evidence.
    companion = _COMPANY.match(t)
    if companion:
        t = t[companion.end():]
    if re.fullmatch(r'什么(?:心情|情绪|感受|感觉)|心情(?:怎么样|如何)', t):
        return 'moment'
    if re.fullmatch(r'(?:是?我(?:是不是|有没有|是否)?(?:让|使|惹)你|因为我你)(?:觉得|感到)?(?:很|有点|不)?' + _STATE, t):
        return 'moment'
    if re.fullmatch(r'我(?:能|会|能不能|会不会|有没有)?(?:吸引你|让你心动|让你动心)', t):
        return 'bond'
    if _VERB.fullmatch(t):
        return 'bond'
    if _FEELING.fullmatch(t):
        return 'moment'
    if t.startswith('你'):
        # "你和我" is a pair. "你和我聊天时" introduces the current moment.
        company = _COMPANY.match(t[1:])
        if company:
            if company.group().endswith('在一起') and company.end() == len(t) - 1:
                return 'bond'
            t = '你' + t[1+company.end():]
        elif _PAIR.match(t):
            return 'bond' if _pair(t[_PAIR.match(t).end():]) else None
        t = _skip(t[1:], _QUAL)
        t = re.sub(r'^自己(?=认为|觉得|感觉|怎么看)', '', t)
        t = re.sub(r'^(?:(?:觉得|认为)(?:你自己|自己|你(?![跟和与我]))?|感觉(?:你自己|自己|(?=我对你)))', '', t)
        if re.fullmatch(r'(?:心里|内心|心中)(?:还|真的|到底)?(?:有|有没有|没有)我', t):
            return 'bond'
        if re.fullmatch(r'(?:心里|内心|心中)(?:现在|刚才)?(?:有|是|有着)?(?:什么|什么样的|怎样的)滋味', t):
            return 'moment'
        t = re.sub(r'^(?:心里|内心|心中)', '', t)
        t = _skip(t, _QUAL)
        if t.startswith('怎么看'):
            t = t[3:].removeprefix('待')
            if t == '我':
                return 'bond'
            # "怎么看我的朋友" asks about a third person, not this pair.
            if not _PAIR.match(t):
                return None
        if t.startswith('过对我'):
            t = t[1:]
        if t.startswith(('对我', '对于我')):
            return _to_me(t[3:] if t.startswith('对于我') else t[2:])
        if re.fullmatch(r'(?:有)?(?:一种|那种)?(?:恋爱|心动|动心|亲密)的感觉', t):
            return 'moment'
        if re.fullmatch(r'(?:有)?(?:想过|想起|想念)我',t):
            return 'bond'
        if t.startswith(('我像','我更像','我算不算','我算是')):
            return 'bond' if _items(_skip(t[1:],_QUAL,_LINK,_COMPARE),_KIND) else None
        if re.fullmatch(r'(?:是)?(?:被我|受我)(?:所)?(?:性)?吸引(?:住)?|'
                        r'(?:因为我|为我)(?:而)?(?:心动|动心)|'
                        r'(?:喜欢|爱)(?:和|跟)我(?:在一起|聊天|相处|见面)|'
                        r'(?:最|更)?(?:喜欢|在意|讨厌|爱|欣赏)我的?(?:什么|哪一点|哪个地方|哪一面|哪里|什么地方)|'
                        r'最(?:在意|喜欢|爱|牵挂|讨厌|想念)的人是我|'
                        r'(?:会|想|想过|愿意|愿不愿意)?(?:和|跟)我(?:在一起|谈恋爱|交往|做朋友|成为朋友)', t):
            return 'bond'
        if _contrast(t):
            return 'bond'
        if t.startswith('有把我') and t.endswith('的感觉'):
            t = t[1:-3]
        alignment = _AS_ROLE.match(t)
        if alignment:
            role = t[alignment.end():].removesuffix('看')
            if re.fullmatch(r'谁|什么人?|哪种人|什么样的人', role) or _items(role, _KIND):
                return 'bond'
        if re.fullmatch(r'(?:是|算是)?我的?' + _KIN, t):
            return 'bond'
        if _items(re.sub(r'的程度(?:变|改变|有变化)$', '', t), _VERB):
            return 'bond'
        if re.fullmatch(r'(?:想我|想念我|和我聊天)(?:的时候|时)(?:会|还会|会不会)?' + _STATE, t):
            return 'moment'
        if re.fullmatch(r'因为我(?:和|跟|与)(?:别人|其他人|他|她)(?:聊天|相处|见面|说话)(?:而)?' + _STATE, t):
            return 'moment'
        if re.fullmatch(r'(?:是)?(?:因为我|为我|对着我)(?:才|而)?(?:感到|觉得)?(?:很|有点|不)?' + _STATE, t):
            return 'moment'
        if _items(t.removeprefix('感觉').removeprefix('像'), _FEELING):
            return 'moment'
        # Do not accept bare "你有情绪吗" as a measured state. It is a
        # capability question, handled separately from the current reading.
        if re.fullmatch(r'(?:的)?(?:心情|感受|感觉|情绪)(?:现在|今天|最近)?' + _TAIL.pattern, t):
            return 'moment'
        if re.fullmatch(r'的(?:心情|感受|感觉|情绪)', t):
            return 'moment'
        if re.fullmatch(r'(?:有|是|有着)?(?:什么|什么样的|怎样的)(?:心情|情绪|感受|感觉)', t):
            return 'moment'
    pair = _PAIR.match(t)
    if pair and _pair(t[pair.end():]):
        return 'bond'
    view = _VIEW.match(t)
    if view:
        role = _skip(t[view.end():], _QUAL, _LINK, _COMPARE)
        if role in ('谁','个什么样的人','人','重要','重要的人') or _items(role, _KIND):
            return 'bond'
    if re.fullmatch(r'(?:我(?:现在)?对你(?:来说|来讲|而言)?|对你(?:来说|来讲|而言)我)'
                    r'(?:到底|还|是不是|是否|有|有没有|有多|很|更|真的|算|算是|是|意味着){0,5}'
                    r'(?:性?吸引力?|重要|重要的人|什么|谁|什么人)', t):
        return 'bond'
    if re.fullmatch(r'(?:我在你(?:心中|心里|眼里|眼中)|在你(?:心中|心里|眼里|眼中)我)'
                    r'(?:到底|究竟|是|算|算是|有|占|占据|还|很|多){0,4}(?:谁|重要|什么|什么人|的?位置是什么|什么位置|怎样的位置|什么样的人)', t):
        return 'bond'
    role = re.match(r'我(?:是|是不是|算|算是|算不算)(?:你心里的|你的?)',t)
    if role and _items(t[role.end():], _KIND):
        return 'bond'
    return None


def _direct(clean):
    """Match one complete request, including the original short forms."""
    clean = ' '.join(clean.split())
    asked = '?' in clean
    clean = clean.strip(' .!?。~…')
    if not clean or _OFF_TOPIC.search(clean):
        return None
    if clean.isascii():
        en = re.sub(r'^(?:dorothy[, :]*)?(?:please tell me[, :]*)?', '', clean)
        if _EN_BOND.fullmatch(en):
            return 'bond'
        if _EN_NOW.fullmatch(en):
            return 'moment'
        return None
    t = clean.replace(' ', '').replace('您', '你')
    addressed = False
    for _ in range(5):
        match = _NAME.match(t) or _FRAME.match(t)
        if not match:
            break
        addressed |= match.re is _NAME
        t = t[match.end():].lstrip(',、:')
    if not t or re.search(r'[.:;。?!]', t):
        return None
    t = t.replace(',', '')
    asked = asked or bool(re.search(r'[吗么呢]|还好吧|是否|为何|如何|谁|怎样|哪种|哪一种|有没有|了没有|有多|几分|'
                                    r'还是|对不对|变没变|(.{1,2})不\1', t))
    route = _chinese(t, asked)
    if route is None and addressed and not t.startswith(('你', '我', '咱')):
        route = _chinese('你' + t, asked)
    return route


# A contextual route is narrower than the old standalone form. Never search
# for a substring that sounds like a question. Every surrounding clause must
# have an identifiable function, with only one remaining complete question.
_CLAUSE = re.compile(r'([^,;:.!?。\n]+)([,;:.!?。\n]+|$)')
_QUESTION = re.compile(r'\?|[吗呢嘛]|[么吧]$|怎样|(?<!没)怎么|如何|什么|谁|哪种|哪一种|是否|为何|'
                       r'有没有|有多|变没变|还是|(.{1,2})不\1')
_LEAD_TIME = re.compile(_TIME + r'|方才|昨天|刚|之前|前几天|这两天|上次|这次|有时候?|有一阵|这些天|这阵子')
_SCOPE_BREAK = re.compile(
    r'他|她|别人|有人|对方|人家|朋友说|同事|同桌|同学|老师|妈妈|爸爸|哥哥|姐姐|弟弟|妹妹|'
    r'替我|问|说(?!话|完|错|得|到)|[写抄]|原话|原文|发来|告诉|转述|复述|念|朗读|读到|记录|'
    r'台词|剧|台本|戏|设定|小说|歌词|例子|示例|举例|比如|例如|换句话|翻译|演|角色|模拟|扮|'
    r'日记|摘录|字条|留言|便签|短信|消息|来信|邮件|弹幕|对白|对话|例句|引语|引号|'
    r'语气|测试|试试|试一试|评论|标题|句子|作文|作业|诗句|台上|台下|音频|录音|文本|'
    r'(?:一句|一段|一行|这句|那句)(?:话|文字|对白|歌词)?$|'
    r'回答|回应|提起|谈论|解释|分析|定义|区别|含义|意思是|想知道|好奇|想听|想当|'
    r'请|麻烦|(?<![特离告分])别|不要|不用|不许|不准|拒绝|禁止|要求|算了|取消|不必|不想|不需要|不在意|不关心|'
    r'要你|希望你|叫你|让你|命令|必须|只能|假定|要是|假使|万一|倘若|若是|如果|'
    r'你是我|我是你|你要当|你当我|我当你|把你当|把我当|当你是|作为|从现在|资料|检索|计算|让我')
_ASSIGN = re.compile(r'(?:是|变成|成为|当作|当成|扮成|看成)(?:一对|一位|我的|你的|个)?' + _KIN)
_INTERACTION = re.compile(r'聊|认识|相处|见面|说话|见过|告别|离别|道别|来晚|打断|催促|陪伴|'
                          r'帮(?:上)?忙|没(?:有)?(?:注意|赶上|等到|来得及)')
_STORY = re.compile(
    r'(?:我|你|我们|咱们|咱俩|我俩|你我|你和我|我和你|你跟我|我跟你)'
    r'(?:' + _TIME + r'|这次|上次|昨天)?'
    r'(?:(?:刚|已经|也|还|一直|一起|曾经|又|才|总|有些|有点|有时|没|不小心|好像|其实|只|真的|这|那)|'
    r'(?:陪|等|催|打断|听|聊|认识|相处|见面|见到|见过|做|经历|在意|心里|想起|想念|'
    r'想了|担心|觉得|感觉|发现|注意|在一起|在这|说话|说错|跟你|跟我|和你|和我|来晚|很少|忽略)|'
    r'(?:带着|拿着|看着|记得|来到|找你|来找你|说完|看了|听了|收到了|有个|很久|好久))'
    r'[\u3400-\u9fff]{0,34}|'
    r'(?:这|那)(?:一|几)?(?:件事|下|句话|页|段话|段时间|场雨|阵子|次见面)[\u3400-\u9fff]{0,20}(?:了|过|之后|以后)|'
    r'(?:和你|跟你|与你)(?:聊|谈|认识|相处|见面)[\u3400-\u9fff]{1,12}|'
    r'(?:听完|听了|听到|看完|看到|读完|谈完|聊完|聊起|聊到|提到|想到|回顾|经历了?)'
    r'(?:我|你|我们|刚才|这|那)[\u3400-\u9fff]{1,20}')
_FRAME_ONLY = re.compile(
    r'(?:(?:我(?:现在|其实|真的|只是|只|就|还是|还)?)?想(?:再|认真|直接|单独)?'
    r'(?:问问?你?|问你?一下|问你?一句|知道|听听你的想法)|'
    r'我(?:只是|只|就|很|有点)?好奇|对不起|抱歉|谢谢你(?:一直)?(?:听我说|听我说完|陪我)|(?:先)?不(?:谈|说)别人|'
    r'(?:说|聊|讲|谈|话说|话聊)到(?:这里|这儿|这一步|这份上)|'
    r'(?:回到|说回|还是说说)(?:我俩|你我|你自己|咱俩|我们(?:两个|俩)?)(?:的事|本身|的关系)?|'
    r'(?:离开|抛开|撇开|跳出|先不谈|先不管)(?:这个|那个|刚才的|那些)?(?:角色|身份|故事|剧本|设定|称呼|标签)|'
    r'(?:不必|不用|不需要)(?:说|区分|分清)' + _TIE + r'(?:还是|或是?|和)' + _TIE + r')')
_SELF_VIEW = re.compile(
    r'我(?:刚才|现在|最近|以前)?(?:是不是|会不会|有没有|是否)(?:总是?|一直|已经|还|也)?'
    r'(?:把你|将你)(?:当成|当作|看成|看作|视为|当)(?:了)?(?:自己的|我的)?' + _KIN + r'[了呢呀啊]?')
_ASIDE = re.compile(
    r'(?:(?:也许|也可能|或许|可能|当然|也)?(?:都|两个都|两者都|两种都)不是|'
    r'我(?:只|只是|就)?(?:想听听?|想知道)(?:你(?:自己)?的)?(?:真话|实话|真心话|真实想法|真实感受)|'
    r'我(?:只|只是|就)?(?:在)?问(?:一下|问)?(?:你(?:自己)?的)?(?:感受|感觉|想法|心情|情绪|关系)|'
    r'不是(?:在|要)?(?:提要求|给你压力|要求你表态|给你下定义|让你选)|'
    r'(?:别|不必|不用|不需要|不要)(?:安慰我|哄我|迎合我|迁就我|勉强自己|顾虑我|担心我))')
# Leaving out terminology is not the same thing as imagining a hypothetical
# relationship. Only a list of terms, not a role/action, can fill this frame.
_TERM = r'(?:同学|同事|师生|' + _KIN + r'|' + _TIE + r')'
_WITHOUT_NAMES = re.compile(
    r'^(?:要是|如果)?(?:先|暂且|暂时)?不(?:拿|用|以)' + _TERM + r'(?:[、和或]' + _TERM + r'){0,3}'
    r'(?:这类|这些|那些|这样的|之类的)?(?:词语?|称呼|标签|名词|说法)(?:来|去)?'
    r'(?:给(?:我们|咱们|咱俩|你我)(?:定性|下定义|贴标签)|定义(?:我们|咱们|咱俩)(?:的关系)?)[,;。]')


def _background(clause, stop, prior):
    if _SELF_VIEW.fullmatch(clause):
        return True
    if '?' in stop:
        return False
    if _NAME.fullmatch(clause) or _FRAME.fullmatch(clause) or _FRAME_ONLY.fullmatch(clause):
        return True
    if ':' in stop or _QUESTION.search(clause) or _SCOPE_BREAK.search(clause) or _ASSIGN.search(clause):
        return False
    fragment = _skip(clause, _LEAD_TIME)
    if prior and re.fullmatch(r'(?:也|又|却|反而)(?:想|觉得|感觉|有点)[\u3400-\u9fff]{1,10}', fragment):
        return True
    # "I just received ..." alone can introduce a letter, log or quoted
    # sentence. Require the other participant, an interaction or a self-report.
    if fragment.startswith(('我', '你', '咱')):
        partner = '我' if fragment.startswith('你') else '你'
        if partner not in fragment[1:] and not _INTERACTION.search(fragment) and not _FEELING.search(fragment):
            return False
    return bool(_STORY.fullmatch(fragment))


def _contextual(text):
    # Keep punctuation until ownership and speech boundaries have been checked.
    body = re.sub(r'[\r\n]+', '\n', text)
    body = re.sub(r'[^\S\n]', '', body).replace('您', '你')
    label_free = _WITHOUT_NAMES.match(body)
    if label_free:
        body = body[label_free.end():]
    if not body or _OFF_TOPIC.search(body):
        return None
    chunks = _CLAUSE.findall(body)
    if not 1 <= len(chunks) <= 9 or ''.join(a+b for a,b in chunks) != body:
        return None
    while len(chunks) > 1 and '?' not in chunks[-1][1] and _ASIDE.fullmatch(chunks[-1][0]):
        chunks.pop()
    for start, (clause, stop) in enumerate(chunks):
        remaining = chunks[start:]
        if len(remaining) <= 4 and all(p == ',' for _,p in remaining[:-1]):
            prompt = ''.join(a+b for a,b in remaining)
            # No subject inheritance from the setup. In particular, a trailing
            # "开心吗" can refer to the narrator or somebody else.
            if (_QUESTION.search(prompt.rstrip('.!。~…\n')) and
                    ('你' in prompt or _PAIR.search(prompt) or _NAME.match(prompt))):
                route = _direct(prompt)
                if route and (not label_free or route == 'bond'):
                    return route
        if not _background(clause, stop, start > 0):
            break
    return None


def classify(text: str) -> str | None:
    """Return 'moment', 'bond' or None, without reading or changing history."""
    # Visible one-turn commands select a local read, not the state to report.
    # The caller strips the editor's outer whitespace and enforces the 4k limit.
    if isinstance(text, str) and 3 <= len(text) <= 4000 and text[0] in '/／':
        if text[1:3] == '感受':
            return 'moment'
        if text[1:3] == '关系':
            return 'bond'
    if not isinstance(text, str) or not 0 < len(text) <= _LIMIT:
        return None
    clean = unicodedata.normalize('NFKC', text).casefold()
    if len(clean) > _LIMIT or any(unicodedata.category(c) in ('Cs', 'Cc') and not c.isspace() for c in clean):
        return None
    clean = ''.join(c for c in clean if unicodedata.category(c) != 'Cf').strip()
    if not clean.isascii() and clean.endswith(('。', '.', '!')) and not _QUESTION.search(clean.rstrip('.!。~…')):
        # Preserve telegraphic forms; a completed assertion is not a question.
        return None
    return _direct(clean) or (None if clean.isascii() else _contextual(clean))
