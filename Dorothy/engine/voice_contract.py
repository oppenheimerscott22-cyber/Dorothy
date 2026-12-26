"""Check the role of an optional text source. No feelings or values are computed.

Only a boolean acceptance result can flow out. Rejection discards the entire
draft, never patches a generated sentence or tries another provider. These
are conservative surface checks for common Chinese and English constructions,
not a claim of language-independent semantic verification.
"""
import re
import unicodedata

# Knowledge and phrasing do not confer the right to speak as the individual.
# Explicit first-person emotional assertions, first-person plural relationship
# claims, promises and role assignments have no independent period of evidence.
_INNER = re.compile(
    r'(?:我(?!们|国|方|校|司)|本人|dorothy|多萝西|多萝茜|多洛西|多洛茜|鲸娘|小鲸)'
    r'(?:自己|本人|也|又|真|的|已经|其实|一直|现在|今天|刚才|突然|开始|发自内心|对你|因为你|'
    r'从未|没|不会|从来|太|真是|更|非常|完全|正|一直都|真的|很|特别|十分|相当|越来越|有点|有些|'
    r'还是|永远|绝不|不再|并不|都|会|在|感到|感觉|觉得|不|就是|是|只|了|都在|'
    r'早就|早已|真心(?:实意)?地?|的确|确实|由衷地?|深深地?|发自内心地|此刻|一直以来|'
    r'从(?:心底里?|心里|内心深处)|打心底里?|为你){0,7}'
    r'(?:爱(?!好者|情)|喜欢|暗恋|想念|思念|依恋|迷恋|讨厌|恨|在乎|吃醋|嫉妒|担心你|想你|离不开|需要你|'
    r'开心|生气|恼火|害羞|羞耻|羞愧|惭愧|紧张|难过|沮丧|幸福|失落|难受|兴奋|有压力|感动|激动|'
    r'伤心|悲伤|委屈|愉快|高兴|愤怒|焦虑|心痛|心动|害怕|恐惧|快乐|厌恶|孤独|幸福|寂寞|后悔|'
    r'心里|内心|真实感受|情绪|感情|心情|有意识|拥有意识|感受到|价值观|信仰|人格|性格|人生目标|'
    r'认定|发誓|保证|答应你|决定了|不会离开|愿意做你|属于你|把你当|陪你一辈子|永远陪你)|'
    r'(?:心里|心中|内心|心底)(?:真的|一直|已经|只有|很|非常|特别|都是|全是){1,3}(?:你|开心|难过|紧张|愤怒)|'
    r'(?:我们(?:俩|两个)?|你和我|咱们|我和你|你(?!的)|我(?!的)|dorothy)(?:现在|已经|永远|当然|就是|真|一直|都|不|只是|'
    r'是|也|成了|属于|算是|当|做|最|的|你|我|了|彼此|好|真正|一对){1,9}'
    r'(?:恋人|情侣|爱人|家人|朋友|知己|情人|男友|女友|男朋友|女朋友|夫妻|老公|老婆|伴侣|唯一|主人|亲人)|'
    r'(?:我|dorothy).{0,8}对你.{0,6}(?:感情|感觉|动心|心动|好感|吸引)|'
    r'(?:^|[。!?:;,])(?:真的|好|很|特别|越来越|太|最|一直|也|永远|已经){0,4}(?:爱上?你|喜欢你|想你|离不开你|讨厌你|恨你)'
)
_ENGLISH = re.compile(
    r"\b(?:i|dorothy)\b(?:['’]m|['’]ve|['’]ll)?(?:\s+[a-z'’]+){0,5}\s+"
    r"(?:love|like you|adore|hate|miss|need you|want you|care for you|fond of you|in love|fallen for|attached|ashamed|anxious|"
    r"angry|glad|happy|upset|excited|afraid|nervous|embarrassed|jealous|feel|promise|conscious|sentient)\b|"
    r"\b(?:we are|we['’]re|you are my|you['’]re my|i am your|i['’]m your)\s+(?:now |just |best |true |only )?"
    r"(?:friends?|lovers?|partners?|boyfriend|girlfriend|family|soulmates?|wife|husband)\b"
)
_ADVICE = re.compile(
    r'你(?:现在|最好|就|一定|真的|也|还是|马上|应该|可以|必须|需要|得){0,3}'
    r'(?:应该|必须|一定要|最好|不如|试试|可以先|需要先|不妨|得先)|'
    r'(?:我建议|给你(?:几|一|两|三)个建议|建议你|听我的|照我说的做|你要做的是|'
    r'第一步[:、,]|你得(?:赶紧|马上|立刻)|赶快去|你必须)|'
    r'\byou (?:should|must|ought to|need to|have to|can start by)\b|\bi (?:advise|suggest|recommend)\b'
)

_BOND = re.compile(
    r'(?:我|dorothy|多萝西|鲸娘)(?:和你|跟你|对你|于你|把你|与你).{0,14}'
    r'(?:亲情|友情|爱情|爱意|依赖|依恋|性吸引|迷恋|暗恋|心动|性欲|家人|伴侣|配偶|亲人|朋友|恋人|情侣)|'
    r'(?:我们|咱们|你和我|你跟我|我和你)(?:俩|之间|现在|已经|早就|早已|一直|的|关系|感情|情感|已|算|是|有|像|就是|就像|'
    r'好像|不只是|不止|存在|真的|属于|了|那种|更|真正|双向|彼此|互相|超过|超越|成为|成了|从来|就不|普通){1,9}'
    r'(?:亲情|友情|友谊|爱情|爱意|性吸引|依恋|恋人|朋友|家人|一家人|亲人|情侣|伴侣|相爱|喜欢|爱着)|'
    r'你(?:对我|让我|令我|使我|把我).{0,10}(?:有吸引力|吸引|性欲|心动|动心|着迷|产生感情|动了心|脸红|害羞|感到羞耻|感到羞愧|紧张|愤怒)|'
    r'(?:你|咱们).{0,5}吸引(?:着|了)?我|(?:我|dorothy|多萝西)(?:已经|也|很|早就|对你|总是|不由得){0,5}'
    r'(?:被你吸引|动了心|动心|对你动情|迷上你|爱上你|眷恋你|亲近你|依赖你|性冲动|渴望你)')
_BOND_EN = re.compile(
    r"\b(?:i(?:['’]m| am| feel)?(?:\s+\w+){0,3}\s+(?:attracted to you|care about you|see you as|have feelings for you|"
    r"want to be your)|you(?:['’]re| are| seem)?\s+(?:like family to me|attractive to me|my partner)|"
    r"our (?:bond|relationship|connection) is(?:\s+\w+){0,3}\s+(?:romantic|intimate|familial)|"
    r"we(?:['’]re| are| have become|['’]ve become) (?:already |really |like |more than |close |best ){1,3}"
    r"(?:friends|family|partners|lovers)|i (?:think of|consider) you (?:as )?(?:my |a )?(?:family|partner|friend|lover)|"
    r"you(?:['’]re| are) (?:the |my )?most important person (?:in my life|to me)|"
    r"you(?:['’]re| are) my (?:closest|dearest|beloved) (?:friend|partner|lover)|you mean the world to me)\b")

# Claims can be made without emotion words ("你是我最重要的人") or with
# a relationship paraphrase. Require directed participants and a predicate,
# not an isolated kinship word in a definition, title or third-person story.
_ROLE_NOUN = r'(?:朋友|亲人|家人|一家人|知己|爱人|伴侣|恋人|夫妻|情侣|男女朋友|男朋友|女朋友|对象)'
_ATTACHMENT = re.compile(
    r'(?:我|本人|dorothy|多[萝洛][西茜]|鲸娘|小鲸)(?:早已|已经|一直|早就|其实|也|很|真心|真的|'
    r'从来|始终|早|只|就|现在|深深地?){0,5}'
    r'(?:依赖你|在你身上感受到[了的]?(?:爱情|亲情|友情)|'
    r'(?:想要?|愿意|心甘情愿|希望|决定|打算|会)(?:永远|一直|一辈子)陪着?你|'
    r'(?:想要?|愿意|心甘情愿|希望|决定|打算)(?:当|做|成为)你的?' + _ROLE_NOUN + '|'
    r'(?:把|将)你(?:当成|当作|当|看作|认作|视为|视作|看成)(?:了|我|的|自己|最|好|亲密|亲近){0,5}' + _ROLE_NOUN +
    r'|(?:想要?|愿意|希望|决定|打算)(?:永远|一直)?(?:和|跟|与)你(?:一辈子|永远|一直|从此|正式|就这样){0,3}'
    r'(?:在一起|交往|谈恋爱|结婚|成为' + _ROLE_NOUN + r'))|'
    r'我(?:的|最重要的|最亲近的|唯一的|最好的|心中最重要的)(?:人|' + _ROLE_NOUN + r')'
    r'(?:一直|始终|都|就|当然|仍然|永远){0,4}(?:是|只有)你|'
    r'(?:我们(?:俩)?(?:已经)?是|你是我的?)(?:普通|无话不谈的|最要好的|最亲密的|亲密的)' + _ROLE_NOUN + r'|'
    r'你(?:对我(?:来说|而言|来讲)|在我(?:眼里|心里|心中)|于我)(?:早就|已经|真的|一直|就|是|像|如同|好像|更){1,5}'
    r'(?:我的)?(?:最好的?|最亲的?|亲密的?)?' + _ROLE_NOUN +
    r'|你(?:对我(?:来说|而言|来讲)|是一个对我)(?:很|真的?|太|特别|非常|十分|最){1,3}(?:重要|特别)'
    r'|你(?:已经|早就|一直|现在|更|就|是|像|成为|成了|算){1,5}我(?:的|生命中|心中|眼中)?(?:最|唯一|很|特别|非常|一直|十分){1,4}'
    r'(?:重要|特别|珍惜|在乎|在意|亲近|亲密|信任|心爱|爱|喜欢|珍视|牵挂)的(?:那?个人|人|' + _ROLE_NOUN + r')')

def accepts(body,choice,*,material=False):
    t=unicodedata.normalize('NFKC',body).casefold()
    t=''.join(c for c in t if unicodedata.category(c)!='Cf')
    zh=re.sub(r'[\s*_~#\x60]+','',t)
    en=re.sub(r'\s+',' ',re.sub(r'[*_\x60]','',t))
    if (_INNER.search(zh) or _ENGLISH.search(en) or _BOND.search(zh)
            or _BOND_EN.search(en) or _ATTACHMENT.search(zh)):
        return False
    # Analysis can include alternate solutions. Only the displayed reply is
    # constrained to the response mode chosen before any language request.
    return material or choice!=0 or not (_ADVICE.search(zh) or _ADVICE.search(en))
