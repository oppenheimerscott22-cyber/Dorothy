"""Short, attributed listening. No affect labels, sentiment scores or story completion.

A request for quiet company is an instruction. A personal disclosure is not:
only the form of an already selected reply can change. No new model, stored
profile, interpretation of what an emotion means, or account operation.
"""
from __future__ import annotations
import re

_COMPANY=re.compile(
    r'^(?:现在|今天|这会儿|这时候|此刻)?[, ]*'
    r'(?:(?:我)?(?:现在|今天|这会儿)?(?:只是|只|就|就是)?(?:希望|想要|想|需要)(?:让|请)?你?|'
    r'能不能|可不可以|能|可以|请|你能不能|你可以|你能|麻烦你|请你|你|就|只)?'
    r'(?:静静地?|安静地?|先)?(?:陪(?:陪|着)?我(?:坐|待|呆|安静|静一静|歇)?(?:一下|一阵子?|一会儿?|会儿?|一小会儿?)?|陪(?:一会儿?|一阵子?)|'
    r'和我(?:一起)?(?:静静地?|安静地?)?(?:坐|待|呆)(?:一会儿?|会儿?)|陪一下)'
    r'(?:就好|就行|就够了|吧|呀|好不好|好吗|行吗|可以吗|吗)?[? ]*$')
_HUG=re.compile(
    r'^(?:我(?:现在|真的|有点|突然|好|很)?(?:就是|只是|只)?(?:想要|想|需要)'
    r'(?:(?:让)?你(?:抱抱我|抱我一下)|抱抱你?|抱你一下|(?:一个|个)拥抱|(?:一个|个)抱抱)|'
    r'(?:请你|你能不能|能不能|可以|能|请|你可以|你能)?(?:抱抱我|抱我一下|给我(?:一个|个)(?:抱抱|拥抱))|抱抱)'
    r'(?:就好|就行|吧|呀|好吗|可以吗|吗)?[? ]*$')

_SPACE=re.compile(
    r'^(?:(?:(?:我)?(?:现在|这会儿|今天)?|(?:现在|这会儿|今天)我)(?:只想|想要|想|需要)(?:先|暂时)?|让我(?:先)?|我先|我就想)'
    r'(?:自己|一个人|独自)?(?:静一静|静静|独处|冷静一下|安静一下|安?静一会儿?|'
    r'(?:独自|一个人|自己)?(?:安静地?|静静地?)?(?:待|呆|坐)(?:会儿?|一会儿?|一阵子))'
    r'(?:就好|就行|吧|好吗|可以吗)?[? ]*$')
_SHORT_HUG=re.compile(r'(?:只是|只|就)?(?:需要|想要|想)(?:一个|个)(?:拥抱|抱抱)(?:就好|就行|吧)?')
# A language request has to fill a complete, unquoted clause. Detect the
# requested verb, not a supposed need behind a disclosure or a name.
_LEAD=re.compile(r'^(?:不过|但是|可是|那么|而是|还是|那就|算了|但|那|也)?(?:还是)?(?:此刻|现在|这会儿|这次|今天)?')
_DIRECT_TO_YOU=re.compile(r'^(?:我(?:现在|今天)?(?:只是|只|就|还是)?(?:想要?|希望|需要|要)(?:请|让)?你|'
                          r'你?(?:能不能|可不可以|可以|能否)|最好)'
                          r'(?=(?:先|暂时)?(?:不必|不需要|不要|别|不用|保持|听着))')
_ASK=(r'(?:(?:我)?(?:这会儿|现在|今天)?(?:就|只是|只|还是|真的)?(?:想要|想|需要|希望)(?:让|请)?你?|'
      r'(?:麻烦|请)?你?(?:可不可以|能不能|可以|能|能否|愿意)?)(?:就|只|先|暂时)?')
_ENDING=r'(?:就好|就行|就够了|即可|好吗|好不好|行吗|可以吗|行不行|好么|吗|吧|呀|啊|嘛)?'
_MOMENT=r'(?:一小会儿?|一会儿?|会儿?|一阵子?|一小下|一下|片刻|几分钟)'
_WRITTEN=r'(?:隔着屏幕|在文字里|用文字|用一句话|用一行字|用几句话|文字里?|屏幕那头|线上|虚拟)(?:的)?'
_VIRTUAL=re.compile(_ASK+r'(?:'+_WRITTEN+r')?(?:给我|送我|来)?(?:一个|个|一次)?(?:'+_WRITTEN+
                    r')?(?:拥抱(?:我(?:一下)?)?|抱抱我?|抱我(?:一下|一会儿?))'+_ENDING)
_STAY=re.compile(_ASK+r'(?:在这(?:里|儿)?|留在这里|安静地?|静静地?)?'
                 r'(?:陪(?:着|陪)?我(?:坐着?|待着?|呆着?|歇)?(?:'+_MOMENT+r')?|陪着(?:就好|就行|就够了))'+_ENDING)
_CHAT=re.compile(_ASK+r'(?:在这(?:里|儿)?|过来)?(?:陪(?:着|陪)?我|和我|跟我|咱们|我们)'
                 r'(?:聊(?:聊天|天|[一几两]句话?|[几两]分钟|一下|一?会儿?天?|一聊|聊)|说(?:说话|话|几句话?|两句话?|一?会儿?话))'+_ENDING)
_TOPIC=re.compile(_ASK+r'(?:陪(?:着|陪)?我|和我|跟我)(?:聊聊|聊一聊|说说)(?:刚才|刚刚|今天|昨天|明天|今晚|昨晚|最近|之前|过去|上周|这次|那个|这个|那件|这件|我的)'
                  r'[\u3400-\u9fff]{1,16}'+_ENDING)
_LISTENER=re.compile(_ASK+r'(?:安静地?|静静地?)?(?:听(?:我)?(?:听|说|讲|着|完|说完|讲完|听我(?:讲|说)的?)?(?:就好|就行|即可|就够了|别打断|不用说话)|'
                     r'只听(?:不说|不问|着|我说)?|听我(?:讲|说)完?|听着吧?)')
_SILENT=re.compile(r'(?:请|麻烦)?你?(?:先|暂时|暂且|这会儿)?(?:别|不要|不必|不用|无需)(?:再|先|继续|跟我|对我)?'
                   r'(?:开口|讲话|说话|出声|发言|打扰我|说了|讲了)(?:了)?'+_ENDING+
                   r'|'+_ASK+r'(?:保持)?(?:安静|静一静|安静下来|静静)(?:'+_MOMENT+r')?'+_ENDING)
_NO_REPLY=re.compile(r'(?:这(?:一)?(?:条|句|条消息|句话)|这次|这会儿|我(?:现在|暂时)?(?=不需要))?(?:请|麻烦)?你?(?:暂时|先)?'
                     r'(?:不用|不必|别|不要|无需|不需要)(?:你|再|急着|马上)?(?:回复|回答|回|回应|回话|回信)'
                     r'(?:我|这(?:一)?(?:条消息|句话|条|句)|我的消息|消息)?(?:了)?'+_ENDING)
_CANCEL_HUG=re.compile(r'(?:我(?:其实|已经|现在)?|请你?|你)?(?:先|暂时|还是)?'
                       r'(?:不用|不要|不必|不想|不愿意?|不需要|不希望|不喜欢|不接受|不同意|别|不)(?:你|让你|让人|给我|被)?(?:再)?'
                       r'(?:一个|个|任何)?(?:'+_WRITTEN+r')?(?:抱(?:抱|着)?|拥抱|碰|触碰)(?:我|你)?(?:了|一下)?'+_ENDING)
_NICK=re.compile(r'(?:请)?你?(?:先|也)?(?:别|不要|不用|不必)(?:再)?(?:(?:给我|替我)?(?:起|取|加|用|叫|喊)'
                 r'(?:什么|任何|新的|个)?(?:昵称|绰号|外号|爱称|小名)|(?:叫|喊|称呼)我(?!起床|醒|去|来|做|把|起来)[\u3400-\u9fff]{1,6})(?:了)?'+_ENDING)
_CANCEL=re.compile(r'(?:算了|不必了|不用了|不要了?|还是算了|先不(?:要|用)了|我?(?:又|还是|现在)?不想(?:要)?了|当我没说|我收回(?:刚才|上面)?(?:那句|那句话|的话)?)')
_WITHDRAW=re.compile(r'^(?:不|不行|别了|不对|不要|等等|等一下)$|(?:反悔|算了|收回|撤回|说错|说反|'
                     r'没(?:有)?(?:同意|答应|准备好)|不同意|不要了|(?:还是|先)别了|别这样|别这么做|不是这个意思|算我没说|不想要了)|'
                     r'(?:不想|不愿意|不需要|拒绝|不要|不接受|不可以|不合适|不太好|别)(?:这样|那么做|这个|这么做)?(?:了|吧)?$|'
                     r'(?:抱抱?|拥抱|碰我).{0,5}(?:不要|不行|不可以|不舒服|不喜欢)|'
                     r'(?:别|不想|不愿|不要|不希望|不需要|不喜欢|不习惯|不允许|拒绝).{0,8}(?:拥抱|抱我|被抱|触碰|被碰|碰我)')
_REVERSE=re.compile(r'(?:请)?你?(?:不用|别|不必|不要)(?:再)?(?:安静|保持安静|等我|沉默|陪我|陪着我|陪我聊天|陪我聊了)(?:了)?'+_ENDING)
_ALONE=re.compile(r'我(?:现在|先)?(?:想|要|希望)(?:(?:把[\u3400-\u9fff]{1,12})?(?:独自|一个人|自己)(?:写完|做完|看完|走走|待着|待一会儿?|静一静)|安静'+_MOMENT+r')'+_ENDING)
_REPORT=re.compile(
    r'[※:<>]|如果|假如|假设|要是|比如|例如|翻译|转述|复述|台词|角色|扮演|演示|写(?:个|一|段|给|下|了|道)|'
    r'看见.{0,6}(?:说|写)|(?:怎么|怎样|如何)(?:回|答|讲|说|写)|转告|转达|发来|发给|发过来|发消息|转发|留言|教我|帮我|提醒我|'
    r'文案|改写|改成|这句话|句子|写作|写着|原话|有一句|歌词|找个?人|我问(?:过|她|他|妈|爸|老|小|同|朋)|'
    r'(?:收|发)(?:到|了)?(?:一条|一段|一封|了条)?(?:消息|短信|信息|微信|邮件|来信)|'
    r'(?:他|她|对方|别人|朋友|同学|同事|家人|孩子|老师|妈妈|爸爸|室友)(?:们|刚才|跟我|对我|也|在|曾经){0,3}'
    r'(?:说|问|写|讲|要求|希望|想|叫我|让我|告诉|喊|请求)|我(?:问我|对.{1,6}说|跟.{1,6}说|告诉|说过)|'
    r'(?:说|问|讲|回答|要求|告诉我|写道|转述|发来|喊|表示|提议|请求|强调)(?:了句|过|道|了|的是|我)?$')
_RESET=re.compile(r'^(?:但(?:是)?|然而|不过|而|可是?|至于)(?:现在|这次|此刻)?'
                  r'(?:我(?:自己|想|只|就|要|希望|现在|需要|改主意)|请你|你能)')
_FRESH=re.compile(r'^(?:现在|这次|此刻|请你|你能|我现在|我想请你|我自己)')
_HYPOTHETICAL=re.compile(r'如果|假如|假设|要是|翻译|复述|转述|台词|演示|举例|例句|比如|例如|文案|扮演|改写|改成|角色')
_SPEECH=re.compile(r'(?:说|问|讲|表示|写道|留言|原话是|有一句)[: ]*$')
_SWITCH=re.compile(r'^(?:但(?:是)?|然而|不过|而|可是?|至于)(?:现在|这次|此刻)?我(?:自己|现在|此刻|这次)')
_ADDRESS=re.compile(r'我(?:只想|想|需要|希望)(?:请|让)你|请你|麻烦你|你(?:可不可以|能不能|可以|能|先别|暂时别)')
_INDIRECT=re.compile(r'不是|不想|不愿|没有|并非|应该|要是|原本|本来|当时|小时候|以前|曾经|幻想|假装|'
                     r'觉得|以为|知道|问|发现|提过|确定|怎么|想过|希望过|听到|听见|看见|说|写|讲|告诉|让他|让她|请求|转达')
_META=re.compile(r'翻译|复述|转述|台词|例句|演示|角色|原话|(?:发给我|发来|留言|提的要求|说过|告诉我)的?|'
                 r'这(?:一)?句(?:话)?(?:是|该|怎么|如何|他|她)|什么意思|怎么(?:说|回|答|写)|转告|'
                 r'(?:我|你)(?:是)?在(?:对|跟|和).{1,8}(?:说|讲)|(?:不是|并非)(?:请|让|叫)?你|开玩笑')
_LIMIT=re.compile(r'(?:请)?你?(?:暂时|先)?(?:不用|别|不必|不要)(?:继续|再)?'
                  r'(?:(?:追|反|提)?问(?:我|原因|问题)?|(?:帮我|给我|替我)?(?:分析|提建议|出主意|想办法|讲道理))(?:了)?'+_ENDING)
_DENIAL=re.compile(r'(?<!是)(?:不是|并非|没有说|没说|说错了)')
_EXPLAIN=re.compile(r'^(?:只是|而是|其实是|就是|是)(?:我)?(?:现在|暂时|先)?(?:只|就)?(?:想|需要|希望|要)')
_QUOTES={'“':'”','‘':'’','「':'」','『':'』','《':'》','"':'"',"'":"'"}

def _outside(text):
    out=[];stack=[]
    for c in text:
        if stack and c==stack[-1]:
            stack.pop()
        elif c in _QUOTES:
            if not stack:out.append('※')
            stack.append(_QUOTES[c])
        elif not stack:
            if c in _QUOTES.values():return ''
            out.append(c)
    return '' if stack else ''.join(out)

def _direct(t):
    if len(t)>64:return ''
    if re.match(r'^我(?:现在)?(?:就|只是|只)?(?:想|希望|需要)?听',t):return ''
    if (_SPACE.fullmatch(t) and re.search('静|独处|独自|一个人|自己',t)) or _ALONE.fullmatch(t):return 'space'
    if _NO_REPLY.fullmatch(t):return 'ack'
    if _SILENT.fullmatch(t):return 'silence'
    if _LISTENER.fullmatch(t):return 'listen'
    if _CHAT.fullmatch(t) or (_TOPIC.fullmatch(t) and not _REPORT.search(t)):return 'chat'
    if (_COMPANY.fullmatch(t) and t!='陪一下') or _STAY.fullmatch(t):return 'quiet'
    if _HUG.fullmatch(t) or _SHORT_HUG.fullmatch(t):return 'hug'
    if _VIRTUAL.fullmatch(t) and re.search('我|请|能|想|你|文字|屏幕|来[个一]|一行字',t):return 'hug'
    return ''

def _personal(raw,t):
    t=re.sub(r'^我自己(?=想|希望|需要)','我',t,count=1)
    if kind:=_direct(t):return kind
    # Speech-to-text can leave no comma before the final direct address.
    # Only try a bounded suffix after a personal, non-reported preface.
    if (not re.match('^(?:我|今天|现在|刚才|这会儿|今晚|最近)',raw) or _REPORT.search(raw)):return ''
    m=_ADDRESS.search(raw,max(1,len(raw)-64))
    if m:
        before=raw[:m.start()]
        if (before.endswith(('了','啊','呀','呢','啦')) or re.fullmatch('我(?:现在|今天)?(?:有点|特别|很).{1,5}',before)) and not _INDIRECT.search(before):
            return _direct(raw[m.start():])
    return ''

def request(own):
    if not isinstance(own,str) or not 0<len(own)<=4000:return ''
    text=_outside(own.translate(str.maketrans('，；！？：',',;!?:')))
    if not text:return ''
    result='';reported=False;refused=False;closed=False;framed=False;no_reply=False
    denial=False;quoted_speaker=False
    for part,stop in re.findall(r'([^,;。!?.、\n]+)([,;。!?.、\n]*)',text):
        fresh=closed
        closed=bool(re.search(r'[;。!?.\n]',stop))
        raw=part.strip(' \t\r~～…')
        if not raw:continue
        # Keep “不是 X，只是想 Y” on the user's correction path. A direct
        # request to the listener (“而是请你…”) can still stand on its own.
        explaining=denial and not fresh and _EXPLAIN.match(raw) and '你' not in raw
        denial=bool(_DENIAL.search(raw))
        if explaining:
            result=''
            continue
        t=_DIRECT_TO_YOU.sub('',_LEAD.sub('',raw,count=1),count=1)
        # A comma alone cannot switch a reported speaker back to the user.
        # An explicit contrast can; a plain sentence break requires a fresh
        # address and may not break out of translation/conditional examples.
        if not framed and (_SWITCH.match(raw) or (not quoted_speaker and
                          (_RESET.match(raw) or (fresh and _FRESH.match(raw))))):
            reported=False;quoted_speaker=False
        if _META.search(raw) and result:return ''
        if _LIMIT.fullmatch(t):continue
        if not reported and re.fullmatch(r'(?:我)?(?:现在|又)?(?:改主意了|改变主意了|重新想过了)',raw):
            result='';refused=False;no_reply=False
            continue
        if not reported and (kind:=_personal(raw,t)):
            if no_reply:continue
            if kind=='ack':no_reply=True
            if kind=='hug' and (refused or result=='silence'):continue
            result=kind
            continue
        if not reported and result=='hug' and _WITHDRAW.search(raw):
            result='ack';refused=True
            continue
        if _REPORT.search(raw):
            reported=True
            framed=framed or bool(_HYPOTHETICAL.search(raw))
            quoted_speaker=quoted_speaker or bool(_SPEECH.search(raw))
            continue
        if reported:continue
        if _NICK.fullmatch(t):
            result=result or 'ack'
        elif _CANCEL_HUG.fullmatch(t):
            refused=True
            if result in ('','hug'):result='ack'
        elif result and (_CANCEL.fullmatch(t) or _CANCEL.fullmatch(raw)):
            if result=='hug':refused=True
            result='ack'
        elif _REVERSE.fullmatch(t):
            if result in ('quiet','silence','chat','space'):result=''
    return result

def accompany(kind,v):
    # Literal, short, and no invented physical contact.
    if kind=='quiet':
        return v.say('嗯，我在。我们就安静待一会儿。','好，先陪你一会儿。','可以。先不问了，我在。')
    if kind=='chat':
        return v.say('好啊，咱们聊几句。','当然，聊聊吧。我在听。','好，你说，我接着聊。')
    if kind=='listen':
        return v.say('嗯，我听着。','你说，我先听。','好，先听你讲。')
    if kind=='silence':
        return v.say('好，先不说了。','嗯。','好。')
    if kind=='ack':
        return v.say('好。','嗯。','明白。')
    if kind=='hug':
        return v.say('给你一个文字里的拥抱。','隔着屏幕，送你一个小小的拥抱。',
                     '那就用这行字抱抱你。','给你一个隔着屏幕的拥抱。')
    if kind=='space':
        return v.say('好，先给你留点时间。','嗯。等你想聊了再说。','好，先不打扰你。')
    return None

# Identify grammatical constructions, not whether their content is good
# or bad. Retain exact clauses including degree, tense and negative scope.
_TIME=r'(?:今天|刚刚|昨晚|刚才|最近|现在|此刻|那会儿|那一刻|这几天|当时|今天早上|这阵子)?'
_SCOPE=re.compile(r'要是|比如|如果|假如|假设|会不会|你觉得|可能是|也许是|据说|(?:说|问|写|讲|告诉我|表示|提到)(?:道|过|了)?$|'
                  r'(?:他|她|有人|别人|朋友|老师|同学|妈妈|爸爸)(?:跟我)?(?:说|问|写)|'
                  r'叫我|提醒我|教我|怎么|为什么|能不能|翻译|举例|写一|是什么|你说|你会|别再|别说|不想聊|不想说|不要|'
                  r'并非|不是|没说|说错|改口|误会|[“”「」"‘’《》\[\]<>：:；;?？]|\d{4}')
_FIRST=re.compile(r'^(?:(?:其实|只是|可是|不过|说真的|但是|可|但)?'+_TIME+r'我'+_TIME+
                  r'(?:一下子|突然|还是|心里|自己|也|才|刚|一直|都|又|真的|就|还有点|越来越){0,3}'
                  r'(?:感到|感觉|觉得|特别|格外|忽然|真的|很|好|有点|有些|挺|太|真|非常|相当|真是|蛮|既|又|越来越|一边|有种)'
                  r'[\u3400-\u9fff]{1,14}|[\u3400-\u9fff]{1,13}让我(?:感到|觉得|很|特别|有点|挺|太)[\u3400-\u9fff]{1,9}|'
                  r'我'+_TIME+r'[\u3400-\u9fff]{2,5}(?:好|太|特别|有点)(?:大|重|强|乱|多|沉)了?)$')
_SECOND=re.compile(r'^(?:但|不过|可|可是|但是|同时|然而|另一边|另一方面)?(?:我|心里)?'
                   r'(?:也|又|却|还|一边|另一方面)(?:很|有点|有些|感觉|觉得|感到|好|有种|挺|不太|特别|有些|有那么点)?'
                   r'[\u3400-\u9fff]{1,12}$')
_WITHIN=re.compile(r'(?:我|心里)(?:现在|当时|真是|今天|这会儿)?(?:又|既|一边)[\u3400-\u9fff]{1,6}'
                   r'(?:又|也|一边)[\u3400-\u9fff]{1,6}$')
_AVOID=re.compile(r'几|哪|叫什么|多久|多少|我叫|我姓|我在|发现|会了|找|完了|见到|训练|运行|提交|成功|出来了|'
                  r'打算|准备|计划|建议|确定|需要|给我|帮|不知|他叫|她叫|我说|我问')
_JOINT=re.compile(r'^(?:今天|刚才|刚刚|最近|昨天)?(?:和|跟|与)[\u3400-\u9fff]{2,10}'
                  r'(?:感到|觉得|特别|真是|很|好|有点|有些|挺|非常)[\u3400-\u9fff]{1,6}$')
_RETRACT=re.compile(r'不对|说反|搞错|更正|改口|算了|其实是|并没|并不|没那么|已经不|不再|收回|那是|原来是|误解|'
                    r'原话|转述|台词|假装|更准确|发来|说|问|写|告诉|改成')

def _spaced(parts,stated,v):
    """Keep the two ends verbatim, never turn an intervening event into a cause."""
    if len(parts)<3 or not _SECOND.fullmatch(parts[-1]) or _AVOID.search(parts[-1]):return None
    if any(_RETRACT.search(s) for s in parts):return None
    explicit=bool(re.match('^(?:但是?|可是|不过|可|却|同时)?我',parts[-1]))
    for i in range(len(parts)-3,-1,-1):
        first=parts[i]
        if not (stated(first) or explicit and _JOINT.fullmatch(first) and not _AVOID.search(first)):continue
        middle=parts[i+1:-1]
        if any(len(s)>19 or stated(s) or _SECOND.fullmatch(s) or
               (not explicit and re.search('他|她|别人|有人|同学|朋友|老师',s)) for s in middle):return None
        echo=f'「{first}」和「{parts[-1]}」'
        if len(echo)>30:return None
        if v.help:return v.say(f'{echo}。想先说哪一边？',f'{echo}。分开说也可以。',echo+'。')
        return v.say(f'{echo}，我都听到了。',f'{echo}。我在听。',echo+'。')
    return None

def reflect(parts,v):
    """Use the current speaker's short direct clauses only, after all caller
    visibility, private-data, correction, role, negation & question checks.
    No interpolation of previous words or assistant generated feelings.
    """
    if not 1<=len(parts)<=4 or any(not s.isprintable() or len(s)>30 or _SCOPE.search(s) for s in parts):
        return None
    def stated(s):return _FIRST.fullmatch(s) and not _AVOID.search(s) and len(s)<=19
    last=parts[-1]
    pair=len(parts)>1 and stated(parts[-2]) and _SECOND.fullmatch(last) and not _AVOID.search(last)
    parallel=len(last)<=19 and _WITHIN.fullmatch(last) and not _AVOID.search(last)
    def heard(echo):
        # Anchor a first, short acknowledgment in the actual words. A
        # phrase-selection tie must not silently drop half a disclosure.
        # On subsequent turns the usual anti-parroting cost wins again.
        if v.rows or len(echo)>16:return None
        if v.help:return v.say(f'{echo}。哪边在先？',f'{echo}。先分开看。')
        return v.say(f'{echo}，我都听到了。',f'{echo}。慢慢说。')
    if pair or parallel:
        echo=f'「{parts[-2]}」和「{last}」' if pair else f'「{last}」'
        if line:=heard(echo):return line
        if v.help:
            return v.say(f'{echo}。哪边在先？',
                         f'先把{echo}分开看看，想先说哪边？',
                         '先说说最先冒出来的那一头，再慢慢说另一头吧。',
                         '按先后顺序捋一捋，哪一头来得早一点？')
        return v.say(f'{echo}，我都听到了。',f'听见你说{echo}，我还在听。',
                     '可以两种都有。你慢慢讲，我听着。','嗯，前后这两层，都可以说。')
    if line:=_spaced(parts,stated,v):return line
    hits=[i for i,p in enumerate(parts) if stated(p)]
    if len(hits)!=1:return None
    i=hits[0];word=parts[i]
    def literal():
        if v.rows or len(word)>13:return None
        if v.help:return v.say(f'「{word}」。从哪一刻开始的？',f'「{word}」。先从那一刻说起吧。')
        return v.say(f'「{word}」。我听着呢。',f'「{word}」。愿意接着说吗？')
    if len(parts)>1:
        if i not in (0,len(parts)-1):return None
        scene=parts[i-1 if i else 1]
        if len(scene)>17 or _SECOND.fullmatch(scene) or re.search('^(?:但|可是|可我|不过|所以|却|又|没想到|后来|因为|结果|最后|并)',scene):
            return None
        if line:=literal():return line
        if v.help:
            return v.say(f'「{word}」。先想想，哪一刻最明显？',
                         f'先回到你说的「{scene}」。那时发生了什么？',
                         '把那件事和你当时的感觉放在一起看，从哪一刻开始的？',
                         '先从当时的情形捋起吧。')
        return v.say(f'「{word}」。想说的话，我就在听。',f'嗯，我听到了。「{scene}」这件事，你想接着说吗？',
                     '我在听。你愿意多讲讲当时那一刻吗？','嗯，我在。慢慢说。')
    if line:=literal():return line
    if v.help:
        return v.say(f'「{word}」。先想想，哪一刻最明显？',f'你说「{word}」。是刚刚才这样，还是有一阵了？',
                     '先想想第一次注意到它的那一刻吧。','从今天最明显的那一刻说起吧。')
    return v.say(f'你说「{word}」。愿意多讲一点吗？',f'嗯，听见你说「{word}」了。',
                 f'「{word}」。我听着呢。','你想说多少都行。')
