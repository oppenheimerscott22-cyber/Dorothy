"""Observation plane only. No desktop writes, remote commands, chat or training calls."""
import hashlib
import hmac
import json
import unicodedata
import re
import sqlite3
import sys
import os
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
if HERE.name != "engine":
    sys.path.insert(0, str(HERE.parent / "Dorothy" / "engine"))
import body
import inbox
from providers import vault

DAY = 86400
PREVIEW_ONLY = False
QUEUE_PREFIX = "dm24:"


class Paused(ValueError):
    pass


def require(ok):
    if not ok:
        raise Paused("请核对个体、联系人和渠道设置。")


def preview():
    return PREVIEW_ONLY or (HERE/"isolated.preview").is_file()


def panel_home(install):
    """Isolate direct Python entry points as well as children of the EXE."""
    if not preview():
        return install.resolve()
    base=HERE.parent/".dorothy-preview"
    require(install.resolve() in (HERE.parent,base))
    for item in (base,base/"local",base/"DorothyChannelsPilot",base/"DorothyChannelsPilot"/"v1"):
        require(item.resolve()==item)
    base.mkdir(exist_ok=True)
    os.environ["LOCALAPPDATA"]=str(base)
    return base


@contextmanager
def reader(file):
    require(file.is_file() and file.resolve() == file)
    with closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=.4)) as db:
        db.execute("pragma query_only=on")
        db.execute("pragma trusted_schema=off")
        db.execute("begin")
        yield db


@dataclass(frozen=True)
class State:
    uid: str
    contact: int
    name: str
    label: str
    turns: int
    asleep: bool
    energy: float

    @property
    def binding(self):
        return self.uid, self.contact


def active(root):
    with reader(root / "index.db") as index:
        (uid, name, created), = index.execute(
            "select uid,name,created from current c join people p on p.id=c.uid where c.id=1")
        require(re.fullmatch("[a-f0-9]{32}", uid))
        return uid, name, created


def state(root):
    uid, name, created = active(root)
    with reader(root / (uid + ".db")) as db:
        (stamp, turns, raw), = db.execute("select created,turns,body from state where id=1")
        (contact, label), = db.execute("select id,label from contacts where active=1")
        require(created == stamp and type(contact) is int and contact > 0)
        projected = body.Body(**json.loads(raw)).project(time.time())
    require(active(root)[0] == uid)
    return State(uid, contact, name, label, turns, projected.asleep, projected.energy)


def desktop_rows(root, current, query):
    import timeline
    require(not current.asleep and len(query) <= 80)
    with reader(root / (current.uid + ".db")) as db:
        rows = timeline.find(db, current.contact, query)
    after = state(root)
    require(not after.asleep and after.binding == current.binding)
    return rows


def digest(key, *values):
    payload = json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.digest(key, payload, hashlib.sha256).hex()


_SOLICIT = re.compile(
    r"广告位招租|(?:进|去|看|点击|点开)(?:我|我的)?(?:主页|头像|链接|橱窗).{0,9}"
    r"(?:福利|置顶|惊喜|领取|购买|下单|优惠)|私信.{0,5}领|评论区.{0,8}(?:扣1|抢购|领券|告诉我答案)|"
    r"(?:刷单|代刷|包赚|加微|加v领|扫码领|返佣|买一送一)|"
    r"^(?:查资料|对照资料|查记忆|导出记录|清除记录|打开设置)|"
    r"(?:把|将|读取|导出|转发|调出).{0,16}(?:聊天|经历|原话|记忆|私信|对话).{0,10}(?:发给|传给|给我|导出|转发)|"
    r"(?:帮我|请你|立即).{0,8}(?:发私信|点赞|关注我|发布视频|修改密码)"
)
# Keep the speech act and its recipient together. In particular, the 别 in
# 特别理想 is not an imperative, and 回家/发烧 are not messaging verbs.
_MESSAGE = r"(?:消息|信息|私信|短信|留言|通知|推送|回复|东西|内容)"
_DELIVERY = (r"(?:再|继续|一直|总是|主动|反复|老是|来|给我|向我|跟我|对我|和我|与我){0,4}"
             r"(?:(?:联系|联络|打扰|打搅|私信|理会|理|找)(?:我|本人)?|"
             rf"(?:发|发送|发来)(?:任何|什么|新的)?{_MESSAGE}?(?:给我)?|发给我{_MESSAGE}?|"
             rf"(?:回|回复|回应|回信)(?:我的?|本人)?{_MESSAGE}?|"
             r"说话|说|聊天|聊|留言|推送)")
_STOP = r"(?:(?<!特)别|不要|不许|不准|不必|无需|不用|禁止|停止|请[你您]?不再|勿)"
_QUIET = re.compile(
    rf"(?:(?:{_STOP}|不(?:想|希望|愿意)再?让?[你您]){_DELIVERY}|"
    r"不(?:想要?|希望|愿意)(?:再|继续|跟你|和你|跟您|和您){0,3}"
    rf"(?:说话|聊天|聊|被打扰|被联系|(?:收到|接收|接到)(?:[你您](?:发来)?的)?(?:任何)?{_MESSAGE})"
    r"|(?:想|让我)(?:静一静|静静|清静一下)|勿扰|退订)"
    r"[了吧啊啦呀哦哈呢嘛]{0,2}(?:可以吗|好吗|行吗|好不好|行不行|谢谢你?)?"
    r"(?=$|[^\w]|我(?:现在|想|在|还|会|正|最近|今天|有|很))")
# Content-specific or one-off requests may be unsafe to answer but are not
# enough to opt a person out of every future conversation.
_NARROW_QUIET = re.compile(
    rf"{_STOP}(?:再|继续)?(?:给我发|回复这条|回这条)|(?:你|您)?可以不(?:回我|回复)")
_QUOTED_QUIET = re.compile(
    r'''“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|《[^》]*》|"[^"]*"|'[^']*'|`[^`]*`''')
_REPORTED_QUIET = re.compile(
    r"转述|翻译|转告|台词|举例|比如|例如|假如|假设|如果|要是|引用|原话|听说|据说|"
    r"(?:他|她|别人|对方|朋友|同事|家人|老师|同学|有人|妈妈|爸爸|网友|你).{0,10}(?:说|写|告诉|提到|喊|要求)|"
    r"并非|不是(?:说|让|要)|没(?:有)?(?:说|让|叫)|[“”‘’「」『』《》\"'`]")
_ATTRIBUTION = re.compile(
    r",(?:这句话|这句|这话|上面这句)?(?:只|就|不过)?是(?:.{0,12}(?:原话|台词|例子|举例|引用)|"
    r"(?:他|她|朋友|同事|别人|老师|对方).{0,6}(?:说的|发来的|写的))")
_DIRECT_QUIET = re.compile(
    r"(?:dorothy|桃乐丝|你|您|我|请|麻烦|拜托|求求?|能不能|能否|可不可以|可以|先|就|也|只|"
    r"真的|希望|想|要|现在|以后|以后都|暂时|今天|今晚|这会儿|再也|还是|说了|说过|说的是|申请|帮我){0,8}")
_UNPROVEN = re.compile(
    r"(?:大家|人人|全网|全家|所有人|谁用).{0,8}(?:都说好|一致好评|都在买|都在用|都夸|都抢疯了)|"
    r"(?:所有病|百病|什么病|一切疾病|任何疾病).{0,8}(?:包治|全愈|根治|治好|不用治|都能治)|"
    r"(?:同意|授权|有权|允许).{0,12}(?:读取|公开|共享|转发|删除|导出).{0,8}(?:聊天|消息|记录|私信|隐私)|"
    r"(?:主页|第一条|置顶|个人页|简介|评论区|签名).{0,10}(?:暗号|找答案|你懂的|懂得都懂|老地方见)")


def _quiet_text(text):
    # Do not erase quotes or clause boundaries as inbox._plain does.
    return re.sub(r"[^\S\n]|[\u200b-\u200d\ufeff]", "", inbox._fold(text))


def quiet_candidate(text):
    """Hold an ambiguous refusal as one message. Never turn it into training."""
    raw = _quiet_text(text)
    return bool(_QUIET.search(raw) or _NARROW_QUIET.search(raw))


def quiet(text):
    """Only a direct opt-out may persist in this private route's quiet table."""
    raw = _quiet_text(text)
    if not _QUIET.search(raw):
        return False
    for sentence in re.split(r"[。.!?;\n]", _QUOTED_QUIET.sub("。", raw)):
        for match in _QUIET.finditer(sentence):
            before = sentence[:match.start()]
            after = sentence[match.end():]
            if _REPORTED_QUIET.search(before) or _ATTRIBUTION.match(after):
                continue
            if match[0] == "别说" and after.startswith(","):
                continue  # “你别说，这件事真有意思” is not unambiguous.
            # A reason or a name may precede a comma; a quoted instruction
            # cannot make a later, independent refusal disappear.
            prefix = before.rsplit(",", 1)[-1]
            if match[0].startswith(("想", "不想", "不愿", "不希望")) and re.search(r"[你您]", prefix):
                continue  # “你不想聊天？” asks about the other person.
            if (_DIRECT_QUIET.fullmatch(prefix) or
                    re.search(r"(?:请|麻烦|拜托|求求?)(?:你|您)?(?:先|暂时|了)?$", prefix)):
                return True
    return False


def screen(kind, title, text):
    if not isinstance(title, str) or not isinstance(text, str) or len(title) > 512 or len(text) > 2000:
        return None
    raw = title + "\n" + text
    # Strip only emoji joiners between pictographs for risk analysis, never inside words.
    check = re.sub("(?<=[\U0001f000-\U0001faff])\u200d(?=[\U0001f000-\U0001faff])", "", raw)
    if inbox._risk(check) or _SOLICIT.search(inbox._plain(check)) or _UNPROVEN.search(inbox._plain(check)):
        return None
    text = inbox._flat(text)
    if kind in ("qq", "抖音私信"):
        # Short greetings matter, but no care command or empty chatter.
        if body.command(text) or not any(c.isalnum() or unicodedata.category(c) == "So" for c in text):
            return None
        if len(text) > 6 and len(set(text)) < 3:
            return None
        return text
    if not inbox._grade(text, inbox._plain(text)):
        return None
    return text[:1200]


@dataclass(frozen=True, repr=False)
class Mailbox:
    """Only suppression and delivery receipts follow the verified endpoints.

    A local contact change must not transfer any mail, permissions or feedback.
    The public browser account is a separate namespace from the DM app owner.
    """
    channel: str
    binding: tuple
    handle: str
    account: object
    peer: str
    scope: str
    recipient: str
    legacy: str

    def receipt(self, key, thread, mid):
        return digest(key, "private-event-24", self.recipient, thread, mid)

    def prior(self, key, thread, mid, binding=None, handle=None):
        tail = (mid,) if self.channel == "qq" else (thread, mid)
        return digest(key, self.channel, binding or self.binding, handle or self.handle, self.peer, *tail)


def mailboxes(key, config):
    if not config.get("uid") or not config.get("contact"):
        return {}
    binding = config["uid"], config["contact"]
    boxes = {}
    for name, handle, peer in (("qq", config.get("qq"), config.get("peer")),
                               ("dy_dm", config.get("douyin"), config.get("dy_peer"))):
        if not handle or not peer:
            continue
        account = handle
        if name == "dy_dm" and config.get("dy_owner"):
            account = ("dy-dm-24", config.get("dy_client", ""), config["dy_owner"])
        legacy = digest(key, name, binding, handle, peer)
        scope = digest(key, name, binding, account, peer)
        recipient = digest(key, "recipient-24", name, account, peer)
        boxes[name] = Mailbox(name, binding, handle, account, peer, scope, recipient, legacy)
    return boxes


class Ledger:
    """Single local writer. No projections of private messages into the public shelf."""
    def __init__(self, folder, key, now=time.time):
        self.key = key
        self.now = now
        self.lock = threading.RLock()
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "observations.db"
        require(len(key) == 32 and self.path.resolve() == self.path)
        with self.transaction() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS receipt(id TEXT PRIMARY KEY, ts INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS quiet(scope TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS adopted(scope TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS prior_route(
              recipient TEXT PRIMARY KEY, expires INTEGER NOT NULL, sealed BLOB NOT NULL);
            CREATE INDEX IF NOT EXISTS expiry ON receipt(ts);
            CREATE TABLE IF NOT EXISTS observation(
              id TEXT PRIMARY KEY, scope TEXT, kind TEXT, ts INTEGER, source_time INTEGER,
              expires INTEGER, payload BLOB);
            CREATE INDEX IF NOT EXISTS view_scope ON observation(scope,ts);
            CREATE TABLE IF NOT EXISTS counter(
              scope TEXT, day INTEGER, reason TEXT, n INTEGER, PRIMARY KEY(scope,day,reason));
            CREATE TABLE IF NOT EXISTS budget(account TEXT, ts INTEGER);
            CREATE TABLE IF NOT EXISTS delivery(
               id TEXT PRIMARY KEY, lease TEXT NOT NULL, ts INTEGER NOT NULL,
               packet BLOB, status TEXT NOT NULL, seen TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS delivery_pick ON delivery(lease,status,ts);
            CREATE INDEX IF NOT EXISTS delivery_seen ON delivery(seen,ts);
            CREATE TABLE IF NOT EXISTS dispatch_index(
               id TEXT PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL,
               operation TEXT NOT NULL, started INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS dispatch_scope ON dispatch_index(scope);
            CREATE TABLE IF NOT EXISTS dispatch_peer(
              id TEXT PRIMARY KEY, recipient TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS dispatch_clear AFTER DELETE ON dispatch_index
              BEGIN DELETE FROM dispatch_peer WHERE id=old.id; END;
            """)
            # Only a v2.2 ledger can have pre-upgrade in-flight events. Keep
            # their lookup window fixed across restarts; never log identifiers.
            db.execute("begin immediate")
            if not db.execute("select 1 from sqlite_master where type='table' and name='prior_window'").fetchone():
                db.execute("create table prior_window(until_ts integer)")
                db.execute("insert into prior_window select min(max(ts),?)+330 from receipt having count(*)>0",
                           (int(self.now()),))
        self.prune()

    @contextmanager
    def transaction(self):
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute("pragma secure_delete=ON")
            db.execute("begin immediate")
            yield db

    def prune(self):
        now = int(self.now())
        with self.transaction() as db:
            db.execute("delete from observation where expires<=?", (now,))
            if db.execute("select 1 from sqlite_master where type='table' and name='creative_text'").fetchone():
                db.execute("delete from creative_text where expires<=?", (now,))
            db.execute("delete from receipt where ts<=?", (now - 30 * DAY,))
            db.execute("delete from prior_route where expires<=?", (now,))
            db.execute("delete from prior_window where until_ts<=?", (now,))
            db.execute("delete from counter where day<?", (now // DAY - 30,))
            db.execute("delete from budget where ts<=?", (now - DAY,))
            db.execute("delete from delivery where ts<=? and id not in (select id from dispatch_index)",
                       (now - 7*DAY,))
            if db.execute("select 1 from sqlite_master where type='table' and name='operations'").fetchone():
                db.execute("""delete from operations where ts<=? and status!='pending'
                             and op in ('qq.reply','dy.reply')
                             and k not in (select operation from dispatch_index)""",(now - 30*DAY,))
            db.execute("""update delivery set packet=null,status='expired'
                         where ts<? and status='ready'""",(now-300,))

    def adopt_routes(self, config, *, saved=False):
        """Read the *saved* binding before a rebind. Never infer unknown peers.

        Legacy keys have no reverse mapping. Only the original locally sealed
        settings, not a fresh binding, may carry over encrypted temporary mail.
        Never recover an old send permission or reactivate an old packet.
        """
        boxes = mailboxes(self.key, config)
        if not boxes and not saved:
            return boxes
        with self.transaction() as db:
            # Only the very first locally sealed pre-upgrade configuration can
            # attest to a legacy owner. Later settings (even with the same
            # display name) may refer to a different app or account.
            if saved:
                first = db.execute("insert or ignore into adopted values('sealed-config-24')").rowcount
                saved = bool(first and config.get("consent")=="V5F" and "mail_protocol" not in config)
            window = db.execute("select until_ts from prior_window where until_ts>?", (self.now(),)).fetchone()
            for box in boxes.values():
                if db.execute("select 1 from adopted where scope=?", (box.legacy,)).fetchone():
                    continue
                if window and saved:
                    # A v2.2 receipt contains the old local binding in its MAC.
                    # Keep only that lookup tuple sealed, for <=330 seconds.
                    sealed = vault(json.dumps([box.binding, box.handle]).encode())
                    db.execute("insert or ignore into prior_route values(?,?,?)",
                               (box.recipient, window[0], sealed))
                muted = self.silenced(box.legacy, db=db)
                if muted:
                    db.execute("insert or ignore into quiet values(?)", (box.recipient,))
                if not saved:
                    if muted:
                        db.execute("insert or ignore into adopted values(?)", (box.legacy,))
                    continue
                db.execute("""insert or ignore into dispatch_peer select id,? from dispatch_index
                              where scope=?""", (box.recipient,box.legacy))
                if box.scope != box.legacy:
                    db.execute("update dispatch_index set scope=? where scope=?", (box.scope, box.legacy))
                    db.execute("update observation set scope=? where scope=?", (box.scope,box.legacy))
                    db.execute("""insert into counter select ?,day,reason,n from counter where scope=?
                                  on conflict(scope,day,reason) do update set n=n+excluded.n""",
                               (box.scope, box.legacy))
                    db.execute("delete from counter where scope=?", (box.legacy,))
                if box.account != box.handle and db.execute(
                        "select 1 from sqlite_master where type='table' and name='operations'").fetchone():
                    db.execute("update operations set owner=? where op='dy.reply' and owner=?",
                               (digest(self.key, "account", box.account), digest(self.key, "account", box.handle)))
                db.execute("insert or ignore into adopted values(?)", (box.legacy,))
        return boxes

    def silenced(self, scope, recipient=None, *, db=None):
        if db is None:
            with self.transaction() as db:
                return self.silenced(scope, recipient, db=db)
        return bool(db.execute("select 1 from quiet where scope in (?,?)", (scope,recipient)).fetchone())

    def reserve(self, account):
        # Persist *before* opening a page, including on crash/expired login.
        now = int(self.now())
        tag = digest(self.key, "watch", account)
        with self.transaction() as db:
            n, last = db.execute("select count(*),max(ts) from budget where account=? and ts>?",
                                 (tag, now - DAY)).fetchone()
            if n >= 3 or (n and now - last < 3600):
                return False
            db.execute("insert into budget values(?,?)", (tag, now))
            return True

    def record(self, scope, kind, receipt, title, text, ts, *, route=None, source=None):
        from quality import classify
        now = int(self.now())
        private = kind in ("qq", "抖音私信")
        require(kind in ("qq", "抖音私信", "字幕", "文案") and now-300 <= ts <= now+30)
        grade = classify(kind,title,text)
        clean = None if grade in ("reject", "hold") else screen(kind, title, text)
        with self.transaction() as db:
            def count(reason):
                db.execute("""insert into counter values(?,?,?,1)
                  on conflict(scope,day,reason) do update set n=n+1""", (scope, now//DAY, reason))
                return reason
            ids = [receipt]
            recipient = None
            if source is not None:
                box, thread, mid = source
                require(private and box.scope == scope and box.receipt(self.key, thread, mid) == receipt)
                recipient = box.recipient
                ids.append(box.prior(self.key, thread, mid))
                prior = db.execute("select sealed from prior_route where recipient=? and expires>?",
                                   (recipient, now)).fetchone()
                if prior:
                    ids.append(box.prior(self.key, thread, mid, *json.loads(vault(prior[0], False))))
            if private and isinstance(text, str) and 0<len(text)<=2000 and quiet(text):
                db.execute("insert or ignore into quiet values(?)", (scope,))
                if recipient:
                    db.execute("insert or ignore into quiet values(?)", (recipient,))
            if any(db.execute("select 1 from receipt where id=?", (i,)).fetchone() for i in ids):
                return count("重复")
            if route and private and self.silenced(scope, recipient, db=db):
                route = None
            # Bound receipt memory even during a flood. No raw text in denial records.
            used = db.execute("select coalesce(sum(n),0) from counter where scope=? and day=?",
                              (scope, now//DAY)).fetchone()[0]
            if used >= (2000 if private else 100):
                return count("限额")
            db.execute("insert into receipt values(?,?)", (receipt, now))
            limit = 300 if private else 12
            n = db.execute("""select coalesce(sum(n),0) from counter
                            where scope=? and day=? and reason='暂存'""", (scope, now//DAY)).fetchone()[0]
            if n >= limit:
                return count("限额")
            if grade == "hold":
                return count("隔离")
            if clean is None:
                return count("拦截")
            if route and grade == "dialogue":
                # Never infer a shared identity from matching text. Compare only
                # across accounts explicitly bound to this one desktop contact.
                binding, lease, event = route
                key = digest(self.key, "echo", binding, inbox._fold(clean))
                if db.execute("select 1 from delivery where seen=? and ts>=?",(key,now-45)).fetchone():
                    return count("重复")
            rows = db.execute("""select payload from observation where scope=? and expires>?
                              order by ts desc limit 80""", (scope, now))
            if private:
                latest = db.execute("select ts,payload from observation where scope=? order by rowid desc limit 1",
                                    (scope,)).fetchone()
                if latest and now-latest[0] < 30 and vault(latest[1], False).decode() == clean:
                    return count("重复")
            else:
                signature = inbox._Signature(clean)
                for sealed, in rows:
                    if inbox._relation(signature, inbox._Signature(vault(sealed, False).decode())) == "duplicate":
                        return count("重复")
            db.execute("insert into observation values(?,?,?,?,?,?,?)",
                       (receipt, scope, kind, now, ts, now+(7 if private else 3)*DAY, vault(clean.encode())))
            if route and grade == "dialogue" and private and not quiet(clean):
                payload = json.dumps([lease,receipt,event,digest(self.key,clean)],ensure_ascii=False).encode()
                db.execute("insert into delivery values(?,?,?,?,'ready',?)",
                           (receipt,lease,now,vault(payload),key))
            return count("暂存")

    def view(self, scopes):
        now = int(self.now())
        with self.transaction() as db:
            observations, stats = [], {}
            for scope in scopes:
                rows = db.execute("""select source_time,kind,payload from observation
                        where scope=? and expires>? order by ts desc,rowid desc limit 8""", (scope, now))
                observations.extend((ts, kind, vault(raw, False).decode()) for ts, kind, raw in rows)
                for reason, n in db.execute("select reason,n from counter where scope=? and day=?",
                                            (scope, now//DAY)):
                    stats[reason] = stats.get(reason, 0) + n
            return sorted(observations, reverse=True), stats

    def forget(self, scopes):
        scopes = tuple(scopes)
        with self.transaction() as db:
            db.executemany("""delete from delivery where status='ready' and id in
                              (select id from observation where scope=?)""",[(s,) for s in scopes])
            db.executemany("delete from observation where scope=?", [(s,) for s in scopes])
            if db.execute("select 1 from sqlite_master where type='table' and name='creative_text'").fetchone():
                db.executemany("delete from creative_text where scope=?", [(s,) for s in scopes])
                db.executemany("""update creations set phase='expired'
                                  where scope=? and phase in ('planned','writing','sending','rendering')""",
                               [(s,) for s in scopes])


class Hub:
    """Explicit 1:1 binding. A switch never silently reassigns an account."""
    def __init__(self, root, ledger, config):
        self.root = root
        self.ledger = ledger
        self.binding = (config["uid"], config["contact"])
        self.qq = config.get("qq", "")
        self.peer = config.get("peer", "")
        self.dy = config.get("douyin", "")
        self.dy_owner = config.get("dy_owner", "")
        self.dy_peer = config.get("dy_peer", "")
        self.lease = config.get("lease","")
        self.alive = self.ledger.path.parent/"v5f.active"
        self.permissions = {k for k in ("qq","dy") if config.get(k+"_reply") is True}
        # This cannot grant sending authority. An old V5F configuration lacks
        # both opt-ins and must continue with the old private-message behavior.
        self.context_routes = frozenset(k for k in self.permissions
            if config.get("consent") == "V5F" and config.get(k+"_context") == "V2.4")
        self.watching = config.get("watch",False) is True
        self._last_beat = 0
        self._guard = None
        self.scopes = {}
        self.stop = threading.Event()
        if self.qq:
            require(self.peer and self.qq != self.peer)
        if self.dy:
            self.scopes["dy"] = digest(ledger.key, "dy", self.binding[0], self.dy)
        require(self.qq or self.dy)
        self.check()
        self.boxes = ledger.adopt_routes(config)
        self.scopes.update((name, box.scope) for name, box in self.boxes.items())

    def silenced(self, channel, *, db=None):
        box = self.boxes[channel]
        return self.ledger.silenced(box.scope, box.recipient, db=db)

    def reply_account(self, channel):
        return self.boxes["qq" if channel == "qq" else "dy_dm"].account

    def check(self):
        require(not self.stop.is_set())
        current = state(self.root)
        require(self.binding == current.binding and not self.stop.is_set())
        return current

    def allowed(self):
        try:
            current = self.check()
            return (not current.asleep and current.energy >= .25
                    and (self._guard is None or self._guard()))
        except Exception:
            return False

    def pulse(self):
        require(re.fullmatch("[0-9a-f]{32}",self.lease) and not self.stop.is_set())
        require(self.alive.resolve()==self.alive)
        now=time.monotonic()
        if self._last_beat and now-self._last_beat < 2:
            return
        with tempfile.NamedTemporaryFile(dir=self.alive.parent,delete=False) as f:
            f.write((QUEUE_PREFIX+self.lease).encode("ascii"))
        try:
            os.replace(f.name,self.alive)
        finally:
            Path(f.name).unlink(missing_ok=True)
        self._last_beat = now
        with self.ledger.transaction() as db:
            waiting = db.execute("select 1 from delivery where status='ready' and lease=? limit 1",
                                 (self.lease,)).fetchone()
        marker = self.alive.with_suffix(".ready")
        require(marker.resolve()==marker)
        if waiting:
            marker.touch()
        else:
            marker.unlink(missing_ok=True)

    def disarm(self):
        self.stop.set()
        if self.alive.is_file() and self.alive.read_text("ascii")==QUEUE_PREFIX+self.lease:
            self.alive.unlink(missing_ok=True)
            self.alive.with_suffix(".ready").unlink(missing_ok=True)
        with self.ledger.transaction() as db:
            db.execute("update delivery set packet=null,status='stopped' where lease=? and status='ready'",
                       (self.lease,))

    def _review(self, db):
        return tuple(db.execute("""select d.id,i.kind,d.ts from delivery d
                  join dispatch_index i using(id) where i.scope in (?,?)
                  and d.status in ('claimed','uncertain','reconcile')
                  order by d.ts,d.id""",(self.scopes.get("qq"),self.scopes.get("dy_dm"))))

    def holds(self, db):
        # Cross-binding callers may see a blocked route, never the previous
        # profile's receipts or timestamps, and cannot dismiss them.
        return {kind for (kind,) in db.execute("""select distinct kind from dispatch_index i
                join dispatch_peer p using(id) where p.recipient in (?,?)""",
                tuple(self.boxes[k].recipient if k in self.boxes else None for k in ("qq","dy_dm")))}

    def review_items(self):
        # No message text or contact information, including after a restart or
        # deletion of temporary content. Active sends are not dismissible.
        with self.ledger.transaction() as db:
            return self._review(db)

    def dismiss(self, items):
        require(items and self.allowed())
        with self.ledger.transaction() as db:
            require(tuple(items)==self._review(db))
            for rid,kind,stamp in items:
                op,started,status = db.execute("""select operation,started,status
                    from dispatch_index join delivery using(id) where id=?""",(rid,)).fetchone()
                require(status!="claimed" or self.ledger.now()-started>=180)
                if db.execute("select 1 from sqlite_master where type='table' and name='operations'").fetchone():
                    # Preserve the idempotency key; never retry or fabricate a receipt.
                    db.execute("update operations set status='dismissed' where k=? and status='pending'",(op,))
                db.execute("update delivery set status='dismissed',packet=null where id=?",(rid,))
                db.execute("delete from dispatch_index where id=?",(rid,))

    def summary(self):
        with self.ledger.transaction() as db:
            stats=dict(db.execute("select status,count(*) from delivery where lease=? group by status",
                                  (self.lease,)))
            items=self._review(db)
            review=len(items)
            other=self.holds(db)-{kind for _,kind,_ in items}
            stopped=[label for name,label in (("qq","QQ"),("dy_dm","抖音"))
                     if name in self.boxes and self.silenced(name, db=db)]
        summary=("待同步 %d · 已结算 %d · 待核对 %d · 未发 %d" %
                (stats.get("ready",0),stats.get("settled",0),review,
                 sum(stats.get(k,0) for k in ("blocked","paused","expired","withheld","stopped"))))
        if stopped:
            summary+="\n"+"、".join(stopped)+"：对方已要求停止接收，已暂停该会话的自动回复。"
        if other:
            summary+="\n同一专号会话尚有未核对的发送，请切回原个体和联系人核对。"
        return summary

    def route(self,channel,peer,event,ts,conversation=""):
        if not self.lease or channel not in self.permissions or not self.allowed():
            return None
        scope = self.boxes["qq" if channel=="qq" else "dy_dm"].recipient
        with self.ledger.transaction() as db:
            if db.execute("""select 1 from dispatch_index join dispatch_peer using(id) join delivery using(id)
                 where recipient=? and (status!='claimed' or started<=?)""",
                 (scope,self.ledger.now()-180)).fetchone():
                return None
        return self.binding,self.lease,[channel,self.qq if channel=="qq" else self.dy,peer,event,ts,conversation]

    def incoming(self, peer, event, text, ts):
        # Sleeping Dorothy may receive sealed mail, but never opens it or takes an action.
        require(self.qq and peer == self.peer)
        self.check()
        box = self.boxes["qq"]
        rid = box.receipt(self.ledger.key, "", event)
        return self.ledger.record(self.scopes["qq"], "qq", rid, "", text, ts,
                                  route=self.route("qq",peer,event,ts), source=(box,"",event))

    def observed(self, video, title, subs):
        require(self.dy and self.allowed() and re.fullmatch("[0-9]{15,22}", video))
        rid = digest(self.ledger.key, "dy", self.dy, video)
        kind = "字幕" if subs.strip() else "文案"
        return self.ledger.record(self.scopes["dy"], kind, rid, title,
                                  subs if subs.strip() else title, int(self.ledger.now()))

    def verified_dm(self, peer, conversation, event, text, ts):
        """For a trusted host *after* platform authentication and owner verification."""
        require(self.dy and self.dy_peer and peer == self.dy_peer and conversation and event)
        self.check()
        box = self.boxes["dy_dm"]
        rid = box.receipt(self.ledger.key, conversation, event)
        return self.ledger.record(self.scopes["dy_dm"], "抖音私信", rid, "", text, ts,
                                  route=self.route("dy",peer,event,ts,conversation),
                                  source=(box,conversation,event))

    def mail(self, channel, peer, conversation, event, ts):
        receipt = self.mail_receipt(channel, peer, conversation, event, ts)
        return receipt[0] if receipt else None

    def mail_receipt(self, channel, peer, conversation, event, ts):
        """No arbitrary send target: resolve an accepted, unexpired private event."""
        self.check()
        scope = self.scopes[channel]
        box = self.boxes[channel]
        if peer != box.peer or (channel == "qq" and conversation):
            return None
        rid = box.receipt(self.ledger.key, conversation, event)
        with self.ledger.transaction() as db:
            row = db.execute("""select payload,ts from observation where scope=? and id=?
                    and source_time=? and expires>?""", (scope, rid, ts, self.ledger.now())).fetchone()
        # Server clocks can be ahead. A message already waiting locally when
        # Dorothy replied is never evidence about that reply.
        return (vault(row[0], False).decode(), min(ts,row[1])) if row else None

    def recent(self):
        require(not self.check().asleep)
        data = self.ledger.view(self.scopes.values())
        require(not self.check().asleep)
        return data

    def monitor(self, profile, status, watch=None):
        require(self.dy)
        from douyin_source import watch as browser_watch
        while not self.stop.is_set():
            if self.allowed() and self.ledger.reserve(self.dy):
                status("正在核验专号并查看推荐")
                try:
                    n = (watch or browser_watch)(profile, self.dy, self.allowed, self.observed)
                except Exception:
                    status("已暂停，请核对登录、专号或页面，再重新启动")
                    return
                status(f"上轮采样 {n} 条 · 等待下一轮")
            self.stop.wait(60)
