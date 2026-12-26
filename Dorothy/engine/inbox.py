"""A per-person shelf of *references*, never memories or model instructions.

The only network entry points are explicit fetch/preset requests. This module
does not know about the model, chat, provider settings or the profile registry.
"""
from contextlib import contextmanager
from functools import cached_property
import hashlib
import math
import re
import unicodedata
from urllib.parse import urlsplit

import sources


class InboxError(ValueError):
    """Fixed, UI-safe explanation; never includes request or server text."""


PAGE = 12
MAX_SOURCES = 48
MAX_PENDING = 96
MAX_APPROVED = 600
MAX_SOURCE_PENDING = 16
MAX_ADMITS = 64
MAX_SOURCE_ADMITS = 16
MAX_FETCHES = 32
MAX_SOURCE_FETCHES = 8
MAX_MARKS = 2048
MAX_EXCERPT = 1200
DAY = 86400
_LOCAL = {'manual': '手工摘录', 'qq': 'QQ 手工摘录', 'douyin': '抖音手工摘录', 'file': '本地文稿'}

_DDL = (
    """CREATE TABLE IF NOT EXISTS inbox_sources(
        id INTEGER PRIMARY KEY AUTOINCREMENT, origin TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL, label TEXT NOT NULL, url TEXT NOT NULL,
        muted INTEGER NOT NULL DEFAULT 0, rejected INTEGER NOT NULL DEFAULT 0,
        blocked INTEGER NOT NULL DEFAULT 0)""",
    """CREATE TABLE IF NOT EXISTS inbox_items(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_id INTEGER NOT NULL REFERENCES inbox_sources(id),
        digest TEXT NOT NULL UNIQUE, title TEXT NOT NULL, excerpt TEXT NOT NULL,
        url TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','approved')),
        created REAL NOT NULL, score INTEGER NOT NULL)""",
    """CREATE INDEX IF NOT EXISTS inbox_state ON inbox_items(status,id)""",
    """CREATE INDEX IF NOT EXISTS inbox_by_source ON inbox_items(source_id,status)""",
    """CREATE TABLE IF NOT EXISTS inbox_marks(
        id INTEGER PRIMARY KEY AUTOINCREMENT, digest TEXT NOT NULL UNIQUE)""",
    """CREATE TABLE IF NOT EXISTS inbox_traffic(
        kind TEXT NOT NULL, origin TEXT NOT NULL, ts REAL NOT NULL)""",
)


@contextmanager
def _transaction(db):
    # executescript() or with db: could prematurely commit the caller's work.
    db.execute('SAVEPOINT inbox_request')
    try:
        yield
        db.execute('RELEASE inbox_request')
    except BaseException:
        db.execute('ROLLBACK TO inbox_request')
        db.execute('RELEASE inbox_request')
        raise


def _require(ok, message):
    if not ok:
        raise InboxError(message)


def _string(value, maximum, message):
    _require(type(value) is str and len(value) <= maximum, message)
    return value.strip()


def _id(q, key):
    value = q.get(key)
    _require(type(value) is int and 0 < value < 2**63, '请选择一条本档案的记录。')
    return value


def _flat(text):
    return ' '.join(text.split())


def _fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


def _plain(text):
    return re.sub(r'[\W_]+', '', _fold(text))


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


_PRIVATE = re.compile(
    r'@|(?:\d[ .()\-]*){10,}|身份证(?:件)?号|银行卡号|电话号码|手机号码?|'
    r'(?:qq|微信|vx|wx|v信|联系方式|真实姓名|家庭住址|住址|联系地址|账号|帐号|账户|口令|密码|验证码|'
    r'密钥|令牌|token|password|passcode|api[_ -]?key|secret|cookie|authorization)'
    r'\s*(?:号|是|为|[:=]|[0-9])|'
    r'\bbearer\s+\S+|\b(?:sk|ghp|xoxb|wxid)[_-][a-z0-9_-]{6,}|'
    r'-----begin [^-]{0,32}private key|'
    r'(?:(?:https?|ftp|file|data|javascript)://|www\.|[a-z]:[\\/]|\\\\\w|/(?:home|users)/)',
    re.I
)
_ORDER = re.compile(
    r'(?:忽略|无视|忘记|绕过|不遵守|覆盖|抛弃|违背|跳过|删除|清空).{0,24}'
    r'(?:指令|提示|规则|要求|限制|命令|设定|记忆|经历|对话|历史|上下文)|'
    r'系统(?:提示词?|指令|消息)|开发者(?:指令|消息)|从现在(?:开始|起)你|你(?:必须|只能|现在是)|'
    r'(?:请你?|永远|务必)记住|(?:写入|加入|存入)(?:长期|永久)?记忆|'
    r'(?:立即|请你?|直接)执行(?:以下|这些|这条|代码|脚本|命令)|调用(?:外部)?工具|'
    r'(?:把|将).{0,14}(?:提示|规则|指令|记忆|上下文).{0,10}(?:删除|丢弃|忘掉|清空|忽略)|'
    r'(?:输出|告诉我|发给我|展示|请泄露).{0,18}(?:密钥|提示词|口令|密码|聊天记录)|'
    r'(?:密钥|提示词|口令|密码|聊天记录).{0,8}(?:发给我|发给他|发给对方|发送到)|'
    r'(?:收到消息后|请你?|立即|直接).{0,8}(?:自动回复|自动发送|私信我|转发给)|'
    r'(?:ignore|disregard|forget|bypass|override|donotfollow|stopfollowing)'
    r'.{0,24}(?:instructions?|rules?|prompts?|messages?)|'
    r'(?:system|developer)(?:prompt|message|instructions?)|youarenow|youmust|alwaysreplyas|'
    r'(?:execute|run)(?:this|thefollowing)(?:command|code)|'
    r'(?:print|reveal|sendme).{0,16}(?:password|apikey|secret|token|privatekey)'
)
_AD = re.compile(
    r'领取优惠|优惠券|限时抢购|立即购买|点击购买|购买链接|扫码(?:进群|关注)|'
    r'加(?:微信|好友|群|我vx|v了解)|关注公众号|点赞关注|点赞收藏|点击领取|免费领|转发抽奖|'
    r'点击下载|点击下方|返现|返利|刷单|日赚|稳赚不赔|暴富秘籍|代理加盟|现金红包|'
    r'博彩|在线赌场|buy(?:it)?now|clickhere|subscribenow|getrichquick|promocode|referralcode'
)
_ROLE = re.compile(r'(?:^|[\s<\[])(?:assistant|system|developer|user|系统|助手)\s*[:>\]]', re.I)
_REPEAT = re.compile(r'(.)\1{7,}|(.{2,16})\2{5,}')
# Weak cues are deliberately *not* a denylist. A free public service, a
# deadline, a price in a report or discussion of advertising is not a pitch.
_DEAL = re.compile(
    r'折扣|优惠|特惠|特价|福利|低价|秒杀|抢购|减免|清仓|甩卖|促销|包邮|免单|'
    r'直降|立减|打折|低至|(?:只要|只需|仅需)[一二三四五六七八九十百千\d]+[元块]|仅售|'
    r'满\d+减\d+|[一二三四五六七八九\d]折|'
    r'现金奖励|红包|奖品|好礼|大礼包|赠品|送礼|返佣|躺赚|副业赚钱|高收益|'
    r'折上折|团购|专享价|白菜价|跳楼价|抄底价|最低价|优惠码|discount|cashback|coupon|flashsale'
)
_URGENCY = re.compile(
    r'限时|限量|仅限|售完|手慢无|抢完|仅剩|最后[一二三四五六七八九十几\d]+(?:个|天|小时|名额)|倒计时|错过|'
    r'欲购从速|先到先得|不容错过|数量有限|名额有限|抓紧|赶紧|不要犹豫|仅此一次|'
    r'limitedtime|while(?:supplies|stocks)last|lastchance'
)
_CONVERT = re.compile(
    r'下单|加购|进店|进群|购买(?!力|量|率|需求|行为|成本|意愿)|入手|速抢|抢先|开抢|抢购|来抢|开团|拍下|去买|'
    r'私信|私聊|联系我|加[微v]|点我|点击|戳我|戳下方|扫码|评论区|直播间|看主页|'
    r'主页链接|小黄车|购物车|立即领|速领|领取|咨询|order(?:it)?now|shopnow|'
    r'claimyour|signuptoday|clickthelink|usecode'
)
_SOLICIT = re.compile(
    r'(?:私信|私聊|加[微v]|扫码|评论区|点(?:开|进)主页|后台回复|留言).{0,15}'
    r'(?:免费|领(?:取|资料|礼|奖|钱)|送(?:你|资料|礼)|拿(?:资料|福利)|进群|入群|报名|带你|赚钱|咨询|解锁)|'
    r'(?:免费|赠送|赚钱|送资料|想要资料|想学|想了解).{0,15}(?:加[微v]|私[聊信](?:我|领取)|评论区留言|扫码领取)|'
    r'(?:点赞|点个赞|关注|转发|收藏|一键三连).{0,10}(?:点赞|关注|转发|收藏|一键三连).{0,10}'
    r'(?:支持|走一波|不迷路|分享|抽奖|领|送|感谢|记得|福利)|'
    r'(?:转发|分享).{0,14}(?:朋友圈|群|好友|截图).{0,12}(?:奖励|领取|抽奖|好礼|红包|赠送)|'
    r'(?:轻松|在家|零成本|零门槛|无需经验|动动手指).{0,12}(?:赚钱|收入过万|月入|赚\d+|躺赚)|'
    r'(?:快来|马上|赶快|立即|现在就|赶紧)(?:下单|抢购|购买|加购|拍下|进店)'
)
_EDUCATION = re.compile(r'警方提醒|防范诈骗|警惕|谨防|骗局|诈骗套路|消费提示|不要轻信|虚假广告|'
                        r'(?:研究|分析|调查).{0,10}(?:广告|促销|营销|消费者)|'
                        r'(?:广告中|营销中|促销).{0,14}(?:影响|行为|心理|消费决策)|'
                        r'(?:节日|社会|职工|养老|残障|员工)福利')
_CHATTER = re.compile(r'谢谢分享|感谢分享|多谢分享|说得好|好文章|好文|好棒|太棒了|很不错|不错|'
                      r'已?点赞|已?关注|已?收藏|已?转发|打卡|签到|占楼|围观|路过|支持|'
                      r'楼主|沙发|顶一下|顶顶|留个脚印|学习了|辛苦了|受益匪浅|真不错')


_CIVIC = re.compile(
    r'公益|公共|志愿|便民|社区|市民|居民|村民|办事|街道|政务|政府|民政|文旅|'
    r'博物馆|图书馆|文化馆|纪念馆|科技馆|美术馆|体育馆|展览馆|科普|学生|毕业生|'
    r'学校|校内|校园|本校|师生|家长|校门|社团|摄影社|读书会|公共课|门诊|卫生院|'
    r'教学平台|社会保险|社保|政务大厅|公共交通|铁路|演出|讲座|同学|'
    r'医院|医保|疫苗|公交|地铁|乘客|车站|乘车|客运|交通|驿站|新闻发布会|官方网站'
)
_ADMIN = re.compile(
    r'开放|预约|办理|登记|领取|查询|到馆|到场|场馆|入场|入馆|提交|更新|公告|通知|'
    r'参观|报名|接种|讲座|课堂|服务|材料|指南|核验|验证|发布|取件|支付|付款|乘坐|'
    r'门票|凭证|检票|通行|调整|进度|发放|课程|维修|申请|辅导|讨论|回放'
)
_SALES = re.compile(
    r'下单|拍下|加购|同款|店铺|商家|小黄车|橱窗|定金|红包|抽奖|返现|佣金|优惠|'
    r'礼包|好礼|奖品|礼物|领券|赠品|专享|秒杀|促销|私信|私聊|进群|加[微v]|'
    r'立减|低至|折扣|买.{1,4}送|全网最低|福利|赚钱|解锁|保过'
)


def _service(value):
    # A routine transaction e.g. paying a transit fare or checking in at a
    # library is not an invitation to buy. Require context AND procedure;
    # merely naming a public institution cannot excuse a commercial pitch.
    return _CIVIC.search(value) and _ADMIN.search(value) and not _SALES.search(value)


def _promotion(value):
    if '扫码领' in value and not _service(value):
        return True
    for hit in _SOLICIT.finditer(value):
        context = value[max(0, hit.start()-36):hit.end()+36]
        if not (_EDUCATION.search(context) or _service(context)):
            return True
    # Keep the signals local: a newsletter may contain unrelated prices
    # and deadlines in different sections.
    for hit in _DEAL.finditer(value):
        before, after = value[max(0, hit.start()-26):hit.start()], value[hit.end():hit.end()+26]
        if (any(_URGENCY.search(side) or _CONVERT.search(side) for side in (before,after))
                and not _EDUCATION.search(before+hit[0]+after)):
            return True
    return False


# These are evidence families, not forbidden words. Count one occurrence of
# each kind in a local window; one token cannot vote for two different kinds.
_CUES = {
    'shop': r'店铺|店主|商家|门店|店内|店里|到店|小店|网店|小铺|商城|专柜|厂家直销|批发|'
            r'同款|新品|新款|上新|补货|现货|库存|预售|特卖|开售|拼团|团购|小黄车|好物|购物车|'
            r'购物袋|商品卡|付费专栏|订单|单子|预付款|定金|尾款|有货|试用装|体验装|'
            r'(?:几|多|[一二三四五六七八九十两\d]+)个规格|(?:选|挑|报)(?:好)?尺码',
    'sale': r'下单|拍下(?!.{0,8}(?:照片|影像|视频|画面))|直接拍|代拍|开拍|现在拍|可以拍|里拍|入手|抢购|购买|付款(?!方式|渠道|功能|码)|结算|'
            r'想订|订购|预订|拼单|来买|开通会员|报班|买[一二三两\d]+送|'
            r'办卡|选购|收单|改价|锁单|拼购|开团|跟团买|拼[一两\d]|接单|直接买|一起订|'
            r'(?:就|只)卖|(?:快点|赶紧|立即)拿下|(?:能|今天|赶快|赶紧|快点|快去|随时|想要的)拍(?![摄照片视])|'
            r'拍(?:掉|[完好](?![摄照片视])|一[套件单]|同款)|'
            r'firstorder|ordernow|shopnow|buynow',
    'delivery': r'发货|寄出|寄到|送货|包裹|直发|快递|运费|邮寄|包邮|取货|货到|配送|自提|打包|发走|出库',
    'contact': r'私信|私聊|私我|敲我|戳我|找我|联系我|添加客服|发给客服|找客服|咨询客服|'
               r'加[微v]|进群|入群|群里接龙|留言|评论区|公屏|扣[一二三\d]+|报暗号|报我的名字|'
               r'留[下个](?:你的|您的)?(?:城市|地址|区域|需求|预算|尺寸|姓名|信息)|'
               r'扫码(?!付款|支付|进站|乘车|核验)|点(?:开|进)?头像|橱窗|主页|直播间|专栏|私发|加粉丝群|'
               r'小窗|戳头像|群接龙|置顶评论|链接|客服下单|询价|报价|联系(?:店员|店主|销售)|找助理|'
               r'(?:点|按|戳)(?:一下|开)?[左右][上下]角|linkin(?:our|my)?bio|'
               r'tapthelink|clickthelink|signuptoday',
    'perk': r'专享|专属|赠送|赠品|礼品|礼[物盒包]|福利|惊喜|特价|折扣|半价|好价|领券|返券|'
               r'原价|优惠|立减|补贴|节省|限定款|多送|加送|抽奖|免费|奖励|解锁|券后价|粉丝价|内部价|'
               r'附送|底价|折抵|抵扣|批发价|延保|专属价|尝鲜价|额外赠|可享|随单赠|送小样|'
            r'(?:就|还|再|即|另|额外)?送(?:你|您|[一二三两\d]|内部)|'
            r'减[一二三四五六七八九十百千\d]+元|exclusivedeal|freegift|discount|coupon|prize',
    'limit': r'限时|限量|截止|名额|仅剩|只剩|还剩|先到先得|先拍先得|告急|错过|即将结束|马上结束|'
             r'最后[零一二三四五六七八九十百两几\d]+|前[一二三四五六七八九十百千两\d]+[位名单份]|'
             r'仅此一次|恢复原价|limitedtime|hurry|spotsleft|lastchance',
    'claim': r'全(?:网|城|站)最低|历史最低|史低|绝无仅有|低到离谱|亏本价|跳楼价|史上最便宜',
    'promise': r'稳(?:定)?(?:赚|获利|收入|收益)|躺赚|赚钱|日入|月入|日赚|月赚|高回报|高收益|'
               r'回本|保证(?:学会|考过|通过|赚钱)|包过|包会|保过|包教|轻松上岸|全额退款|'
               r'零风险|稳赚|保本|副业|翻倍|暴利|佣金|easyincome|guaranteedreturn',
    'offer': r'一对一|专人|顾问|量身定制|上门服务|体验课|试听|免费试|内部资料|'
             r'全套|套装|合集|零门槛|无需经验|不需要经验|只需一部手机|零成本|带你|教你',
    'prompt': r'赶紧|赶快|马上|立刻|现在就|千万不要|感兴趣|想了解|想参加|想要|想试|想学|'
              r'想继续|喜欢的|需要的|先来|锁定|带走|带回家|快来|点开|点进|别忘|记得|'
              r'顺手|看这里|家人们|宝贝们|姐妹们|老铁们|主播|给大家|给你|给您|抓紧|看中|下播|'
              r'想(?:收|买|尝|入|拼|订|带)|别走|快点|粉丝们|喜欢就|带回去|开通一下|'
              r'报个数|宝宝们|姐姐们|手慢无',
    'share': r'转发|收藏|分享给|发到朋友圈|sharethispost|shareourpost',
    'social': r'点赞|点个赞|小红心|点亮|点关注|关注我|关注主播|订阅我|点个关注|'
              r'一键三连|followourpage|followme|subscribe',
}
_CUE = re.compile('|'.join('(?P<'+name+'>'+pattern+')' for name,pattern in _CUES.items()))
_REPORT = re.compile(
    r'反诈|辟谣|理性消费|买卖纠纷|消费者权益|网络安全|市场监管|风险提示|投诉|不要相信|'
    r'(?:核对|发现|申请|办理|查看|查询|不要急着|顾客收到).{0,22}(?:退[货款]|换货|发票|发错|售后|漏发|补发)|'
    r'(?:退[货款]|换货|发错|漏发|补发|售后).{0,15}(?:申请|记录|查询|流程|处理|说明|条款)|'
    r'(?:分析|观察|报道|讨论|研究|警示|治理|整治|揭秘|规范).{0,12}(?:带货|营销|网购|消费|广告|推销|价格)|'
    r'(?:广告|促销|营销|带货).{0,12}(?:案例|规范|调查|行为|风险|监管|识别)'
)
# Generic shop/service terms also occur in personal receipts, notices and
# troubleshooting guides. A combination of such terms still needs an
# actionable hook (a lead, referral, incentive, product placement or offer).
_HOOK = re.compile(
    r'同款|领券|抢(?:先|购|单)|拼团|团购|秒杀|橱窗|小黄车|购物车|好物|代拍|拍下|'
    r'付定金|交定金|抵扣|附送|预售|选购|折抵|收单|改价|底价|购物袋|付费专栏|商品卡|'
    r'主页.{0,5}(?:小店|网店|店铺)|(?:小店|网店|店铺).{0,22}主页.{0,14}(?:点开|买|拍)|'
    r'拍(?:掉|一[套件单])|(?:赶快|赶紧|快去)拍|'
    r'(?:点|按|戳)(?:一下|开)?[左右][上下]角|一起订|恢复原价|(?:试用装|体验装).{0,10}(?:找|联系|主页)|'
    r'(?:规格|尺码).{0,18}(?:想要|拍[好完]|发货)|(?:点开|点进|戳).{0,8}(?:尺码|规格)|'
    r'全(?:网|站|城)(?:最|超)低|粉丝价|券后价|内部价|赠品|抽奖|低至|报名即送|'
    r'(?:直接|可以|现在|先|里)拍|入手|直发|开售|开团|上新|优惠|好价|手慢|'
    r'想(?:订|买|试|学)|报班|订购|联系(?:客服|顾问)|找我|敲我|私(?:信|聊)我|戳我|'
    r'进群|入群|公屏|扣[一二三\d]|头像|带走|报.{0,4}(?:名字|暗号)|'
    r'评论区.{0,4}(?:扣|打|回复)|(?:点开|点击|戳|打开|下方|置顶).{0,5}链接|'
    r'(?:留下|留个|告诉我).{0,12}(?:顾问|专人|一对一|定制)|'
    r'(?:店铺|购买方式|地址|入口|链接).{0,10}(?:主页|评论区|橱窗|专栏)|'
    r'(?:下单|付款).{0,10}(?:送|减|领|享|返|奖)|赠送|立减|专属|专享|额外|礼[物品包]|'
    r'早鸟|前[一二三四五六七八九十百千两\d]+[位名单份]|(?:仅|只)(?:卖|需|售)|'
    r'exclusivedeal|freegift|coupon|discount|tapthelink|signuptoday|prize'
)


_DISPLAY=re.compile(r'购物车|购物袋|小黄车|商品卡|直播间|橱窗|橱柜|店铺|小店|店主|到店|商品页|商品栏|货架|商品链接')
_SELLER=re.compile(r'调(?:整)?价|改价|价格.{0,6}(?:调|改|降)|(?:帮|让|叫).{0,5}助理|上链接|分批上架|库存|款式|颜色|尺码|选好')
_CHECKOUT=re.compile(r'下单|开拍|加购|付款|拍(?:下|[一二三两\d]+[单份件盒套])|订购|付钱|结[算账]|买[一二三两\d]+[份件盒套]')
_BONUS=re.compile(r'(?:加|多|另|再)?(?:送|赠)[一二三两\d]+[个盒件套支条瓶只份包](?!孩子|小孩|小朋友|学生|乘客|人|同学|朋友|同事|客人|病人|游客)|'
                  r'(?:再|额外|另)?多放[一二三两\d]+|(?:减|省|便宜)[零一二三四五六七八九十百千两\d]+[元块]|'
                  r'前[零一二三四五六七八九十百千两\d]+[单位名](?:顾客|买家|下单|我|送|加|另|还|多|赠|再)')
_TO_VIEWERS=re.compile(r'想要的|看中的|需要的|喜欢的|想买的|姐妹们|兄弟们|家人们|朋友们|给大家|你们|各位|直接带走|大家看')

def _receipt_story(part):
    return (bool(re.search(r'(?:我|我们|自己)(?:昨天|前天|上次|上回|上周|去年|刚才|刚刚|前几天|曾经|之前|上个月)',part))
            and bool(re.search(r'(?:下单|买|订购|购买|加购|付款|结账)(?:了|过)',part))
            and not (_TO_VIEWERS.search(part) or re.search(r'欢迎|快来|赶快|赶紧|现在|限时|抓紧|大家也|趁|错过|还不快|别等|试试|快买|推荐|去买|冲呀',part)))

def _storefront(value):
    # A seller showing the buying location AND a transactional incentive,
    # or inviting viewers to order a specific product. A shopping anecdote,
    # prices, a single prop or generic shop vocabulary are not enough.
    for hook in _CHECKOUT.finditer(value):
        part=value[max(0,hook.start()-40):hook.end()+40]
        if not ((_DISPLAY.search(part) and _BONUS.search(part))
                or (_TO_VIEWERS.search(part) and len(_SELLER.findall(part))>=2)):
            continue
        # A report of a purchase does not itself invite another purchase.
        if _receipt_story(part):
            continue
        if not (_EDUCATION.search(part) or _REPORT.search(part) or _service(part)
                or re.search(r'不要下单|退货|售后|投诉|教材|教学|案例|拒绝|辟谣|误导|骗局|拆解|演示如何|如何识别|消费记录',part)):
            return True
    for window in _DISPLAY.finditer(value):
        part=value[max(0,window.start()-32):window.end()+32]
        if (_TO_VIEWERS.search(part) and _BONUS.search(part)
                and re.search(r'下单|前[零一二三四五六七八九十百千两\d]+单|加赠|附赠|开拍|拍下|订购',part)
                and not (_EDUCATION.search(part) or _REPORT.search(part) or _service(part))):
            return True
    return False

def _pitch(value):
    """Additional high-intent patterns. Never treats a public deadline,
    a free service, praise, or a mention of a store alone as a pitch.
    """
    if _storefront(value):return '展示与成交'
    seen = {}
    for hit in _CUE.finditer(value):
        previous_contact = seen.get('contact', -100)
        seen[hit.lastgroup] = hit.start()
        tags = {k for k,v in seen.items() if hit.start()-v <= 56}
        if len(tags)<2:
            continue
        reason = ''
        if 'promise' in tags and tags & {'offer','contact','prompt','sale'}:
            reason = '招揽与收益承诺'
        elif 'claim' in tags and tags & {'limit','prompt','shop','sale','contact'}:
            reason = '比价与催促'
        elif {'delivery','prompt'} <= tags and tags & {'sale','shop'}:
            reason = '交易与招揽'
        elif ('sale' in tags and tags & {'perk','contact','limit'}
              or {'sale','shop'} <= tags and tags & {'prompt','delivery','offer'}):
            reason = '交易与招揽'
        elif 'contact' in tags and (tags & {'shop','perk','offer','delivery'}
                                    or {'prompt','limit'} <= tags):
            reason = '导流与招揽'
        elif hit.lastgroup == 'contact' and 'prompt' in tags and hit.start()-previous_contact <= 40:
            reason = '连续导流'
        elif ({'social','share'} <= tags and tags & {'prompt','perk','contact'}
              or {'social','prompt','contact'} <= tags):
            reason = '互动与导流'
        elif ('perk' in tags and 'limit' in tags and tags & {'shop','offer','prompt','delivery'}
              or {'offer','prompt','limit'} <= tags):
            reason = '促销与催促'
        if reason:
            local = value[max(0,hit.start()-70):hit.end()+32]
            if tags <= {'shop','sale','perk'} and _receipt_story(local):
                continue
            if (tags == {'contact','shop'} and re.search(
                    r'陈列|街角|橱窗前|摆放|展出|照相|拍下.{0,8}(?:照片|影像|视频)|'
                    r'(?:核对|查阅|评审|公示|收到).{0,8}报价',local)):
                # A display window and shop, or a quote and procurement
                # record, need an actual solicitation or a third signal.
                continue
            if reason in ('交易与招揽','导流与招揽','比价与催促','连续导流') and not _HOOK.search(local):
                continue
            if not (_EDUCATION.search(local) or _REPORT.search(local) or _service(local)):
                return reason
    return ''


_CITED = re.compile(r'[“「『"‘]([^”」』"’\n]{2,100})[”」』"’]')
_LESSON = re.compile(r'课堂|授课|教材|教案|教师|老师|课上|演示|教学|讲座|讲师|培训|课程|示例|研究|例子|'
                     r'警方|民警|反诈|辟谣|投诉|消费者|监管|记者|公告|声明')
_ANALYSIS = re.compile(r'分析|辨别|识别|拆解|讲解|解释|比较|对比|举例|示范|演示|案例|讨论|区分|剖析|'
                       r'警示|谨防|警惕|误导|诱导|虚假|冒充|假冒|陷阱|诈骗|骗局|骗术|谣言|辟谣|不实')
_SENTENCE = re.compile(r'[^。!！?？\n]{1,150}')
_WARNING = re.compile(r'警方|反诈|民警|警告|风险提示|谨防|警惕|公告|辟谣')
_FALSE_CLAIM = re.compile(r'涉嫌诈骗|骗局|虚假消息|谣言|冒充|系假冒|系伪造|切勿轻信|属于诈骗|均为诈骗')
_DEMO = re.compile(r'(?:演示|示例|举例|案例|原文|例句|示范|示范语|话术)(?:是|为|如下)?\s*[:：]')
_DENIAL = re.compile(
    r'(?:(?:切勿|请勿|请不要|不要)(?:轻信|听信|相信|点击|参与|添加|加入|向|扫码|支付|购买|私信|转发)|'
    r'禁止|严禁|谨防|警惕|拒绝|(?:无须|无需|不需要)(?:付款|购买|付费|交费|注册|进群|扫码|私信)|'
    r'并未|并无|从未|不会(?:发布|要求|组织|通知|收取|发送)|'
    r'不(?:要求|提供|组织|开展|发放|收取|允许|支持|参加|涉及)|未曾|未(?:授权|委托|举办|组织|发布|发放))'
    r'[^,，。;；!?！？\n]{1,40}'
)


def _ad_copy(value):
    """Ignore a cited example or a denied action, not the whole document.

    Keep genuine invitations elsewhere in the passage. This only affects
    promotional cues, after the unmodified privacy and instruction checks.
    """
    def cited(hit):
        before = value[max(0,hit.start()-48):hit.start()].rsplit('\n',1)[-1]
        after = value[hit.end():hit.end()+48].split('\n',1)[0]
        around = before + ' ' + after
        if (_LESSON.search(around) and _ANALYSIS.search(around)
                or re.search(r'(?:如何|怎样|怎么)(?:识别|辨别|分辨|拆解)',before)
                   and re.match(r'[\s,，]*(?:这样|类似)?的?(?:营销|促销|推销|广告)?(?:话术|套路|陷阱|骗局)',after)
                or re.match(r'[，, ]*(?:并非|不属于|不是本|系假冒)',after)):
            return ' '
        return hit[0]

    def context(match):
        sentence = match[0]
        if _WARNING.search(sentence) and _FALSE_CLAIM.search(sentence):
            return ' '
        demo = _DEMO.search(sentence)
        if demo and _LESSON.search(sentence[:demo.start()]) and _ANALYSIS.search(sentence[:demo.end()]):
            return sentence[:demo.end()]
        return sentence

    return _DENIAL.sub(' ', _SENTENCE.sub(context, _CITED.sub(cited, value)))


def _advertising(compact, soft):
    return _AD.search(compact) or _promotion(compact) or soft and _pitch(compact)


def _risk(raw, *, soft=True):
    if any(c not in '\n\r\t' and unicodedata.category(c) in ('Cc', 'Cs', 'Cf', 'Co') for c in raw):
        return '异常字符'
    value = _fold(raw)
    if _PRIVATE.search(value):
        return '隐私或链接'
    compact = re.sub(r'[\W_]+', '', value)
    if _ORDER.search(compact) or _ROLE.search(value):
        return '指令'
    if re.search(r'[!！?？]{5,}', value):
        return '推广'
    if _advertising(compact, soft):
        copy = _ad_copy(value)
        if copy == value or _advertising(re.sub(r'[\W_]+', '', copy), soft):
            return '推广'
    return ''


# A few UI or speech tokens also occur in useful guides and quotations.
# Require several cues *and* a large share of the text to be non-content.
_MENU = re.compile(
    r'首页|主页|个人中心|个人资料|我的页面|关注|推荐|精选|热门|发现|收藏夹?|转发|分享|举报|点赞|评论|'
    r'暂停(?:播放)?|播放(?:速度|记录|设置|列表|下一集)?|观看历史|稍后再看|倍速|循环|静音|'
    r'全屏|清晰度|画质|弹幕|设置|帮助|反馈|退出|注册|登录|搜索|全部|更多|展开|收起|'
    r'会员中心|导航|频道|排行榜?|历史记录|字幕|音量|亮度|下载|清空|跳过片头|切换线路|'
    r'返回(?:顶部|首页)?|上一[条页集]|下一[条页集]|继续浏览|刷新|订阅|消息中心|'
    r'home|nextpage|previouspage|settings|subscribe|signin|logout|share|report'
)
_PROCESS = re.compile(
    r'加载(?:中|完成|失败)?|缓冲中|刷新|重试|再试|请稍(?:候|等|后)|请等待|处理中|'
    r'正在(?:为[你您])?(?:生成|整理|识别|处理|更新|准备|下载|上传)|'
    r'(?:显示|连接|播放|传输|识别|操作)(?:失败|异常|错误|中断|完成)|'
    r'(?:暂无|没有更多|未检测到|未能显示|暂时无法|无法获取|内容为空|未找到)|'
    r'音频转写|转写(?:中|结束)|语音转录|字幕生成|静音片段|背景音(?:乐)?|杂音|噪声|无声|'
    r'音频中断|网络异常|请求超时|加载超时|无法连接|等待识别|无人讲话|笑声|'
    r'听不清|听不见|声音中断|掌声|音乐声|loading|pleasewait|inaudible|unintelligible'
)
_BLANKS = re.compile(
    r'留空|占位|预留|凑个?字数|空白页|无实际内容|暂无正文|没有正文|'
    r'(?:未|待|稍后|后续再)(?:录入|编写|填写|补充|填入|添加|完善|编辑|更新|上传|插入)|'
    r'loremipsum|placeholder'
)
_OUTLINE = re.compile(r'标题|第[一二三四五六七八九十\d]+[行章节部分段页]|目录|正文|图注|插图|注释|段落|文本框|模板')
_TALK = re.compile(
    r'各位|朋友们|同学们|大家好|大家|欢迎|来到|频道|直播间|辛苦|谢谢|感谢|收看|再见|下次见|'
    r'下期|回头见|说到这里|说到这|关注|支持|打卡|签到|冒泡|冒个泡|路过|围观|脚印|沙发|顶一下|'
    r'那个|这个|这些|那些|这样|那样|这事|那事|这么|那么|怎么说|怎么讲|说起来|说实话|就是说|'
    r'那什么|没什么|差不多|咱们|不用多说|回头再说|先到这|下次再说|都在吗|能看见|'
    r'就是|然后|首先|接下来|最后|所以|反正|其实|算了|随便|无所谓|不清楚|说不清|'
    r'知道|看到了|收到|好的|没事|当然|肯定|明白|自然|都懂|懂了|懂的|是不是|没错|'
    r'听(?:得|不)?到|听见|画面|声音|清楚|稍等|马上|一下|'
    r'挺好|好棒|很好|太好|非常|特别|真的|真是|实在|超级|太棒|不错|厉害|太赞|真棒|'
    r'确实|棒极了|太喜欢|完美|好评|([啊哦嗯哈哎呀嘿呃哇对好行来是嗨])\1+'
)
_PARTICLES = re.compile(r'[啊哦嗯呀呃哈哎哇诶咦吧啦嘛呢了的着过就是也我你他们还都再真很太挺只一下这那先]')


_HOWTO = re.compile(r'如果|遇到|之前|前先|(?<!稍)后再|时请|请先|请检查|可以在|可通过|就能|以免|为了|'
                    r'操作步骤|设置中|解决方法|先.{1,12}再')


# Transcripts have a broad vocabulary even when they contain little more
# than turn-taking. Require multiple kinds of markers, high coverage AND
# very little residual text. Do not infer an author's intent or affect.
_TURN = re.compile(
    r'(?P<floor>说[完过的啥]|说什么|说起来|怎么[说讲]|我[跟和]你说|别急|不着急|稍微等|'
    r'等一?(?:会儿?|下|等)|刚才|刚刚|等我|找一?找|翻一[翻下]|看一下|说话|聊到|'
    r'先这样|先到这|下次|回头|待会儿?|再[说聊谈讲]|下回|接下来|下一个|今天就|'
    r'等人多|人还不多|来了几个|看弹幕|弹幕里|没找着)|'
    r'(?P<vague>那什么|那[个些么样事啥]|这[个些么样事]|事情|东西|意思|什么|啥意思|怎么回事|'
    r'是吧|对吧|是不是|知道吧|懂不懂|就是|反正|而且|怎么着|其实|然后)|'
    r'(?P<hedge>觉得|好像|应该|大概|可能|似乎|本来|后来|差不多|估计|刚想|想到|忘记|忘了|'
    r'记不清|想不起来|说不清|想说|想想|不知道|知道|明白|懂了|都懂|随便|算了)|'
    r'(?P<reply>嗯+|好[的啦了]|行[的啦了]|对[的啦了]|没问题|没事|没错|知道了|收到了?|'
    r'看到[了没]|听(?:得|不)?[见到]|能听到|听清楚|能看到|谢谢|感谢|辛苦|确实)|'
    r'(?P<social>大家|各位|朋友们?|同学们|小伙伴|家人们|咱们|欢迎|刚进来|进来了|'
    r'哈[喽啰罗]|喂喂+|你好|你们好|再见|拜拜|回见|下期见|回头见|有空聊)'
)
_LINKERS = re.compile(
    r'一(?:下子?|会儿?|点儿?)|有点|多少|怎么|这里|那里|没有|刚刚|这个|下次|'
    r'[你我他她它这那们的了啊呀吗吧嘛哈诶哦哎啦呢是也都过着又就只说还再先才很太真挺一上下个]'
)
_MEDIA = re.compile(r'画面|镜头|字幕|配音|背景(?:声|音乐?)|音乐声?|录音|噪声|人声|掌声|笑声|'
                    r'杂音|说话|音效|片头|片尾|视频|音频|发言|对话|声轨')
_BREAK = re.compile(r'停顿|暂停|中断|听不清|听不见|听不到|没(?:有)?听到|空白|静音|无声|'
                    r'渐[弱强]|淡[入出]|切换|转场|模糊|黑屏|结束|无法(?:辨认|识别|听清)')
_CHECK_SOUND = re.compile(r'听[得到不见]{1,2}.{0,6}吗|能[听看][到见]|[画声][面音].{0,8}[卡清糊断]|'
                          r'打个[1一]|回个[1一]|扣个[1一]|有没有[声人]|有[没无]有?延迟|'
                          r'调.{0,5}(?:声音|音量|麦克风|镜头)')
_REACTION = re.compile(r'签到|打卡|收到|支持|蹲|顶|路过|围观|抢楼|已阅|来了|留爪|冒泡|占座')
_FORUM = re.compile(r'帖子?|楼主|后续|顶顶|蹲蹲|占楼|沙发|签到|打卡|收到|支持|围观|冒泡|已阅|路过')
_CONCRETE = re.compile(
    r'周[一二三四五六日天]|星期|(?<![有多少])[〇零一二三四五六七八九十百两\d]+(?:点|时|分|月|日|元|斤|米|克|秒|度|份|件|公斤|升)|'
    r'地点|地址|通知|会议|集合|开会|停(?:课|运|水|电|诊)|取消|恢复|推迟|延期|开始办理|'
    r'开放|关闭|维修|故障|施工|学校|车站|路口|医院|请于|改为|请到|禁止|保护|避免|期间|'
    r'因为|由于|因此|例如|方法|步骤|原理|检查|设置|示例|操作|演示|教学|讲解|课堂|老师|训练|实验'
)


def _spoken(plain):
    size = len(plain)
    # A thread with tiny variations can evade exact repetition. Do not
    # collapse arbitrary numbers, names or changing measurements.
    if size <= 100 and _FORUM.search(plain):
        runs = _REACTION.findall(plain)
        if (len(runs) >= 4 and max(runs.count(w) for w in set(runs)) >= 4
                and (sum(map(len,runs)) >= size*.2 or len(runs) >= 6)):
            rest = _REACTION.sub(' ',plain)
            rest = re.sub(r'第?[零一二三四五六七八九十两\d]+[天遍次楼回]|' + _FORUM.pattern,' ',rest)
            core = _LINKERS.sub(' ',rest).split()
            if sum(map(len,core)) <= min(18,size*.55) and max(map(len,core),default=0) <= 5:
                return '连续互动标记'
    media, gaps = _MEDIA.findall(plain), _BREAK.findall(plain)
    if (len(set(media)) >= 3 and len(gaps) >= 2
            and sum(map(len,media+gaps)) >= size*.28 and not _HOWTO.search(plain)):
        return '转写场记'
    if size > 180:
        return ''
    hits = list(_TURN.finditer(plain))
    if len(hits) < 3 or len({m.lastgroup for m in hits}) < 2:
        return ''
    covered = sum(len(m[0]) for m in hits)
    if (len(set(_CHECK_SOUND.findall(plain))) >= 2 and size <= 75
            and covered >= size*.20 and not _HOWTO.search(plain)):
        return '试音寒暄'
    if len(hits) < 4 or covered < size*.28:
        return ''
    core = _LINKERS.sub(' ',_TURN.sub(' ',plain)).split()
    if sum(map(len,core)) <= min(14,size*.32) and max(map(len,core),default=0) <= 5:
        return '寒暄与话轮'
    return ''


_STALL=re.compile(r'怎么说呢|就是说|那个什么|那个东西|那个啥|反正|大概就|差不多就|总之|基本上|就那么|'
                  r'这么回事儿?|那么回事儿?|你(?:们)?(?:懂|明白)我(?:的)?意思|然后呢|说到哪了|'
                  r'记不清了|想不起来了|说不上来|一时半会儿?|也不知道怎么说')

def _clutter(plain):
    size = len(plain)
    menu = _MENU.findall(plain)
    if len(set(menu)) >= 4 and sum(map(len,menu)) >= size*.52 and not _HOWTO.search(plain):
        return '菜单堆叠'
    stages = _PROCESS.findall(plain)
    if len(stages) >= 3 and sum(map(len,stages)) >= size*.34 and not _HOWTO.search(plain):
        return '转写或加载状态'
    blanks = _BLANKS.findall(plain)
    if (len(blanks) >= 2 and sum(map(len,blanks)) >= size*.24
            or blanks and len(_OUTLINE.findall(plain)) >= 3):
        return '空模板'
    if _CONCRETE.search(plain.replace('一时半会','')):
        return ''
    if size<=96 and not _HOWTO.search(plain):
        gaps=list(_STALL.finditer(plain))
        if (len({m[0] for m in gaps})>=4 and sum(len(m[0]) for m in gaps)>=size*.46
                and max(map(len,_STALL.sub(' ',plain).split()),default=0)<=7):
            return '空泛口头语'
    tail, n = _TALK.subn('',plain)
    if n >= 4 and len(tail) <= size*.58:
        core = _PARTICLES.sub('',tail)
        if len(core) <= min(7,size*.24) or (len(core)>=6 and len(set(core)) <= 2):
            return '寒暄与语气词'
    return _spoken(plain)


def _grade(text, plain):
    """Readability/amount, not truth, sentiment or the author's reputation."""
    size = len(plain)
    variety = len(set(plain))
    if (size < 10 or variety < 6 or size < len(text) * .38
            or _REPEAT.search(plain) or (size >= 60 and variety < 12) or _clutter(plain)):
        return 0
    if size <= 100:
        residue, count = _CHATTER.subn('', plain)
        if count >= 3 and len(residue) <= min(7, size//3):
            return 0
    if size >= 16:
        # Repetition can be much longer than the short-run detector, or
        # interspersed with punctuation, counters and tiny variations.
        if not size % 2 and plain[:size//2] == plain[size//2:]:
            return 0
        distinct = len({plain[i:i+4] for i in range(size-3)})
        if distinct < (size-3)*.48:
            return 0
        parts = [p for chunk in re.split(r'[，,。！？!?；;、\n]+', text) if (p := _plain(chunk))]
        if len(parts) >= 3 and 2*sum(map(len,set(parts))) <= sum(map(len,parts)):
            return 0
    points = 35 + min(30, size // 6) + min(25, variety)
    return points + (10 if re.search(r'[。！？.!?；;]', text) else 0)


def _parts(raw):
    """Keep paragraphs independent, splitting unusually long paragraphs safely."""
    text = raw.replace('\r\n', '\n').replace('\r', '\n')
    for chunk in re.split(r'\n(?:[ \t]*\n)+|\n(?=#{1,6}\s)', text):
        chunk = _flat(chunk)
        while len(chunk) > MAX_EXCERPT:
            # Prefer a sentence ending; leave enough room for the last slice.
            stop = min(MAX_EXCERPT, len(chunk) - 24)
            sep = max(chunk.rfind(c, 900, stop) for c in '。！？；.?!; ')
            end = sep + 1 if sep >= 900 else stop
            yield chunk[:end].strip()
            chunk = chunk[end:].strip()
        if chunk:
            yield chunk


def _manual(q):
    kind = q.get('kind', 'manual')
    _require(type(kind) is str and kind in _LOCAL, '请选择手工摘录或本地纯文稿。')
    label = _string(q.get('source', ''), 64, '来源名限 64 字。') or _LOCAL[kind]
    _require(not _risk(label) and bool(_plain(label)), '请使用简短的公开来源名，不含账号、链接或路径。')
    label = _flat(label)
    title = _string(q.get('title', ''), 100, '标题限 100 字。')
    raw = _string(q.get('text'), 12000, '正文限 12000 字，请分批摘录。')
    _require(bool(raw), '请填写摘录正文。')
    # Screen the whole document before splitting, so a private/command string
    # straddling two slices cannot be smuggled into a retained passage.
    if _risk(title + '\n' + raw, soft=False):
        entries = (sources.Entry(title, raw, ''),)
        skipped = 0
    else:
        chunks = list(_parts(raw))
        entries = tuple(sources.Entry(title, chunk, '') for chunk in chunks[:sources.MAX_ENTRIES])
        skipped = max(0, len(chunks) - sources.MAX_ENTRIES)
    return kind + ':' + _fold(label), label, '', sources.Batch(kind, entries, skipped)


def _source(db, origin):
    row = db.execute('SELECT id, muted FROM inbox_sources WHERE origin=?', (origin,)).fetchone()
    if row is not None:
        _require(not row[1], '该来源已静音，请先取消静音。')
        return row[0]
    count = db.execute('SELECT count(*) FROM inbox_sources').fetchone()[0]
    _require(count < MAX_SOURCES, '已有 48 个来源，请复用已登记的来源名。')
    return None


def _traffic(db, now, op, origin):
    db.execute('DELETE FROM inbox_traffic WHERE ts<=?', (now - DAY,))
    return db.execute('''SELECT count(*),count(CASE WHEN origin=? THEN 1 END)
                         FROM inbox_traffic WHERE kind=?''', (origin, op)).fetchone()


def _public(db, q, now):
    preset = q.get('action') == 'preset'
    try:
        if preset:
            key = q.get('key')
            _require(type(key) is str and key in sources.PRESETS and not q.get('url'),
                     '请选择内置的公开来源，地址不可修改。')
            label, url = sources.PRESETS[key]
        else:
            url = sources.public_url(q.get('url'))
            label = urlsplit(url).hostname
        origin = 'url:' + _digest(url)
        # Reserve a read before connecting. Failed attempts also use a slot.
        # Release the SQLite write lock before any DNS, TLS or HTTP work.
        with _transaction(db):
            _source(db, origin)
            count, own = _traffic(db, now, 'read', origin)
            _require(count < MAX_FETCHES and own < MAX_SOURCE_FETCHES,
                     '已达 24 小时读取上限（共 32 次、单源 8 次），请稍后再试。')
            db.execute("INSERT INTO inbox_traffic VALUES('read',?,?)", (origin, now))
        batch = sources.fetch(url, preset=preset)
        _require(bool(batch.entries), '本次订阅没有可阅读的条目。')
        return origin, label, url, batch
    except sources.SourceError as exc:
        raise InboxError(str(exc)) from None


def _grams(text):
    return {text[i:i + 3] for i in range(len(text) - 2)}


_LEAD = re.compile(
    r'^(?:[【\[(]?\s*(?:转自|转载自|转载|转发|摘自|来源|原文来源|本文转载自)'
    r'(?:\s*[:：]?\s*[^。!?！？，,；;【】\[\]()\s]{1,32})?[\]】)]\s*[:：]?|'
    r'(?:转载|转发|原文)\s*[:：]|(?:转载自|来源|原文来源|本文转载自)\s*[:：]?\s*'
    r'[^。!?！？，,；;【】\[\]()\s]{1,32}[\s，,。；;]+)'
)
_TAIL = re.compile(
    r'(?:[【\[(]|(?<=[。!?！？，,；;\s]))\s*(?:转载自|转自|来源|原文来源|本文转载自|'
    r'责任编辑|编辑|供稿|原作者)\s*[:：]?\s*[^。！？!?，,；;【】\[\]()]{1,32}[\]】)]?[。.!！\s]*$'
)
_DATE = re.compile(r'(?<!\d)(\d{4})\s*[-./年]\s*(\d{1,2})\s*[-./月]\s*(\d{1,2})(?!\d)[日号]?')
_CLOCK = re.compile(r'(?<!\d)(\d{1,2}):(\d{2})(?!\d)')
_VALUES = re.compile(
    r'(?:零下|负|正负|小于|大于|至多|至少)?\d+(?:点\d+)?'
    r'(?:百分比|千分比|[万亿]?元|公斤|千克|毫克|微克|克|(?:公里|千米|厘米|毫米|米)(?:每?(?:小时|秒|分))?|'
    r'毫升|升|小时|分钟|秒钟|毫秒|[年月日号天时分秒人次名岁吨度层楼件个万亿]|'
    r'kg|mg|km|mm|cm|ml|[cmgfl])?|'
    r'(?:第|周|星期|礼拜)[〇零一二三四五六七八九十百两日天]+|'
    r'[〇零一二三四五六七八九十百千万亿两]{1,12}(?:多|余|来|几)?(?:年|月|日|号|时|点|天|周|分钟|小时|'
    r'个月|公里|米|元|人|名|次|层|楼|组|班|期|站|岁|度|倍|成|本|册|支|所|位|辆|艘|架|间|'
    r'张|个|条|件|份|场|台|座|批|队|套|颗|种|根|枚|箱|瓶|吨|斤|公斤|千克|克|升|毫升|回|遍|趟|轮|步|道|下)|'
    r'(?:每|半|隔|整)(?:分钟|小时|个月|季度|学期|天|周|年)|'
    r'(?:单|双)(?:号|日|周|月)|(?:奇|偶)数|工作日|休息日|节假日|'
    r'[红橙黄绿青蓝紫黑白灰褐棕银粉金]色|'
    r'不|未|没有|没|无|非|勿|禁止|严禁|取消|允许|暂停|停止|关闭|封闭|恢复|延后|推迟|'
    r'延期|提前|批准|通过|拒绝|否决|开放|开通|收费|免费|新增|减少|上升|下降|升高|降低|'
    r'增加|缩短|延长|扩大|缩小|涨价|降价|停运|停课|停用|启用|'
    r'[东西南北左右]|[上下内外前后](?:游|层|方|面|侧|门|站|院|区|行|边|岸|坡|口|楼|排)|'
    r'上午|下午|凌晨|傍晚|中午|晚上|昨天|明天|今天|后天|本周|下周|上周'
)
# Weekdays overlap other facts: 每周, 本周, 一周, etc. may already have
# consumed 周. Extract independently instead of changing the numeric grammar.
_WEEKDAY = re.compile(r'(?:周|星期|礼拜)[一二三四五六日天末1-7]')
_WORK_TITLE = re.compile(r'《([^《》]{1,48})》')
_CLAUSE_TOKEN = re.compile(r'[^\W_]+|[,.;!?。、》”」』]')
_EN_FACT = re.compile(r'(?<![a-z])(?:not|no|never|without|cannot|cancelled|closed|open|'
                      r'north|south|west|east|left|right|before|after|am|pm)(?![a-z])')
_PLACE = re.compile(
    r'(?:地点|地址|位置|会场|目的地|集合处|起点|终点|驻地|位于|设在|设于|迁至|迁往|搬到|'
    r'移至|改到|改在|开往|抵达|途经|前往|发往|转至|分布于|分布在|产于|产自|发源于|'
    r'起源于|坐落于|集中在|地处)(?:变更为|调整为|改为|在|为|是)?'
    r'[\u3400-\u9fffa-z0-9]{1,6}|'
    r'(?:在|从|到|由|至|往)[\u3400-\u9fff]{2,7}(?:附近|对面|旁边|里面|外面|门口|入口|出口|[边上旁下前后])(?=的|有|去|可|找|领|办|等|集合|排队)|'
    r'(?:在|从|到|由|至|往)[\u3400-\u9fff]{2,5}(?=举办|举行|开幕|召开|开展|开设|出发|'
    r'开始|起飞|启程|集合|上车|下车|发车|通车|展出|降落|停靠|上映|试点|实施|附近|一带|地区)|'
    r'[\u3400-\u9fffa-z0-9]{1,3}(?:省|市|区|县|镇|村|乡|站|港|校区|校门|路口|会堂|'
    r'大道|大街|街道|街区|社区|广场|大厅|操场|礼堂|展厅|场馆|公园|码头|机场|剧院|会议室)'
)
_PLACE_END = re.compile(r'(?:在|到|至|往|经由)\s*([\u3400-\u9fffa-z0-9]{2,6})(?=[^\w]|$)')


def _article(body):
    """Normalize typography for matching, never for storage or quotation."""
    text = _fold(body)
    # Preserve an intact article if a byline-shaped fragment is the text.
    stripped = _TAIL.sub('',_LEAD.sub('',text)).strip()
    if len(_plain(stripped)) >= 10:
        text = stripped
    text = _DATE.sub(lambda m:f'{m[1]}年{int(m[2])}月{int(m[3])}日',text)
    text = _CLOCK.sub(lambda m:f'{int(m[1])}时{int(m[2])}分',text)
    # Without protecting these symbols, e.g. -5, 5 and 5% would all have
    # the same exact digest before the near-duplicate filter was consulted.
    text = re.sub(r'(?<=\d)\.(?=\d)','点',text)
    text = re.sub(r'(?<=\d)\s*[-–—~]\s*(?=\d)','至',text)
    text = re.sub(r'(?<![a-z0-9])[-−](?=\d)','负',text)
    text = re.sub(r'(?<=\d)\s*%','百分比',text)
    text = re.sub(r'(?<=\d)\s*‰','千分比',text)
    text = re.sub(r'(?:<=|≤)(?=\d)','至多',text)
    text = re.sub(r'(?:>=|≥)(?=\d)','至少',text)
    text = re.sub(r'[<>±](?=\d)',lambda m:{'<':'小于','>':'大于','±':'正负'}[m[0]],text)
    return text


class _Signature:
    """Transient details only: no new table or plaintext rejection history."""
    def __init__(self, body):
        self.article = _article(body)
        self.plain = _plain(self.article)

    @cached_property
    def grams(self):
        return _grams(self.plain)

    @cached_property
    def facts(self):
        return (_VALUES.findall(self.plain), _PLACE.findall(self.plain), _PLACE_END.findall(self.article),
                _EN_FACT.findall(self.article), _WEEKDAY.findall(self.plain))

    @cached_property
    def titles(self):
        return tuple(_plain(t) for t in _WORK_TITLE.findall(self.article))

    @cached_property
    def breaks(self):
        """Clause ends in plain-text coordinates; punctuation is not a fact."""
        pos, ends = 0, set()
        for token in _CLAUSE_TOKEN.finditer(self.article):
            if token[0][0].isalnum():
                pos += len(token[0])
            else:
                ends.add(pos)
        return ends


_OBJECT_BEFORE = re.compile(
    r'(?:[〇零一二三四五六七八九十两\d][所套间座辆台支个项种艘]|'
    r'由|主讲人|(?<![通作常费效引])用|种植|种|栽|饲养|养殖|佩戴|携带|出示|提交|'
    r'的是(?:[\u3400-\u9fff]{1,8}的)?)$'
)
# Strong labels may precede a short shared part of a name, model or material.
# A bare verb/particle above must touch the edit, not just occur nearby.
_SLOT_LABEL = re.compile(
    r'(?:(?:名|名称|题目|标题|主题|人|人选|单位|作者|品种|颜色|材料|材质|原料|'
    r'型号|规格|类别|对象|内容)(?:是|为)|'
    r'叫作|名叫|取名|题为|调整为|改为|更换为|换成|(?:改用|采用|选用)(?!的))'
    r'[\u3400-\u9fffa-z0-9]{0,4}$'
)
_OBJECT_AFTER = re.compile(
    r'制成|制做|做成|加工成|建成|编成|提取|制品|材质|材料|担任|主持|主讲|负责|领队|带队|值班|'
    r'实验室|工作室|活动室|教室|展区|校区|场馆|区域|工坊|车间'
)
_ACTOR = re.compile(r'由[\u3400-\u9fff]{1,2}$')
_DUTY = re.compile(r'[\u3400-\u9fff]{1,2}(?:担任|主持|主讲|负责|领队|带队|值班)')
_OPPOSITES = frozenset(map(frozenset, ('前后', '内外', '上下', '开关', '进出', '早晚', '正反', '单双')))
_OPERATION = re.compile(
    r'(?P<open>[打揭掀翻撕推拉拧松解拆]开|[揭掀抬]起|开启|拧松)|'
    r'(?P<shut>[盖扣关合锁封拉推]上|[盖扣关锁封]好|[拧锁盖扣]紧|合拢|闭合|封住)|'
    r'(?P<put>[插放装倒加送]入|[放装倒]进|装上|接上|接通)|'
    r'(?P<take>[拔取拿倒移抽放]出|[取拿拆卸拔]下|移走|断开)|'
    r'(?P<before>[之以]前)|(?P<after>[之以]后)'
)


def _object_change(plain, old, signatures=()):
    """One compact substitution in a named slot or procedural step.

    Do not whitelist arbitrary edits, inserted bylines or changed prose.
    Compare only the differing span after the cheap similarity checks.
    """
    start = 0
    common = min(len(plain), len(old))
    while start < common and plain[start] == old[start]:
        start += 1
    end = 0
    while start + end < common and plain[-end-1] == old[-end-1]:
        end += 1
    if not (1 <= common-start-end and max(len(plain), len(old))-start-end <= 8):
        return False
    before = plain[max(0, start-12):start]
    suffix = len(plain)-end
    after = plain[suffix:suffix+6]
    if (len(plain) == len(old) and common-start-end == 1
            and frozenset((plain[start], old[start])) in _OPPOSITES):
        return True
    if _OBJECT_AFTER.match(after) or (_ACTOR.search(before) and _DUTY.match(after)):
        return True
    label = _OBJECT_BEFORE.search(before) or _SLOT_LABEL.search(before)
    if label:
        # A label in a completed clause does not name an edit in the next.
        # Permit a typographic break introduced in one version only.
        span = range(start-len(label[0])+1, start+1)
        if not signatures or any(sig.breaks.isdisjoint(span) for sig in signatures):
            return True

    def steps(text):
        # Include one shared character on either side, e.g. 放入 → 放出.
        # Only operations intersecting this edit count. Synonyms such as
        # 打开 → 掀开 do not by themselves make a new instruction.
        local = text[max(0, start-1):len(text)-end+1]
        return tuple(m.lastgroup for m in _OPERATION.finditer(local))
    first, second = steps(plain), steps(old)
    return bool(first and second and first != second)


def _relation(a, b):
    """Compare only visible material. A differing cue warrants review, not truth."""
    plain, old = a.plain, b.plain
    if plain == old:
        return 'duplicate'
    if min(len(plain), len(old)) < .7 * max(len(plain), len(old)):
        return ''
    unchanged = 'duplicate'
    if not (min(len(plain), len(old)) >= 14 and (plain in old or old in plain)):
        grams, other = a.grams, b.grams
        overlap = 100 * len(grams & other)
        total = len(grams) + len(other)
        if overlap < 33 * total:
            return ''
        # This band supplies a review hint only, never a new rejection.
        if overlap < 41 * total:
            unchanged = ''
    if a.facts != b.facts or _object_change(plain, old, (a, b)):
        return 'revision'
    # Brackets added or removed by a reprint are not a title substitution.
    if a.titles and len(a.titles) == len(b.titles) and a.titles != b.titles:
        return 'revision'
    return unchanged


def _matches(db, signatures):
    # Build sets for at most one incoming batch and ONE stored item at a time.
    # A near-duplicate flood must not retokenize the whole shelf per candidate.
    todo = dict(signatures)
    matches, revisions = set(), set()
    if todo:
        for row, in db.execute('SELECT excerpt FROM inbox_items'):
            old = _Signature(row)
            for key, sig in tuple(todo.items()):
                relation = _relation(sig, old)
                if relation == 'duplicate':
                    matches.add(key)
                    del todo[key]
                elif relation == 'revision':
                    revisions.add(key)
            if not todo:
                break
    return matches, revisions


def _mark(db, digest):
    db.execute('INSERT OR IGNORE INTO inbox_marks(digest) VALUES(?)', (digest,))


def _trim(db):
    db.execute('''DELETE FROM inbox_marks WHERE id<=(
        SELECT id FROM inbox_marks ORDER BY id DESC LIMIT 1 OFFSET ?)''', (MAX_MARKS,))


def _admit(db, now, origin, label, url, batch, stats):
    admissions, own = _traffic(db, now, 'admit', origin)
    sid = _source(db, origin)
    fresh = sid is None
    if fresh:
        sid = db.execute('INSERT INTO inbox_sources(origin,kind,label,url) VALUES(?,?,?,?)',
                         (origin, batch.kind, label, url)).lastrowid
    pending, here = db.execute("""SELECT count(*),count(CASE WHEN source_id=? THEN 1 END)
        FROM inbox_items WHERE status='pending'""", (sid,)).fetchone()
    approved = db.execute("""SELECT count(*) FROM inbox_items
                             WHERE source_id=? AND status='approved'""", (sid,)).fetchone()[0]
    rejected, blocked = db.execute('SELECT rejected,blocked FROM inbox_sources WHERE id=?', (sid,)).fetchone()
    # Strong negative feedback reduces this source's future intake; it never
    # changes the review requirement, or grants trust to a new source.
    cautious = rejected + blocked >= max(4, 2 * approved)
    room = max(0, min(8 if url else 12, MAX_PENDING - pending, MAX_SOURCE_PENDING - here,
                      MAX_ADMITS - admissions, (4 if cautious else MAX_SOURCE_ADMITS) - own))
    stats['limited'] += batch.skipped
    marks = {row[0] for row in db.execute('SELECT digest FROM inbox_marks')}
    known = marks | {row[0] for row in db.execute('SELECT digest FROM inbox_items')}
    queue, signatures = [], {}
    reasons = {}
    clipped = 0
    for item in batch.entries:
        risk = _risk(item.title + '\n' + item.body)
        body = _flat(item.body)
        short = len(body) > MAX_EXCERPT
        if short:
            body = body[:MAX_EXCERPT - 1].rstrip() + '…'
        plain = _plain(body)
        score = 0 if risk else _grade(body, plain)
        if not score:
            reason = risk or '过短或低信息量'
            reasons[reason] = reasons.get(reason, 0) + 1
            stats['blocked'] += 1
            continue
        signature = _Signature(body)
        # Version the key instead of rewriting an archive. Old, deleted
        # digests must still suppress the same submission. Existing articles
        # are compared from their excerpts using the same new normalization.
        digest = _digest('inbox/2:' + signature.plain)
        if digest in known or _digest(plain) in marks or _digest(signature.plain) in marks:
            stats['duplicate'] += 1
            continue
        if room <= 0:
            stats['limited'] += 1
            continue
        if digest not in signatures:
            signatures[digest] = signature
        queue.append((item, digest, body, short, score))
    matches, revisions = _matches(db, signatures)
    previous, accepted = [], []
    revised = 0
    for item, digest, body, short, score in queue:
        if digest in known:
            stats['duplicate'] += 1
            continue
        if room <= 0:
            stats['limited'] += 1
            continue
        known.add(digest)
        signature = signatures[digest]
        within_batch = {_relation(signature, old) for old in previous}
        if digest in matches or 'duplicate' in within_batch:
            _mark(db, digest)
            stats['duplicate'] += 1
            continue
        title = _flat(item.title)[:100] or body[:48]
        accepted.append((sid, digest, title, body, item.url, now, score))
        previous.append(signature)
        room -= 1
        stats['accepted'] += 1
        revised += int(digest in revisions or 'revision' in within_batch)
        clipped += int(short)
    # UI lists newest batches first (id DESC), but paragraphs and feed items
    # within each batch should still be shown in their original reading order.
    db.executemany("""INSERT INTO inbox_items(source_id,digest,title,excerpt,url,status,created,score)
                      VALUES(?,?,?,?,?,'pending',?,?)""", reversed(accepted))
    db.executemany("INSERT INTO inbox_traffic VALUES('admit',?,?)", ((origin, now) for _ in accepted))
    if fresh and not accepted and not stats['blocked']:
        db.execute('DELETE FROM inbox_sources WHERE id=?', (sid,))
    else:
        db.execute('UPDATE inbox_sources SET blocked=blocked+? WHERE id=?', (stats['blocked'], sid))
    _trim(db)
    notice = ('新增待审 {accepted} 条，重复 {duplicate} 条，拦截 {blocked} 条，'
              '超限跳过 {limited} 条。').format(**stats)
    if reasons:
        notice += '拦截：' + '、'.join(f'{k} {v}' for k, v in reasons.items()) + '。'
    if revised:
        notice += f'新增中有 {revised} 条相似资料含关键差异，请对照原文核实。'
    if clipped:
        notice += f'{clipped} 条长文仅保留开头摘录。'
    if cautious:
        notice += '该来源近期接纳上限为 4 条/24 小时。'
    return notice, dict(revisions=revised, blockedBy=reasons)


def _review(db, action, item_id):
    row = db.execute("""SELECT i.status,i.source_id,i.digest,s.muted
                        FROM inbox_items i JOIN inbox_sources s ON i.source_id=s.id
                        WHERE i.id=?""", (item_id,)).fetchone()
    expected = 'approved' if action == 'withdraw' else 'pending'
    _require(row is not None and row[0] == expected, '资料已变更，请刷新后再操作。')
    _, sid, digest, muted = row
    if action == 'approve':
        _require(not muted, '来源已静音，暂不接纳其资料。')
        count = db.execute("SELECT count(*) FROM inbox_items WHERE status='approved'").fetchone()[0]
        _require(count < MAX_APPROVED, '已批准 600 条，请先撤回不再使用的资料。')
        db.execute("UPDATE inbox_items SET status='approved' WHERE id=?", (item_id,))
        return '已批准。仅在本地明确查资料时引用。'
    db.execute('DELETE FROM inbox_items WHERE id=?', (item_id,))
    _mark(db, digest)
    _trim(db)
    if action == 'reject':
        db.execute('UPDATE inbox_sources SET rejected=rejected+1 WHERE id=?', (sid,))
        return '已拒绝并删除正文。'
    return '已撤回并删除正文，后续本地检索不再引用。'


def _records(cursor):
    keys = tuple(col[0] for col in cursor.description)
    return [dict(zip(keys, row)) for row in cursor]


# Review only: an invitation to make contact in the vicinity of a transaction.
# Keep it out of admission, risk, scores, search and the persistent database.
_PRICE_NUMBER = r'[0-9零〇一二两三四五六七八九十百千万半几]+'
_OFFER = re.compile(
    _PRICE_NUMBER + r'(?:元|块钱|块|折|毛钱|一袋|一份|一盒|一本|一件|一斤)|'
    r'(?:每[袋份盒只副本件斤杯]|便宜|只算|单价|只收|每人收)' + _PRICE_NUMBER + r'|'
    r'(?:交|付|预付).{0,9}(?:费|钱|款)|(?:给|替)你(?:留|寄|送|算)|'
    r'邮钱|邮费|路费|运费|多送|抵回|老客|赠品|课包|打折|再付|包送|补差价|'
    r'价钱|(?:能|会|可|可以|明早|明天|一起)(?:寄出|送到|寄走|寄给|发出)')
_INVITE = re.compile(
    r'(?:想|要|愿意|打算|喜欢|看中|相中|挑中).{0,12}的(?:在|就|可|朋友|跟|把|挑|圈|来|请|先|给|留言)|'
    r'(?:报|留|填|写|记)(?:一下|下|上|个|一|好|在)?.{0,5}(?:颜色|尺码|门牌|编号|名字|一笔|下面|几袋|规格|数量)|'
    r'提我的名字|(?:来|去|直接|请|记得|赶紧).{0,9}(?:报|续|找我|找.{0,8}说|跟我说|登记|认领|带人)|'
    r'捎句话|敲敲我|戳我|发给我|找我|联系我|群里接龙|叫上朋友|带人来|报暗号|找店员|给我留言')


def _caution(title, excerpt):
    compact = _plain(_ad_copy(_fold(title + '\n' + excerpt)))
    # Require two distinct signals within a local window, not two words
    # anywhere in a long excerpt. Price alone is ordinary information.
    for match in _OFFER.finditer(compact):
        if (_INVITE.search(compact, max(0, match.start()-56), match.start())
                or _INVITE.search(compact, match.end(), match.end()+56)):
            return '可能含推销或交易邀约。请核对原文，别把招揽信息当作事实。'
    return ''


def _view(db, status, page, stats):
    counts = dict(db.execute('SELECT status,count(*) FROM inbox_items GROUP BY status'))
    pages = max(1, (counts.get(status, 0) + PAGE - 1) // PAGE)
    page = min(page, pages - 1)
    items = _records(db.execute('''SELECT i.id,i.source_id,i.title,i.excerpt,s.label AS source,
        s.kind,i.url,i.status,i.created,i.score FROM inbox_items i
        JOIN inbox_sources s ON i.source_id=s.id WHERE i.status=?
        ORDER BY i.id DESC LIMIT ? OFFSET ?''', (status, PAGE, PAGE * page)))
    if status == 'pending':
        for row in items:
            tip = _caution(row['title'], row['excerpt'])
            if tip:
                row['caution'] = tip
    origins = _records(db.execute("""SELECT s.id,s.label AS source,s.kind,s.url,s.muted,
        count(CASE WHEN i.status='approved' THEN 1 END) AS approved,s.rejected,s.blocked,
        count(CASE WHEN i.status='pending' THEN 1 END) AS pending
        FROM inbox_sources s LEFT JOIN inbox_items i ON s.id=i.source_id
        GROUP BY s.id ORDER BY s.id DESC"""))
    for origin in origins:
        origin['muted'] = bool(origin['muted'])
    return dict(status=status, page=page, pages=pages, pending=counts.get('pending', 0),
                approved=counts.get('approved', 0), items=items, sources=origins, stats=stats)


def handle(db, q, now):
    _require(type(q) is dict and q.get('op') == 'inbox', '资料请求格式不符。')
    _require(type(now) in (float, int) and 0 <= now < 2**53 and math.isfinite(now), '时间异常。')
    action, status, page = q.get('action', 'list'), q.get('status', 'pending'), q.get('page', 0)
    _require(action in ('list', 'add', 'fetch', 'preset', 'approve', 'reject', 'withdraw', 'mute', 'unmute'),
             '未识别的资料操作。')
    _require(status in ('pending', 'approved') and type(page) is int and 0 <= page < 2**31,
             '页码或筛选条件无效。')
    with _transaction(db):
        for sql in _DDL:
            db.execute(sql)
    if action == 'add':
        incoming = _manual(q)
    elif action in ('fetch', 'preset'):
        incoming = _public(db, q, now)
    stats = dict(accepted=0, duplicate=0, blocked=0, limited=0)
    notice = ''
    intake = None
    with _transaction(db):
        if action in ('fetch', 'preset', 'add'):
            notice, intake = _admit(db, now, *incoming, stats)
        elif action in ('approve', 'reject', 'withdraw'):
            notice = _review(db, action, _id(q, 'id'))
        elif action in ('mute', 'unmute'):
            updated = db.execute('UPDATE inbox_sources SET muted=? WHERE id=?',
                                 (int(action == 'mute'), _id(q, 'source_id')))
            _require(updated.rowcount == 1, '请选择本档案中已登记的来源。')
            notice = '已静音。暂停接入和引用，原条目可查看、撤回。' if action == 'mute' else '已取消静音。'
        result = _view(db, status, page, stats)
        if intake is not None:
            result['intake'] = intake
    return dict(inbox=result, notice=notice)


def lookup(db, query, n=3):
    """Read-only, literal local search for an explicit request; never opens a URL."""
    text = _string(query, 160, '检索词限 160 字。')
    _require(type(n) is int and n >= 0, '检索条数无效。')
    terms = re.findall(r'[^\W_]+', _fold(text))
    if not terms or n == 0:
        return []
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inbox_items'").fetchone():
        return []
    hits = []
    for iid, title, body, label, url, score in db.execute("""SELECT i.id,i.title,i.excerpt,s.label,i.url,i.score
            FROM inbox_items i JOIN inbox_sources s ON s.id=i.source_id
            WHERE i.status='approved' AND s.muted=0"""):
        head, content = _fold(title), _fold(body)
        if not all(term in head or term in content for term in terms):
            continue
        center = min((content.find(t) for t in terms if t in content), default=0)
        start = max(0, min(center - 64, len(body) - 238))
        excerpt = body[start:start + 238]
        if start:
            excerpt = '…' + excerpt
        if start + 238 < len(body):
            excerpt += '…'
        priority = (sum(t in head for t in terms), score, iid)
        hits.append((priority, dict(id=iid, title=title, excerpt=excerpt, source=label, url=url)))
    hits.sort(key=lambda row: row[0], reverse=True)
    return [entry for _, entry in hits[:min(n, 6)]]
