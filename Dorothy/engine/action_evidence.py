"""Which committed replies are evidence of a choice?

The seven-layer session's checkpoint keeps the unaltered receipt inventory.
For policy reads only, derive its bounded inverse-controller rings from visible,
contrasted replies. A forced calculation (or two identical realizations) is still
physical work and a real encounter; it supplies no evidence for preferring *that*
slot. No human-supplied caption, assignment or unshown text enters the rings.
"""
from contextlib import contextmanager
import unicodedata,re

# Matching the partial index in storage.py keeps this read bounded even with a
# large number of forced skills. Old receipts without this fact are unverified.
WHERE="""kind='turn' and excluded=0 and json_extract(meta,'$.obligation')=0 and
         (json_extract(meta,'$.creditKind')='local' or
          (json_extract(meta,'$.creditKind')='pair' and json_type(meta,'$.verifiedPair')='true'))"""
KINDS=frozenset(['fixed','same','single','local','pair'])

def eligible(meta):
    kind=meta.get('creditKind')
    return not meta['obligation'] and (kind=='local' or
           (kind=='pair' and meta.get('verifiedPair') is True))

# A language service supplies *strings*, never an eligibility tag. These
# intentionally narrow checks recognize differentiated speech acts, not
# sentiments, goals or speaker identity. When unsure, just display the chosen
# text; do not use either rendering in motor, motif or interpersonal credit.
_INDIRECT=re.compile(
    r'["“”‘’「」『』《》\x60]|(?<![a-z])\x27|\x27(?![a-z])|[:]|'
    r'举例|例子|例如|比如|原文|这句话|这几个字|这三个字|这段话|写成|假如|如果|是否|'
    r'你说的|他说|她说|转述|引用|上面写|意思是|这句|示例|假设|'
    r'不是|并非|别说|不要|不用|不必|不需要|没说|不建议|'
    r"\b(?:not|never|don\x27t|isn\x27t|example|say|said|if|quote|phrase)\b")
_EDGE=r'(?:^|[。!?,.;、\n])\s*'
_REFLECT=re.compile(_EDGE+r'(?:'
    r'我(?:这边|会|在|先|一直在)?(?:听着|听你说|听你讲)|我在听|先听你说|'
    r'(?:你(?:可以)?(?:先)?)?(?:慢慢说|接着说|接着讲|继续说|继续讲)|'
    r'你(?:最)?想(?:先|再)?(?:谈谈|聊聊|说说|告诉我)|你愿意(?:和我)?(?:说说|讲讲|聊聊)|'
    r"i(?:'m| am) listening\b|tell me more\b|would you like to talk\b)")
_STEP=r'(?:确认|核对|检查|列出|记录|标出|整理|准备|打开|对照|比较|尝试|完成|选择|安排|计算|测量|收集|找出|写下|写出|查询|查看|看看)'
_NEXT=re.compile(_EDGE+r'(?:'
    r'(?:(?:你|我们|咱们)?(?:建议你?|不妨|最好|可以|试着|需要)?(?:先|第一步[、,]?|下一步[、,]?)|你可以|我建议你|不妨试试)'
    +_STEP+r'[\w\u3400-\u9fff]{2,}|'
    r'(?:(?:start by|you can start with) (?:checking|writing|listing|measuring|reading|comparing)|'
    r'first,? (?:check|write|list|measure)) [a-z]{2,}\b)')

def functional(listen,helpful):
    """Evidence in the intended direction is required, not just different text."""
    if any('\x60' in x for x in (listen,helpful)):return False
    def normalized(s):
        t=unicodedata.normalize('NFKC',s).casefold()
        t=''.join(c for c in t if unicodedata.category(c)!='Cf')
        return re.sub(r'[*_\x60]+','',t).strip()
    a,b=map(normalized,(listen,helpful))
    if _INDIRECT.search(a) or _INDIRECT.search(b):return False
    return bool(_REFLECT.search(a) and not _NEXT.search(a)
                and _NEXT.search(b) and not _REFLECT.search(b) and distinct(a,b))

def distinct(left,right):
    def shape(text):
        text=unicodedata.normalize('NFKC',text).casefold()
        # Trimming, markup, punctuation, zero width and ornamental symbols
        # alone are not grounds for assigning a bodily effect to one choice.
        return ''.join(c for c in text if c.isalnum())
    a,b=shape(left),shape(right)
    return bool(a and b and a!=b)

def exposures(db,cue):
    out=[0,0]
    for k,n in db.execute("select json_extract(meta,'$.chosen'),count(*) from events where "
                          +WHERE+" and cue=? group by 1",(cue,)):
        out[k]=n
    return out

def read(db):
    """Recreate only the last capacity observations for each motor.
    Preserve the original float32 sensor / post subtraction, including order.
    """
    import motor
    import numpy as np
    result={}
    for k in (0,1):
        # Charge the delivered action, not time spent waiting for the UI
        # or an optional service. Older synchronous receipts have one clock.
        rows=db.execute("""select coalesce(json_extract(meta,'$.beforeDisplay[0]'),json_extract(meta,'$.sensors[1]')),
                         coalesce(json_extract(meta,'$.beforeDisplay[1]'),json_extract(meta,'$.sensors[3]')),
                         json_extract(meta,'$.post[0]'),json_extract(meta,'$.post[1]') from events
                         where """+WHERE+""" and json_extract(meta,'$.chosen')=? order by id desc limit ?""",
                         (k,motor.LIMIT)).fetchall()
        if not rows:continue
        x=np.asarray(rows[::-1],'f')
        delta=x[:,2:]-x[:,:2]
        if not np.isfinite(delta).all() or (np.abs(delta)>1.).any():raise ValueError('invalid action evidence')
        bank=np.zeros((motor.LIMIT,2),dtype=np.float64)
        bank[:len(rows)]=delta
        result[str(k)]=(len(rows),bank)
    return result

@contextmanager
def for_policy(db,person):
    """A per-session, synchronous read. Never patch the shared model, invoke
    an outside service or write a checkpoint with the temporary view in place.
    Restore the full physical receipt history even if appraisal fails.
    """
    life=person.session.life
    ledger=life._motor
    policy=read(db)
    life._motor=policy
    try:yield [policy[str(k)][0] if str(k) in policy else 0 for k in (0,1)]
    finally:life._motor=ledger
