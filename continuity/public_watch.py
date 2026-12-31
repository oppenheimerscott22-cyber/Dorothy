"""Resident Douyin public operations. No path from private text to a public payload."""
from contextlib import contextmanager
from pathlib import Path
import copy
import math
import json
import re
import secrets
import time

import douyin_source
import studio
import film
import hub
import operations as ops
import public_choice as policy
from quality import classify

_NAMES = {"create":"创作", "skip":"不行动", "comment":"评论", "like":"点赞", "follow":"关注", "publish":"发布原创"}
_STATES = {"writing":"生成中", "preview":"本地预演", "skip":"未执行", "claimed":"处理中", "uncertain":"待核对",
           "dismissed":"已放弃", "ack":"已获回执", "already":"已有状态", "held":"未发送"}
_PUBLIC = frozenset(_NAMES)-{"skip"}
_random = secrets.SystemRandom()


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
        db.execute("""create table if not exists creative_text(
            id text primary key,scope text not null,expires integer not null,payload blob not null)""")
        db.execute("""create table if not exists creations(
            tag text primary key,scope text not null,lease text not null,ts integer not null,
            phase text not null,job text,sha text)""")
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


def _pack(obj):
    return hub.vault(json.dumps(obj,ensure_ascii=False).encode())


def _unpack(blob):
    return json.loads(hub.vault(blob,False))


def _save_text(db,scope,rid,now,entry):
    db.execute("insert into creative_text values(?,?,?,?)",(rid,scope,now+3*hub.DAY,_pack(entry)))


def _draft_dir(active):
    path=active.alive.parent/"films"/_scope(active)
    hub.require(path.resolve()==path)
    return path


def _content(db,scope,rid,now):
    row=db.execute("""select payload from creative_text where id=? and scope=? and expires>?""",
                   (rid,scope,now)).fetchone()
    return _unpack(row[0]) if row else {}


def detail(active,rid):
    hub.require(active.allowed())
    scope=_scope(active)
    now=active.ledger.now()
    with _db(active) as db:
        row=db.execute("select asset from public_log where id=? and scope=?",(rid,scope)).fetchone()
        hub.require(row)
        source=db.execute("""select payload from observation where id=? and scope=?
                 and kind in ('字幕','文案') and expires>?""",(row[0],scope,now)).fetchone()
        data=_content(db,scope,rid,now)
        work=db.execute("select phase from creations where scope=? and tag=?",(scope,rid)).fetchone()
    context=["公开依据："+hub.vault(source[0],False).decode()[:200]] if source else []
    for name,label in (("text","生成评论"),("title","原创片名"),("shot","分镜")):
        if data.get(name):
            context.append(label+"："+data[name])
    if work:
        context.append("制作："+_PHASES[work[0]])
    hub.require(active.allowed())
    return "\n".join(context) or "公开素材已清除或过期。"


def preview_file(active,rid):
    hub.require(active.allowed() and re.fullmatch("[0-9a-f]{32}",rid))
    with _db(active) as db:
        row=db.execute("""select tag,sha from creations where scope=? and phase='ready'
                        and tag=?""",(_scope(active),rid)).fetchone()
    hub.require(row)
    path=_draft_dir(active)/(row[0]+".mp4")
    hub.require(path.resolve()==path and path.is_file() and film._digest(path)==row[1] and active.allowed())
    return path


_PHASES={"writing":"构思中","planned":"分镜已生成，等待渲染","sending":"正在提交渲染",
         "rendering":"本机渲染中","ready":"已制成，点击查看视频","failed":"未完成，未上传",
         "expired":"授权或素材已失效"}


def _sources(active):
    with _db(active) as db:
        return studio.experiences(active,db)


def _choose_topic(active,seen,now):
    # Candidates are real, distinct public observations. No interests or topic list.
    if len(seen)<2:
        return None
    scope=_scope(active)
    with _db(active) as db:
        if db.execute("""select 1 from public_log where scope=? and ts>?
                    and (action='create' or (action='skip' and line='topic'))""",
                      (scope,now-3600)).fetchone():
            return None
        if db.execute("""select 1 from creations where scope=? and ts>? and phase in
                     ('ready','sending','rendering','failed')""",(scope,now-hub.DAY)).fetchone():
            return None
        history=[(a,json.loads(f),v,t) for a,f,v,t in db.execute("""select action,context,rating,rated_at
                 from public_log where scope=? and rated_at>=? and line='topic' and action in ('create','skip')
                 order by rated_at desc limit 512""",(scope,now-180*hub.DAY))]
        used=set(x for x, in db.execute("""select asset from public_log where scope=? and
                    action='create' and ts>?""",(scope,now-7*hub.DAY)))
    candidates=[x for x in seen if x.asset not in used]
    if not candidates:
        return None
    weights=[]
    for x in candidates:
        scores=policy.scores(x.sketch,history,now)
        weights.append(math.exp(4*(scores.get("create",0)-scores.get("skip",0))))
    topic=_random.choices(candidates,weights=weights,k=1)[0]
    action=policy.choose(["create"],topic.sketch,history,now)
    tag=secrets.token_hex(16)
    with _db(active) as db:
        db.execute("insert into public_log values(?,?,?,?,?,?,?,?,?,null,null)",
            (tag,scope,now,json.dumps(topic.sketch),action,topic.asset,"topic",None,
             "skip" if action=="skip" else "writing"))
        if action=="skip":
            return None
        db.execute("insert into creations values(?,?,?,?,?,?,?)",
                   (tag,scope,active.lease,now,"writing",None,None))
    rest=studio.related(topic,seen) or [x for x in seen if x.asset!=topic.asset][:2]
    return tag,topic,rest


def _phase(active,tag,phase,job=None,sha=None):
    with _db(active) as db:
        changed=db.execute("""update creations set phase=?,job=coalesce(?,job),sha=coalesce(?,sha)
             where tag=? and scope=? and lease=? and phase!='expired'""",
             (phase,job,sha,tag,_scope(active),active.lease)).rowcount
        if not changed:
            return False
        db.execute("update public_log set status=? where id=? and scope=?",
                   ("held" if phase in ("expired","failed") else "preview",tag,_scope(active)))
        return True


def _produce(active,cfg,guard,report):
    """One bounded state transition per poll; network/GPU work never holds a DB lock."""
    scope=_scope(active)
    now=int(active.ledger.now())
    with _db(active) as db:
        db.execute("""update creations set phase='expired' where scope=? and phase in
                  ('planned','writing','sending','rendering') and (lease!=? or ts<?)""",
                  (scope,active.lease,now-hub.DAY))
        db.execute("""update public_log set status='held' where scope=? and status='writing'
                  and id in (select tag from creations where phase='expired')""",(scope,))
        row=db.execute("""select tag,phase,job,ts from creations where scope=? and lease=?
                    and phase in ('planned','rendering') order by ts limit 1""",(scope,active.lease)).fetchone()
    if not row:
        proposal=_choose_topic(active,_sources(active),now)
        if not proposal:
            return
        tag,topic,rest=proposal
        try:
            report("根据近期公开观察构思分镜")
            plan=studio.write(active,cfg,topic,rest,"create",guard)
            hub.require(guard())
            with _db(active) as db:
                hub.require(db.execute("select 1 from creations where tag=? and phase='writing'",(tag,)).fetchone())
                prior=[_unpack(x[0]) for x in db.execute("""select payload from creative_text
                       where scope=? and expires>? order by rowid desc limit 50""",(scope,now))]
                hub.require(all(studio._novel(plan["shot"],[x["shot"]]) and plan["title"]!=x["title"]
                                for x in prior if "shot" in x))
                _save_text(db,scope,tag,now,plan)
                db.execute("update creations set phase='planned' where tag=?",(tag,))
                db.execute("update public_log set status='preview' where id=?",(tag,))
            report("已生成原创分镜，可在反馈页查看")
        except Exception:
            _phase(active,tag,"failed")
            report("本次分镜未通过校验或模型不可用，未提交渲染")
        return
    tag,phase,job,started=row
    with _db(active) as db:
        plan=_content(db,scope,tag,now)
        disliked=db.execute("select rating from public_log where id=?",(tag,)).fetchone()[0]==-1
    if not plan or disliked:
        _phase(active,tag,"expired")
        return
    if phase=="planned":
        film.ready(active.alive.parent,cfg["video_tools"])
        if not guard():
            return
        if not _phase(active,tag,"sending"):
            return
        try:
            job=film.submit(plan["shot"],tag,guard)
            _phase(active,tag,"rendering",job=job)
            report("已交给本机 ComfyUI，正在渲染")
        except film.Deferred as error:
            # The admission check ran before /prompt. Never retry ambiguous sends.
            _phase(active,tag,"planned")
            report(str(error))
        except Exception:
            _phase(active,tag,"failed")
            report("渲染任务未确认，不重复提交")
        return
    try:
        hub.require(now-started<hub.DAY)
        raw=film.output(job,tag,guard)
        if raw is None:
            return
        path,sha=film.finish(raw,_draft_dir(active),tag,cfg["video_tools"],guard)
        hub.require(guard())
        _phase(active,tag,"ready",sha=sha)
        report("视频已生成，反馈页可查看")
    except Exception:
        _phase(active,tag,"failed")
        report("渲染或成片校验失败，未上传")


def _work(active):
    # No user-selected MP4 or path from a prompt, callback or config.
    scope=_scope(active)
    now=int(active.ledger.now())
    with _db(active) as db:
        row=db.execute("""select tag,sha from creations c join public_log l on c.tag=l.id
                  where c.scope=? and c.lease=? and c.phase='ready' and c.ts>?
                  and coalesce(l.rating,0)>=0 order by c.ts desc limit 1""",
                  (scope,active.lease,now-3*hub.DAY)).fetchone()
        if not row:
            return None
        tag,sha=row
        entry=_content(db,scope,tag,now)
        asset=hub.digest(active.ledger.key,"work",sha)
        if not entry or db.execute("""select 1 from public_log where scope=? and asset=?
            and (status!='preview' or ts>? or rating=-1)""",(scope,asset,now-3600)).fetchone():
            return None
    path=preview_file(active,tag)
    return dict(path=path,sha=sha,asset=asset,title=entry["title"],tag=tag)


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
        if (prefs.resolve()!=prefs or live.resolve()!=live or live.read_text("ascii")!=hub.QUEUE_PREFIX+active.lease
                or not 0<=time.time()-live.stat().st_mtime<12):
            return False
        current=json.loads(hub.vault(prefs.read_bytes(),False))
        return (current.get("consent")=="V5F" and current.get("public_consent")=="V5G.1"
                and current.get("root")==str(active.root.resolve())
                and (current.get("uid"),current.get("contact"))==active.binding
                and current.get("douyin")==active.dy and current.get("lease")==active.lease
                and all(current.get(k)==cfg.get(k) for k in (
                    "public_actions","studio_service","video_tools","pub_token","pub_owner","pub_expiry","watch")))
    except Exception:
        return False


def _same_service(active,cfg):
    try:
        return studio.service(active.root,active.binding[0])==cfg["studio_service"]
    except Exception:
        return False


class _Session(ops.Session):
    def _allowed(self,op,account):
        return (super()._allowed(op,account) and self.guard()
                and account==self.hub.dy and op in _PUBLIC
                and (op not in ("comment","publish") or self.studio_guard()))


def _admit(session, cfg, asset, target, text, actions, report, work=None):
    active=session.hub
    scope=_scope(active)
    key=active.ledger.key
    now=int(active.ledger.now())
    sketch=_sketch(active,text)
    options=set(actions)&session.enabled
    if "comment" in options and not studio.public_text(text):
        options.discard("comment")
    if not options or not sketch or not session.guard():
        return "idle"
    acquainted=_familiar(active,sketch,asset)
    with _db(active) as db:
        if _pending(db,scope):
            return "review"
        if db.execute("""select 1 from public_log where scope=? and asset=? and action!='create'
                      and coalesce(line,'')!='topic' and (status not in ('skip','preview') or ts>?)""",
                      (scope,asset,now-3600)).fetchone():
            return "idle"
        if _ops(db):
            for a in tuple(options):
                op=hub.digest(key,"action",active.dy,a,target)
                if not ops.available(db,hub.digest(key,"account",active.dy),a,op,now):
                    options.remove(a)
        if not options:
            return "idle"
        past=[(a,json.loads(f),score,t) for a,f,score,t in db.execute("""select action,context,rating,rated_at
              from public_log where scope=? and rated_at>=? and coalesce(line,'')!='topic'
              and status in ('preview','skip','ack')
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
        if decision=="publish" and work:
            # Publication consent is separate. A cold start first yields a local
            # preview. An hour later a fresh draw may still abstain; no posting loop.
            prior=db.execute("""select 1 from public_log where scope=? and asset=? and
                    action='publish' and status='preview' and ts<=? and coalesce(rating,0)>=0""",
                    (scope,asset,now-3600)).fetchone()
            familiar_choice=bool(prior) and not policy.support(sketch,past,now)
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
                    None,op,"writing" if decision=="comment" else result))
        if work:
            _save_text(db,scope,rid,now,{"title":work["title"]})
    if decision=="comment":
        try:
            seen=_sources(active)
            primary=next(x for x in seen if x.asset==asset)
            draft=studio.write(active,cfg,primary,studio.related(primary,seen),"comment",session.guard)
            sentence=draft["text"]
            line=hub.digest(key,"sentence",studio._plain(sentence))
            hub.require(session.guard())
            with _db(active) as db:
                hub.require(db.execute("select 1 from observation where id=? and scope=? and expires>?",
                                       (asset,scope,active.ledger.now())).fetchone())
                hub.require(not db.execute("""select 1 from public_log where scope=? and line=?
                       and ts>?""",(scope,line,now-7*hub.DAY)).fetchone())
                _save_text(db,scope,rid,now,draft)
                db.execute("update public_log set status=?,line=? where id=?",(result,line,rid))
        except Exception:
            with _db(active) as db:
                db.execute("update public_log set status='held' where id=?",(rid,))
            report("生成评论未通过核对或语言模型不可用，本次未发送")
            return "held"
    if result!="claimed":
        return result
    try:
        hub.require(session.guard())
        if decision=="publish":
            hub.require(work and work["sha"]==target and preview_file(active,work["tag"])==work["path"])
            reply=session.publish(work["path"],"【AI生成】"+work["title"],target,original=True,public=True)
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
    hub.require("publish" not in permissions or "create" in permissions)
    if permissions.intersection({"create","comment"}):
        if not _same_service(active,cfg):
            permissions=permissions-{"comment","create","publish"}
            grant=None
            report("桌面语言服务关闭或已变更，生成与发布暂停")
            if not permissions and not active.watching:
                return "paused"
    session=_Session(active,permissions,profile=profile,grant=grant,armed=True)
    session.guard=guard
    session.studio_guard=lambda:guard() and _same_service(active,cfg)
    now=int(active.ledger.now())
    scope=_scope(active)
    with _db(active) as db:
        db.execute("delete from creative_text where expires<=?",(now,))
        db.execute("delete from creations where ts<?",(now-180*hub.DAY,))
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
            if outcome=="暂存" and sub.strip() and studio.public_text(sub) and classify("字幕",title,sub)=="context":
                rid=hub.digest(active.ledger.key,"dy",active.dy,vid)
                jobs.append((rid,vid,sub,permissions-{"publish","create"}))
        try:
            douyin_source.watch(profile,active.dy,guard,emit)
        except Exception:
            report("浏览暂停，请核对登录、专号或页面")
            jobs.clear()
    if "create" in permissions and guard():
        try:
            _produce(active,cfg,session.studio_guard,report)
        except film.Busy as error:
            report(str(error))
        except (OSError,KeyError,TypeError,ValueError):
            report("视频创作暂停，请检查 ComfyUI、FFmpeg 和语言服务")
    if grant and grant.valid(active.dy,"video.create.bind") and guard():
        try:
            work=_work(active)
            if work:
                jobs.append((work["asset"],work["sha"],work["title"],{"publish"},work))
        except (OSError,ValueError):
            report("成片已变更或丢失，不发布")
    _random.shuffle(jobs)
    result="idle"
    for job in jobs:
        if not guard():
            return "paused"
        outcome=_admit(session,cfg,*job[:4],report,job[4] if len(job)>4 else None)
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
