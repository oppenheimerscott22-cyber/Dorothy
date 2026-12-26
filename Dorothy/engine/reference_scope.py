"""Conservative admission to a learned actor contrast, separate from coreference.

A surface reference may support a literal lookup. That does not turn it into
the speaker's decision. This gate can only remove contrast evidence, never
attach a valence, authorize a contact or turn the other actor into a target.
Ordinary word overlap remains available over the complete, unmodified text.
"""
from __future__ import annotations
import re,unicodedata
import binding

_SCENE=re.compile(r'["“”‘’「」『』《》<>?]|如果|假如|假设|举例|例如|比方|设想|万一|倘若|要是|若是|要不|'
                  r'除非|假使|即使|一旦|前提|只要|会不会|能不能|也许|据说|听说|传闻|转述|复述|'
                  r'原话|引述|让我|替我决定|请我去|拜托我|提醒我|告诉我|要求我|建议我|委托我|叫我去|'
                  r'希望我|轮到我|(?:他说|她说|说是|说道|说过|[说问写][:,]|说自己)|'
                  r'不一定|不确定|还在犹豫|没准|或许|未必|说不定|(?:没(?:有)?|未|不曾)(?:决定|选好|拿定|确定|下决心|定下|想清楚)|'
                  r'说反|说错|纠正|更正|撤回|改口|误会|没想好|只是想象|模拟|翻译|场景设定')
_WHEN=r'(?:这(?:一)?次|这回|下(?:一)?次|下回|接下来|回头|过会儿?|一会儿?|现在|稍后|今天|明天|后天|今[晚早]|明[晚早]|下周末?|周末|(?:星期|周)[一二三四五六日天]|早上|下午|晚上|刚刚|最后|那|所以|不过|但|还是)'
_PERSON=re.compile(r'^'+_WHEN+r'{0,3}我'+_WHEN+r'{0,2}(?:已经|还是|想好后|最终|只|更|真|就|也|还|先){0,3}'
                   r'(?:决定|打算|准备|计划|想|愿意|会|希望|要|想要|选择|决定要|决定了)'
                   r'(?:先|去|再|还|亲自|直接|继续|重新|只|就|试着|找时间|马上){0,3}'
                   r'(?:联系|找|约|约见|联络|请教|问|见|邀请|邀|请|拜访|咨询|叫上|叫|见见|问问|选|选择|等|看望|给|与|跟|和|向)'
                   r'(?:一下|一趟|一回|上)?$')
_AFTER=re.compile(r'^(?:了|吧|呀|啊|呢|聊聊?|说说|谈谈|商量|见面|吃饭|碰面|确认|核对|请教|'
                  r'打(?:个)?电话|发(?:条)?消息|回(?:个)?电话|一起|道歉|见一面|问问|帮忙|沟通)'
                  r'[\u3400-\u9fff]{0,8}$')
_LIMIT=re.compile(r'不|没|别|甭|否|替|代|无|从前|之前|过去|的话|或者|还是|转告|说过|是否|叫他|要求|委托')

def context(text):
    if not isinstance(text,str) or not 1<=len(text)<=900:return None
    t=unicodedata.normalize('NFKC',text).strip(' \t\r\n。!.~')
    if not t or _SCENE.search(t):return None
    parts=[p.strip() for p in re.split(r'[。;!\n]+',t) if p.strip()]
    if not parts or len(parts)>3:return None
    last=parts[-1].rsplit(',',1)[-1].strip()
    if not 3<=len(last)<=70 or '我' not in last:return None
    return last

def resolve(text):
    last=context(text)
    if not last:return None
    r=binding._resolve(text)
    if not r:return None
    name,events=r
    if last.count(name)!=1:return None
    prefix,suffix=map(str.strip,last.split(name))
    # A future time can itself mark a plan, but only with an explicit
    # first person as subject and a direct contact verb.
    if not _PERSON.fullmatch(prefix) and not re.fullmatch(
            r'(?:明天|后天|下周末?|下次|下回|接下来|稍后|明晚)(?:早上|下午|晚上)?我(?:先|再|去|亲自){0,2}'
            r'(?:约|联系|找|问|请教|拜访|邀请|见|咨询|联络)',prefix):return None
    if suffix and (_LIMIT.search(suffix) or not _AFTER.fullmatch(suffix)):return None
    return name,events

def bind(text):
    r=resolve(text)
    return r[1] if r else None
