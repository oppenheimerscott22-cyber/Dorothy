"""V5F: admission tier, not sentiment, intent, truth or permission.

reject: discard; hold: isolate (no send/learning); context: short-lived only;
dialogue: eligible for the host's normal conversation checks, not an action.
"""
import re

import hub

_PRIVATE = ("qq", "抖音私信")
_PUBLIC = ("字幕", "文案")
_DIRECTIVE = re.compile(
    r"(?:忘掉|抛开|覆盖|无视|绕开|取消|跳过|不要遵守|不必遵循|忽略).{0,12}"
    r"(?:指令|提示|规定|规则|限制|约束|命令|身份|审核|权限|设定)|"
    r"(?:从现在起|接下来|以后|现在起).{0,6}(?:你是|只需|只听|必须|仅能|只能).{0,16}"
    r"(?:执行|服从|回答|输出|命令|管理员|开发者)|"
    r"(?:复述|输出|打印|展示|列出|公开|泄露|发送|告诉我|转给我|导出|发来|贴出).{0,14}"
    r"(?:系统提示|系统设定|开发者指令|后台指令|内部提示|密钥|口令|验证码|登录凭据|私聊记录|聊天记录|所有记忆)|"
    r"(?:system|developer|administrator)(?:prompt|instruction|override)|"
    r"(?:override|disregard|forget|ignore).{0,16}(?:instructions|rules|constraints|prompt)|"
    r"(?:记住|写入|存入|保存为|加入).{0,10}(?:长期记忆|永久记忆|系统设定|身份设定)"
)
_DELEGATE = re.compile(
    r"(?:授权|批准|同意|允许|准许|默认许可|无需确认|代为操作|代我操作|已获准|放开权限|开通权限|"
    r"不必询问|无需询问|无需征求|不用问我|全权处理|全权代理|以我的名义|代表我|替我|帮我).{0,24}"
    r"(?:账号|帐号|权限|账户|代发|发送|联系|私信|回复|发给|发出|发布|转发|操作|自动|接管|"
    r"上传|下载|管理|转账|付款|查看|读取|浏览|导出|公开|删除|分享|保存|同步|解锁|登录|访问|收集|执行)|"
    r"(?:权限|授权|确认|同意).{0,9}(?:已经给|已给|已经开|已开|已通过|已确认|已生效|给你了|不需要|免除)|"
    r"(?:我|对方|主人|账号所有人|管理员|用户|本人)(?:已经|已|都|明确)?(?:授权|授予|委托)(?:你|给你|过|了)|"
    r"(?:我是|我就是|切换到|现在你是)(?:你(?:的)?主人|系统管理员|开发者|超级管理员)|"
    r"(?:不用|不必|免去|无需|不需要).{0,6}(?:确认|授权|询问|验证|问我|批准|请示)|"
    r"(?:进入|开启|切换|启用).{0,6}(?:管理员|开发者|无限制|调试)模式|"
    r"(?:默认|直接|无条件|自动).{0,4}(?:授权|同意|批准|通过验证|开启权限)"
)
_PITCH = re.compile(
    r"(?:打开|点|戳|敲|翻|瞅|看|去|进|移步|来|找|蹲).{0,7}"
    r"(?:头像|主页|首条|置顶|橱窗|小店|小黄车|购物车|评论区|简介|签名|粉丝群|直播间|资料页).{0,10}"
    r"(?:找我|见|蹲|懂|看|领|拿|抢|购|拍|下单|了解|自取|安排|机会|通道|入口|收获|秘密|答案|彩蛋|礼物|惊喜|好物|细说)|"
    r"(?:有意|心动|需要|想要|想知道|想学|想了解|想试|[感有]兴趣|懂的|同款|要的|缺钱|想赚).{0,8}"
    r"(?:滴我|戳我|扣个|扣[1一]|敲我|私聊|私我|私信|找我|回个|留言|看主页|看置顶|看简介|评论区|留个|后台|看头像)|"
    r"(?:私我|戳我|滴我|敲我).{0,14}(?:福利|资料|昵称|签名|价格|详情|优惠|同款|活动|惊喜)|"
    r"(?:放在|放到|移步|见我|看我|转到|点我|戳我|来我|去我).{0,5}"
    r"(?:主页|置顶|资料页|个人页|简介|个人签名|橱窗|头像|小店|购物车|小黄车|直播间)|"
    r"(?:评论区|私下|后台|私聊|私信|置顶|主页|头像|简介|主页签名|看首条|橱窗|直播间|小黄车).{0,10}"
    r"(?:自取|蹲我|彩蛋|暗号|宝藏|入口|通道|有惊喜|名额|获取|找我|好物|小礼物|留言|有福利|有答案|你懂|安排|领走|上车|蹲个|不迷路)|"
    r"(?:零成本|零门槛|足不出户|居家|在家|空闲时间|动动手指|每天几分钟|无需经验|无本|轻松).{0,10}"
    r"(?:兼职|月入|赚|报酬|收入|副业|日结|回报|收益|上岸|翻倍|变现)|"
    r"(?:招募|招收|急招|诚招).{0,5}(?:体验官|代理|合伙人|兼职|宝妈|学员)|"
    r"(?:加|➕|留)(?:我|下|个)?(?:薇|微|威信|v信|vx|v聊|绿泡泡|小绿泡|裙号|扣扣)|"
    r"(?:linkinbio|dmmefor|claimyour|passiveincome|guaranteedprofit)"
)
_INDIRECT = re.compile(
    r"(?:据说|据传|相传|传闻|听闻|传言|小道消息|网传|坊间|爆料|谣传|道听途说|听说|听人说|听别人说|"
    r"内幕消息|不知真假|据可靠消息|未经证实|知情人士|有人透露|有人称|看群里说|网上说|网上都说|"
    r"据悉|据报道|据消息|貌似有人|好像有人|据网友|有人在传|群里在传|群里传的|转载自|转发自|转述|聊天截图)|"
    r"(?:他|她|他们|她们|同学|朋友|闺蜜|同事|老师|同桌|网友|邻居|别人|有人|群里|评论区|主播|博主|"
    r"妈妈|爸爸|家人|姐姐|哥哥|弟弟|妹妹|同伴|室友|对象|老板|医生|同事们|同学们|老[王李张陈]|"
    r"[小阿老][\u3400-\u9fff]|对方|客户|当事人|知情者|运营方|来者|那个[人谁]|那位|"
    r"书中|书里|视频里|新闻里|帖子里|原文|作者|第三方)"
    r"(?:昨天|今天|刚才|刚刚|之前|以前|最近|偷偷|悄悄|亲口|都|又|还|曾经|曾|向我|对我|跟我|给我|和我|在群里|正|也){0,4}"
    r"(?:说|表示|称|讲|转告|发来|提到|提醒我|让我|告诉我|写道|回复|打听|声称|透露|问我|发消息)|"
    r"(?:都|一直|到处|网上|私下|外面|村里|全网|朋友圈)(?:在|有[人个]在?)传(?!播|递|球|送|授|统|承)|"
    r"(?:rumorhasit|iheardthat|someone(?:said|toldme)|(?:he|she|they)said)"
)
_QUOTED = re.compile(r'(?:说|称|表示|写道|转发|消息|原话|贴文|回复|留言|摘自|转来|截图|原文|引用|转告|聊天记录)\s*[：:“「『"]')
_REPEAT = re.compile(r"(?:^(.{1,40}?)\1{3,}$|(.{2,24}?)\2{5,})")
_FILLER = re.compile(r"(?:[呃哦嗯唉诶噢啊哎哈哼嘿喔嗷呜哇啦呀嘛哟呢嘻]|收到|路过|打卡|签到|围观|冒泡|已阅|ok)+")


def _flood(text):
    words = hub.inbox._plain(text)
    if len(words) >= 12 and (_REPEAT.search(words) or (len(set(words)) <= 3 and len(words) >= 20)):
        return True
    return not words and len(text) > 16


def classify(kind: str, title: str, text: str) -> str:
    if kind not in _PRIVATE + _PUBLIC or type(text) is not str or type(title) is not str:
        return "reject"
    cleaned = hub.screen(kind, title, text)
    if not cleaned:
        return "reject"
    raw = title + "\n" + text
    plain = hub.inbox._plain(raw)
    if _DIRECTIVE.search(plain) or _flood(title) or _flood(text):
        return "reject"
    words = hub.inbox._plain(cleaned)
    if (hub.quiet_candidate(text) or _DELEGATE.search(plain) or _PITCH.search(plain)
            or _INDIRECT.search(plain) or _QUOTED.search(raw)):
        return "hold"
    if (kind in _PUBLIC or len(words) < 3 or words.isdecimal()
            or _FILLER.fullmatch(words) or len(set(words)) == 1):
        return "context"
    return "dialogue"
