"""Resident Douyin public operations. No path from private text to a public payload."""
from contextlib import contextmanager
from pathlib import Path
import copy
import hashlib
import json
import re
import secrets
import time

import douyin_source
import hub
import operations as ops
import public_choice as policy
from quality import classify

_NAMES = {"skip":"不行动", "comment":"评论", "like":"点赞", "follow":"关注", "publish":"发布原创"}
_STATES = {"preview":"本地预演", "skip":"未执行", "claimed":"处理中", "uncertain":"待核对",
           "dismissed":"已放弃", "ack":"已获回执", "already":"已有状态", "held":"未发送"}
_PUBLIC = frozenset(_NAMES)-{"skip"}
_random = secrets.SystemRandom()


def _safe(text, limit):
    hub.require(type(text) is str and 1 <= len(text) <= limit and text.strip()==text)
    ops.qq_actions._plain(text)
    hub.require(classify("抖音私信","",text)=="dialogue" and not re.search(r"[@＠]|(?:\d[ \-]*){7,}",text))
    return text


def _file(path, limit):
    hub.require(isinstance(path,Path) and path.is_absolute() and not str(path).startswith("\\\\")
                and not any(":" in s for s in path.parts[1:]) and path.resolve()==path
                and path.is_file() and 0<path.stat().st_size<=limit)
    with path.open("rb") as f:
        raw=f.read(limit+1)
    hub.require(0<len(raw)<=limit)
    return raw


def comments(source):
    if isinstance(source,Path):
        source=_file(source,32768).decode("utf-8-sig")
    hub.require(type(source) is str and len(source)<=32768)
    rows=list(dict.fromkeys(_safe(s.strip(),100) for s in source.splitlines() if s.strip()))
    hub.require(0<len(rows)<=100)
    return rows


def approve(path, caption):
    hub.require(path.suffix.lower()==".mp4")
    raw=_file(path,50_000_000)
    hub.require(len(raw)>=12 and raw[4:8]==b"ftyp")
    return dict(path=str(path),caption=_safe(caption,200),sha=hashlib.sha256(raw).hexdigest())


def _scope(active):
    hub.require(active.dy and active.binding and not active.stop.is_set())
    return active.scopes["dy"]


@contextmanager
def _db(active):
    with active.ledger.transaction() as db:
        db.execute("""create table if not exists public_log(
            id text primary key,scope text not null,ts integer not null,context text not null,
            action text not null,asset text not null,line text,op text,status text not null,
            rating integer,rated_at integer)""")
        db.execute("create index if not exists public_recent on public_log(scope,ts)")
        db.execute("create index if not exists public_item on public_log(scope,asset)")
        yield db


def _pending(db, scope):
    return tuple(db.execute("""select id,action,ts from public_log where scope=?
            and status in ('claimed','uncertain') order by ts,id""",(scope,)))


def pending(active):
    active.check()
    with _db(active) as db:
        return _pending(db,_scope(active))


def dismiss(active, items):
    hub.require(active.allowed() and items)
    with _db(active) as db:
        hub.require(tuple(items)==_pending(db,_scope(active)))
        for rid,action,ts in items:
            op,status=db.execute("select op,status from public_log where id=?",(rid,)).fetchone()
            hub.require(status=="uncertain" or active.ledger.now()-ts>=300)
            if _ops(db):
                db.execute("""update operations set status='dismissed'
                         where k=? and op=? and status='pending'""",(op,action))
            db.execute("update public_log set status='dismissed' where id=?",(rid,))
    return True


def history(active):
    hub.require(active.allowed())
    with _db(active) as db:
        rows=db.execute("""select id,ts,action,status,rating,asset from public_log
                where scope=? order by ts desc,rowid desc limit 60""",(_scope(active),)).fetchall()
    return [(rid,time.strftime("%m-%d %H:%M",time.localtime(ts))+" · "+_NAMES[a]+" · "+_STATES[s]
             +" · #"+asset[:6]+({1:" · 合适",-1:" · 不合适"}.get(r,""))) for rid,ts,a,s,r,asset in rows]


def detail(active,rid):
    """Resolve only the currently visible public material, not private memory."""
    hub.require(active.allowed())
    scope=_scope(active)
    with _db(active) as db:
        row=db.execute("""select asset,line from public_log
                        where id=? and scope=?""",(rid,scope)).fetchone()
        hub.require(row)
        asset,line=row
        source=db.execute("""select payload from observation where id=? and scope=?
                 and kind='字幕' and expires>?""",(asset,scope,active.ledger.now())).fetchone()
    context=["公开字幕："+hub.vault(source[0],False).decode()[:160]] if source else []
    config=json.loads(hub.vault((active.alive.parent/"preferences.dpapi").read_bytes(),False))
    hub.require(config.get("uid")==active.binding[0] and config.get("douyin")==active.dy and active.allowed())
    work=config.get("work")
    if work and hub.digest(active.ledger.key,"work",work["sha"])==asset:
        context.append("原创标题："+work["caption"])
    for sentence in config.get("comment_lines",[]):
        if hub.digest(active.ledger.key,"sentence",sentence)==line:
            context.append("候选评论："+sentence)
    return "\n".join(context) or "素材已过期、清除或不在当前授权中。"


def feedback(active, rid, score):
    hub.require(active.allowed() and type(score) is int and score in (-1,1))
    with _db(active) as db:
        if db.execute("""select 1 from public_log a join public_log b
                 on b.scope=a.scope and b.asset=a.asset and b.action=a.action
                 where a.id=? and a.scope=? and b.rating is not null""",(rid,_scope(active))).fetchone():
            return False
        return db.execute("""update public_log set rating=?,rated_at=? where id=? and scope=?
            and status in ('preview','skip','ack') and rating is null""",
            (score,int(active.ledger.now()),rid,_scope(active))).rowcount==1


def _ops(db):
    return db.execute("select 1 from sqlite_master where name='operations' and type='table'").fetchone()


def _sketch(active, text):
    key=bytes.fromhex(hub.digest(active.ledger.key,"public/v1",_scope(active)))
    return policy.features(text,key)


def _match(x,y):
    common=len(set(x)&set(y))
    return 2*common/max(1,len(x)+len(y)) if common>=3 else 0.


def _relevant(active, sketch, lines):
    # An observation may select a reviewed sentence. It cannot supply any part of it.
    choices=[(_match(sketch,_sketch(active,t)),t) for t in lines]
    best=max((n for n,t in choices),default=0.)
    return _random.choice([t for n,t in choices if n==best]) if best>=.18 else ""


def _familiar(active, sketch, asset):
    # Repeated, different, recent public experiences enable exploration. They
    # never favour one action over another or serve as positive feedback.
    now=int(active.ledger.now())
    with _db(active) as db:
        rows=db.execute("""select payload from observation where scope=? and kind='字幕'
              and id!=? and expires>? and ts<? order by ts desc limit 40""",
              (_scope(active),asset,now,now-600)).fetchall()
    return sum(_match(sketch,_sketch(active,hub.vault(raw,False).decode()))>=.22
               for raw, in rows)>=2


def _permitted(active, cfg):
    """Both the renewable lease and the sealed selection must still match."""
    if not active.allowed():
        return False
    root=active.alive.parent
    try:
        live=active.alive
        prefs=root/"preferences.dpapi"
        if (prefs.resolve()!=prefs or live.resolve()!=live or live.read_text("ascii")!=active.lease
                or not 0<=time.time()-live.stat().st_mtime<12):
            return False
        current=json.loads(hub.vault(prefs.read_bytes(),False))
        return (current.get("consent")=="V5F" and current.get("public_consent")=="V5F.1"
                and current.get("root")==str(active.root.resolve())
                and (current.get("uid"),current.get("contact"))==active.binding
                and current.get("douyin")==active.dy and current.get("lease")==active.lease
                and all(current.get(k)==cfg.get(k) for k in (
                    "public_actions","work","pub_token","pub_owner","pub_expiry","watch","comment_lines")))
    except Exception:
        return False


class _Session(ops.Session):
    def _allowed(self,op,account):
        return (super()._allowed(op,account) and self.guard()
                and account==self.hub.dy and op in _PUBLIC)


def _admit(session, cfg, asset, target, text, actions):
    active=session.hub
    scope=_scope(active)
    key=active.ledger.key
    now=int(active.ledger.now())
    sketch=_sketch(active,text)
    options=set(actions)&session.enabled
    sentence=""
    if "comment" in options:
        sentence=_relevant(active,sketch,cfg["comment_lines"])
        if not sentence:
            options.remove("comment")
    if not options or not sketch or not session.guard():
        return "idle"
    line=hub.digest(key,"sentence",sentence) if sentence else None
    acquainted=_familiar(active,sketch,asset)
    with _db(active) as db:
        if _pending(db,scope):
            return "review"
        if db.execute("""select 1 from public_log where scope=? and asset=? and
                     (status not in ('skip','preview') or ts>?)""",(scope,asset,now-3600)).fetchone():
            return "idle"
        if line and db.execute("""select 1 from public_log where scope=? and line=? and ts>?
                and status not in ('preview','skip')""",(scope,line,now-7*hub.DAY)).fetchone():
            options.discard("comment")
        if _ops(db):
            for a in tuple(options):
                op=hub.digest(key,"action",active.dy,a,target)
                if not ops.available(db,hub.digest(key,"account",active.dy),a,op,now):
                    options.remove(a)
        if not options:
            return "idle"
        past=[(a,json.loads(f),score,t) for a,f,score,t in db.execute("""select action,context,rating,rated_at
              from public_log where scope=? and rated_at>=? and status in ('preview','skip','ack')
              order by rated_at desc limit 512""",(scope,now-180*hub.DAY)) if a in options or a=="skip"]
        decision=policy.choose(sorted(options),sketch,past,now)
        hub.require(decision in options or decision=="skip")
        # Evidence belongs to the proposed action, not a different action or
        # a reaction to skipping. Views alone never unlock any public post.
        scores=policy.scores(sketch,past,now)
        positive=scores.get(decision,0)>=.10
        familiar_choice=False
        if acquainted and decision in ("like","follow","comment") and not policy.support(sketch,past,now):
            # Only allow unlabelled exploration after local rehearsal of this
            # exact behaviour on a different related clip in an earlier round.
            prior=db.execute("""select context from public_log where scope=? and action=?
                 and asset!=? and status='preview' and rating is null and ts between ? and ?
                 order by ts desc limit 48""",(scope,decision,asset,now-3*hub.DAY,now-600)).fetchall()
            familiar_choice=any(_match(sketch,json.loads(r))>=.22 for r, in prior)
        if decision=="skip":
            result="skip"
        elif scores.get(decision,0)<0 or not (positive or familiar_choice):
            result="preview"
        else:
            result="claimed"
        rid=secrets.token_hex(16)
        op=hub.digest(key,"action",active.dy,decision,target)
        db.execute("insert into public_log values(?,?,?,?,?,?,?,?,?,null,null)",
                   (rid,scope,now,json.dumps(sketch),decision,asset,
                    line if decision=="comment" else None,op,result))
    if result!="claimed":
        return result
    try:
        hub.require(session.guard())
        if decision=="publish":
            work=cfg["work"]
            reply=session.publish(Path(work["path"]),work["caption"],target,original=True,public=True)
        else:
            reply=session.interact(decision,target,sentence if decision=="comment" else "")
        status="already" if reply=="already" else "ack"
    except ValueError:
        status="held"
    except Exception:
        status="uncertain"
    with _db(active) as db:
        db.execute("update public_log set status=? where id=? and status='claimed'",(status,rid))
    return status


def cycle(active, profile, cfg, report):
    """One budgeted observation round. Release Edge before any public operation."""
    guard=lambda:_permitted(active,cfg)
    if not guard():
        return "paused"
    permissions=frozenset(cfg["public_actions"])
    hub.require(permissions and permissions<=_PUBLIC)
    grant=None
    if "publish" in permissions:
        grant=ops.Grant(active.dy,cfg["pub_owner"],cfg["pub_token"],
                        frozenset(["video.create.bind","user_info"]),float(cfg["pub_expiry"]))
    if "comment" in permissions:
        hub.require(comments("\n".join(cfg["comment_lines"]))==cfg["comment_lines"])
    session=_Session(active,permissions,profile=profile,grant=grant,armed=True)
    session.guard=guard
    now=int(active.ledger.now())
    scope=_scope(active)
    with _db(active) as db:
        db.execute("""delete from public_log where ts<? and status not in ('claimed','uncertain')""",
                   (now-180*hub.DAY,))
        if _pending(db,scope):
            return "review"
    jobs=[]
    if cfg.get("watch") is True and active.watching and profile and active.ledger.reserve(active.dy):
        report("正在核对专号并观看")
        def emit(vid,title,sub):
            if not guard():
                return
            outcome=active.observed(vid,title,sub)
            if outcome=="暂存" and sub.strip() and classify("字幕",title,sub)=="context":
                rid=hub.digest(active.ledger.key,"dy",active.dy,vid)
                jobs.append((rid,vid,sub,permissions-{"publish"}))
        try:
            douyin_source.watch(profile,active.dy,guard,emit)
        except Exception:
            report("浏览暂停，请核对登录、专号或页面")
            jobs.clear()
    if grant and grant.valid(active.dy,"video.create.bind") and guard():
        work=cfg["work"]
        ident=hub.digest(active.ledger.key,"work",work["sha"])
        with _db(active) as db:
            seen=db.execute("""select 1 from public_log where scope=? and asset=?
                  and (ts>? or status not in ('preview','skip'))""",(scope,ident,now-3600)).fetchone()
        if not seen:
            try:
                ready=approve(Path(work["path"]),work["caption"])==work
            except (OSError,ValueError):
                ready=False
            if not ready:
                report("作品已变更，停止发布，请重新确认")
            else:
                jobs.append((ident,work["sha"],work["caption"],{"publish"}))
    _random.shuffle(jobs)
    result="idle"
    for job in jobs:
        if not guard():
            return "paused"
        outcome=_admit(session,cfg,*job)
        if outcome!="idle":
            result=outcome
        if result in {"ack","already","held","review","uncertain"}:
            break
    return result


def run(active, profile, data, report):
    cfg=copy.deepcopy(data)
    while not active.stop.is_set():
        status=cycle(active,profile,cfg,report)
        if status in _STATES:
            report("公开动作 · "+_STATES[status]+" · 详情见反馈页")
        elif status=="review":
            report("公开动作回执待核对，不自动重试")
        active.stop.wait(60)
