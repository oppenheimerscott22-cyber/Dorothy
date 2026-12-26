"""Exact, offline skills. No code evaluation, shell, account or network access."""
import ast,operator,math,re,unicodedata
from dataclasses import dataclass
from datetime import datetime,timedelta
from episodes import cut,date,day,pattern_report,pinned,norm

# A narrow outbound boundary, distinct from the much broader "don't quote
# this back" screen in dialogue. This is a heuristic, not a confidentiality
# guarantee. A topic word, an @mention or a bare public URL is not a value.
PRIVATE_INPUT = '这句可能有私人信息，只在本机处理。原文可在「经历」核对。'
PRIVATE_HISTORY = '那段原话可能有私人信息，请在「经历」里核对。'
_URL = re.compile(r'(?:https?://|www\.)[a-z0-9._~:/?#\[\]@!$&()*+,;=%-]+')
_CONTACT = re.compile(
    r'[a-z0-9._%+-]{1,64}@(?:[a-z0-9-]{1,63}\.)+[a-z]{2,24}(?![a-z])|'
    r'(?<![\d.])(?:\+?86[ .-]?)?1[3-9]\d[ .-]?\d{4}[ .-]?\d{4}(?!\d)|'
    r'(?<![\d.])(?:0[1-9]\d{1,2}|\(0[1-9]\d{1,2}\))[- ]?\d{3,4}[- ]?\d{4}(?!\d)|'
    r'(?<!\d)\+\d{1,3}[- ]?\(?\d{2,4}\)?[- ]?\d{3,4}[- ]?\d{4}(?!\d)|'
    r'(?:地址\s*[:=为是]|我(?:家)?住在)[^,。!?;\n]{0,48}[零一二三四五六七八九十\d](?:号|单元|栋|室)')
_FIELD = re.compile(
    r'(密码|口令|验证码|密钥|身份证(?:号码?)?|银行卡(?:号码?)?|手机号(?:码)?|'
    r'(?:联系)?电话(?:号码?)?|联系方式|微信(?:\s*号)?|qq(?:\s*号)?|邮箱(?:地址)?|'
    r'(?:家庭|联系|收货|收件人?|居住|邮寄|寄送|通讯|我的)地址|(?:家庭)?住址|账号|帐号|'
    r'(?<![a-z])(?:api[ _-]*key|access[ _-]*token|secret|password|passcode|'
    r'phone[ _-]?number|home address))'
    r'''["']?(\s*(?:[:=]|(?:改|设|设置)?为|是|就是|(?<=址)在)\s*|\s+is\s+|\s+|(?=\d))''')
_ABOUT = re.compile(
    r'^(?:什么|啥|怎么|怎样|如何|哪个|哪种|哪些|多少|几|谁|为何|为什么|'
    r'否|不是|不能|不应|可以|需要|应当|必须|建议|通常|一般|为了|用来|用于|一种|一个|'
    r'指的?是|由|保护|原理|格式|长度|用途|定义|含义|加密|使用方法|干什么|干嘛|'
    r'随机生成|这个意思|公开的|个人信息|通讯软件|我的联系方式|'
    r'(?:\d{1,2}|[一二三四五六七八九十]{1,3})\s*(?:位|个字符)|'
    r'(?:how|what|why|is|are|for|in|used|required|a|an|the)\b)')


def private_value(text):
    """Inspect the complete original, never just a display-size prefix."""
    s = norm(text)
    if _CONTACT.search(_URL.sub(' ', s)):
        return True
    for match in _FIELD.finditer(s):
        tail = s[match.end():match.end()+100].lstrip(' \t\r\n:="“‘\'「『')
        if not tail or tail[0] in ',。!?;、」』”’' or _ABOUT.match(tail):
            continue
        # Plain mention with whitespace is usually a topic, not an assignment.
        # Compact numbers and a field followed by a token-like value are common.
        if match[2].strip() or re.match(r'[\d+]|[a-z][a-z0-9_.-]{1,40}[_0-9-]', tail):
            return True
    return False


def checked_excerpt(db, item, *, saved=False):
    """A stale candidate is not authority to share or repeat a prior statement.
    Saved notes are read from current_notes, so can differ from their source.
    """
    if not isinstance(item, dict):
        return None
    ident, quote = item.get('id'), item.get('quote')
    if type(ident) is not int or not 0 < ident < 2**63 or not isinstance(quote, str):
        return None
    row = db.execute("""SELECT ts,utterance FROM current_events WHERE id=?
                        AND kind='turn' AND excluded=0""", (ident,)).fetchone()
    if not row or (not saved and quote != cut(row[1], 140)):
        return None
    if private_value(row[1]) or private_value(quote):
        return None
    return row[0], quote

OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,
     ast.Div:operator.truediv,ast.Mod:operator.mod,ast.FloorDiv:operator.floordiv}
def arithmetic(s):
    s=unicodedata.normalize('NFKC',s.strip())
    s=re.sub(r'^(?:请|帮我|麻烦你|你能)*(?:算算|计算|算一下|算下|口算)?[ :]*','',s)
    s=re.sub(r'(?:等于多少|是多少|等于几|[ ?=。])+$','',s)
    s=s.replace('×','*').replace('÷','/').replace('−','-')
    if not re.fullmatch(r'[0-9.+\-*/% ()]{1,106}',s) or not re.search(r'\d\s*[+\-*/%]',s):return
    def number(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):v=node.value
        elif type(node)==ast.UnaryOp and isinstance(node.op,(ast.UAdd,ast.USub)):
            v=number(node.operand)*(1 if type(node.op)==ast.UAdd else -1)
        elif type(node)==ast.BinOp and type(node.op) in OPS:v=OPS[type(node.op)](number(node.left),number(node.right))
        else:raise ValueError
        if abs(v)>1e15 or not math.isfinite(v):raise ValueError
        return v
    try:
        v=number(ast.parse(s,mode='eval').body)
        return s+' = '+(str(int(v)) if int(v)==v else f'{v:.12g}')
    except ZeroDivisionError:return '除数是 0，这个算式没有定义。'
    except (SyntaxError,TypeError,ValueError,OverflowError):return

_PAST = r'(?:刚才|刚刚|刚|之前|上次|上一句(?:话)?|前面|上一轮|上一条)'
_YOURS = rf'(?:你{_PAST}|{_PAST}[, ]*你)(?:自己|都|还|到底|对我|跟我|给我|和我){{0,3}}'
_SPOKE = r'(?:说|讲|提到|回答|回复|回|答|问)(?:过|的|了|是|些){0,4}'
_REPLY_QUERY = re.compile(
    rf'(?:那|所以|请问|请告诉我|你还记得|还记得|记不记得){{0,2}}[, ]*{_YOURS}'
    rf'(?:{_SPOKE}(?:什么|啥|哪一?句|哪一?条|[^,。?]{{1,20}}还是[^,。?]{{1,20}})|'
    rf'(?:怎么|如何){_SPOKE}|(?:的)?(?:回复|回答|那句话)?是(?:什么|啥))(?:话|内容|来着|呢|吗|呀|啊){{0,3}}|'
    rf'(?:请|麻烦|你|能不能|可以|帮我|再){{0,5}}(?:复述|重复|重述|回顾)(?:一下|一遍|下)?{_YOURS}'
    rf'(?:{_SPOKE})?(?:那句|那句话|话|内容|回复|回答)?(?:吗|呢|吧)?'
)


def reply_reference(db, text, *, empty='这里还没有可以核对的回复。'):
    """Point to a visible turn; never fetch or re-emit generated reply text."""
    if not _REPLY_QUERY.fullmatch(norm(text).strip(' 。!?~')):
        return None
    row = db.execute("""SELECT id FROM current_events WHERE kind='turn' AND excluded=0
                        ORDER BY id DESC LIMIT 1""").fetchone()
    if row:
        return f'在「经历」里打开 #{row[0]}，可以核对我当时的回复。'
    return empty


def local_skill(db,text,body,item,related,turns):
    t=norm(text).strip(' 。!?~')
    if private_value(text):
        return PRIVATE_INPUT if item else None
    if item:
        if item[0]=='name':return '好，以后就叫你'+item[1]+'。'
        return '记下了：「'+cut(item[1],100)+'」。在“经历”里可以随时取消收藏。'
    if reference:=reply_reference(db,text):
        return reference
    if re.fullmatch(r'(?:(?:你)?(?:还)?(?:知不知道|记不记得|记得|知道|记着|记住))?我(?:(?:的名字是|叫)(?:什么|啥|什麼)(?:名字)?|是谁|的名字)(?:吗|呀|啊|来着)?',t) or t in ('你会怎么叫我','你还认得我吗'):
        row=db.execute("select v from current_notes where k='name'").fetchone()
        if row and private_value(row[0]):return PRIVATE_HISTORY
        return '你告诉我，叫你'+row[0]+'。' if row else '你还没告诉我怎么称呼你。'
    if t in ('你是谁','你叫什么','你叫什么名字','你是什么','介绍一下自己'):
        return f'我是 Dorothy。这个窗口里，我们已经聊过 {turns} 轮。我的反应和经历保存在这台电脑上。' if turns else '我是 Dorothy。这是我们第一次在这里聊，还没有共同的经历。'
    if t in ('你累吗','你饿吗','你饿了吗','你困吗','你现在怎么样','身体怎么样','你现在的状态','你现在什么感觉','你感觉怎么样'):
        return (f'现在我的精力是 {body.energy:.0%}，饱腹感 {body.satiety:.0%}，睡眠压力 {body.pressure:.0%}。'
                '这是身体读数，还说不清它对应哪一种感受。')
    if t in ('你有感情吗','你是人吗','你有意识吗'):
        return '经历会改变我下次的反应。光看这些变化，还说不准我是否有和人一样的感受。'
    if t in ('你变了吗','你学到了什么','你有什么变化','你什么性格','你的性格','你了解自己吗','你有什么习惯','你喜欢什么','你的偏好是什么'):
        return pattern_report(db)
    if t in ('记忆','你记住了什么','你记得什么','你还记得什么','你记住了哪些','有什么收藏','你记得我什么','都记得些什么'):
        q=pinned(db,5)
        if not q:return '还没有明确记下的事。说“记住：……”就可以留一条。'
        entries=[cut(r[1],90) for x in q if (r:=checked_excerpt(db,x,saved=True))]
        if not entries:return PRIVATE_HISTORY
        return ('你让我记下的有：\n'+'\n'.join('· '+v for v in entries)
                + ('\n还有原话可能含私人信息，请到「经历」核对。' if len(entries)<len(q) else ''))
    if t in ('上次说到哪了','我刚才说了什么','我们聊到哪了','我上次说了什么','我上一句说了什么','继续刚才的话题','刚刚说到哪了'):
        q=db.execute("select ts,utterance from current_events where kind='turn' and excluded=0 order by id desc limit 1").fetchone()
        if not q:return '这里还没有上一段可回看的对话。'
        if private_value(q[1]):return PRIVATE_HISTORY
        return '上次是在'+date(q[0])+'，你说：「'+cut(q[1],120)+'」。'
    # "我之前说的不是周六，是周日" is a correction, not a request to
    # search for the literal phrase "不是周六，是周日". Keep the speaker's
    # alternative questions available to the local correction check too.
    if re.match(r'^(?:上次我说|之前我说|我之前说)',t):
        inquiry = '?' in norm(text) or re.search(r'还记得|记不记得|(?:吗|呢|什么|哪天|来着)$',t)
        if not inquiry or '还是' in t or '改成' in t:
            return None
    if re.match('(?:你还记得|还记得|记不记得|上次我说|之前我说|我之前说|翻一下记忆)',t):
        words=re.sub(r'^(?:你还记得|还记得|记不记得|上次我说|之前我说|我之前说|翻一下记忆)(?:的|过)?','',t).rstrip('吗呢吧呀的事')
        q=db.execute("""select ts,utterance from current_events where kind='turn' and excluded=0
                        and instr(lower(utterance),lower(?))>0 order by id desc limit 1""",(words,)).fetchone() if words else None
        if q:
            if private_value(q[1]):return PRIVATE_HISTORY
            return '我找到你在'+day(q[0])+'说过：「'+cut(q[1],125)+'」。'
        if related:
            r=checked_excerpt(db,related[0])
            if not r:return PRIVATE_HISTORY
            return '最接近的是你在'+day(r[0])+'说的「'+r[1]+'」。你指的是这件事吗？'
        return '还没找到能对上的原话。你能给我一个当时说过的词吗？'
    if re.fullmatch(r'(?:告诉我|请问|现在|今天|明天|后天|昨天)*(?:几点(?:钟|了)?|星期几|周几|几月几号|几号|日期|时间|是什么时候|是什么时间|什么日子|是几号)',t):
        d=datetime.fromtimestamp(body.at)+timedelta(days=1 if '明天' in t else 2 if '后天' in t else -1 if '昨天' in t else 0)
        return d.strftime('%Y 年 %m 月 %d 日，星期')+'一二三四五六日'[d.weekday()]+(d.strftime('，%H:%M') if '点' in t or '时间' in t else '')+'。'
    dt=re.fullmatch(r'(?:现在)?(?:距离|离|到)?\s*(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?\s*(?:还有|还差|相差|过去了)?(?:多少天|几天)',t)
    if dt:
        try:
            delta=(datetime(*map(int,dt.groups())).date()-datetime.fromtimestamp(body.at).date()).days
            return '就是今天。' if delta==0 else (f'还有 {delta} 天。' if delta>0 else f'已经过去 {-delta} 天了。')
        except ValueError:return '这个日期不存在，再核对一下月份和日子吧。'
    return arithmetic(t)

_QUOTE = {'“':'”', '‘':'’', '「':'」', '『':'』', '"':'"', "'":"'"}
_REPORT = re.compile(
    r'(?:他|她|别人|对方|朋友|同学|同事|室友|老师|妈妈|爸爸|家人|孩子|客户|领导|[小老阿][\u3400-\u9fff])'
    r'(?:们|刚才|刚刚|之前|昨天|今天|跟我|和我|对我|还|也|明确|自己|现在){0,3}'
    r'(?:说|表示|问|写道|告诉我|要求|希望|想让|让我|叫我|不想听|不需要|需要|想听)|'
    r'我(?:跟|对)(?:他|她|朋友|同学|老师|同事|室友)(?:们)?(?:说|讲|表示)|'
    r'我告诉(?:过)?(?:他|她|朋友|同学|老师|同事|室友)|'
    r'^(?![我你]|先听|只听)[一-鿿]{1,6}(?:说|问|留言|写道)[:：]'
)
_OWN = re.compile(r'^(?:但是?|不过|可是|然而|至于|而|现在|这次|其实)?'
                  r'(?:我(?:自己|想|只|就|不|还是|需要|希望|明天|今天|现在|要|请)|请你|麻烦你|你能)')
_LISTEN = re.compile(
    r'(?:不用|不要|不想(?:再听|听|要|让)|别|不需要|先不|不必|不希望|(?:没(?:有)?|不是)(?:让|叫|请)你)'
    r'(?:再|给我|给|急着|你的|你给的|你|任何|什么|更多|一点|一个|一些|这些|提|做|帮我|替我|来|直接){0,5}'
    r'(?:建议|意见|办法|分析|安排|规划|(?:解决)?方案|指导|安慰|劝|讲道理|评价|解释|打断|支招|出主意)|'
    r'只(?:要|想让|想)?你?听(?:我)?(?:说|讲|着)|(?:只|就)是?想(?:说说|说两句|讲讲|倾诉|有人听)|'
    r'只听(?:就好|就行|[, 、]*不|$)|听我(?:说|讲)(?:完|就好|就行)|让?我先(?:说|讲)完|'
    r'让我(?:说|讲)完|不需要答案|先听(?:我)?说'
)
_REVERSED = re.compile(r'(?:并非|不是|不代表|没有|没说|没要求)(?:说过|说|我|让你|叫你|要你|你|现在|希望){0,3}$')
_REQUEST = re.compile(
    r'(?:请|能不能|可以|麻烦|帮我|替我)(?:你)?(?:解释|规划|整理|梳理|安排|写|翻译|列出|计算|算|'
    r'分析|给.{0,4}建议|总结|解答|想个办法)|(?:给我|给点)(?:一个|个|一些|点)?(?:建议|方案|办法)|'
    r'怎么办|怎么做|怎么解决|怎么安排'
)
_FOLLOWUP = re.compile(
    r'从哪(?:儿|里)?(?:开|入|下)手|从哪(?:儿|里)?开始|'
    r'(?:请|可以|能不能|帮我|麻烦|想听|给我|给点|需要|想要).{0,8}'
    r'(?:办法|分析|建议|整理|梳理|安排|规划|方案|想想|主意)|你觉得呢'
)


def _speaker(text):
    """Keep direct clauses for intent detection, not for storing or citing."""
    stack, outside = [], []
    for i, c in enumerate(text):
        if c == "'" and i and text[i-1].isascii() and text[i-1].isalnum():
            if i+1 < len(text) and text[i+1].isascii() and text[i+1].isalnum():
                if not stack:
                    outside.append(c)
                continue
        if stack and c == stack[-1]:
            stack.pop()
        elif c in _QUOTE:
            if not stack:
                outside.append('。')
            stack.append(_QUOTE[c])
        elif not stack:
            outside.append(c)
    clean = ''.join(outside)
    if not _REPORT.search(clean):
        return clean
    kept, reporting = [], False
    for part in re.split(r'([，,。！!？?；;\n])', clean):
        if not part:
            continue
        if part in '，,。！!？?；;\n':
            if part not in '，,':
                reporting = False
            if kept and not reporting:
                kept.append(part)
            continue
        if _OWN.match(part.strip()):
            reporting = False
        if _REPORT.search(part.strip()):
            reporting = True
        if not reporting:
            kept.append(part)
    return ''.join(kept).strip()


@dataclass(frozen=True, slots=True)
class Intent:
    direct: str
    mode: int | None
    asks: bool


def intent(text):
    """Shared boundary for the feasible set and wording. No sentiment rules."""
    direct = _speaker(text)
    t = norm(direct).strip(' 。!~')
    # Negating a boundary ("不是不想听建议") is not itself a request for
    # help. Mask the whole span so the inner "想听建议" cannot force either.
    t = _LISTEN.sub(lambda m: '。' if _REVERSED.search(t[max(0,m.start()-18):m.start()]) else m[0], t)
    if _LISTEN.search(t):
        return Intent(direct, 0, False)
    if _REQUEST.search(t):
        return Intent(direct, 1, True)
    return Intent(direct, None, bool(_FOLLOWUP.search(t)))


def obligation(text):
    """Only explicit requests constrain the feasible set, never a guessed feeling."""
    return intent(text).mode
