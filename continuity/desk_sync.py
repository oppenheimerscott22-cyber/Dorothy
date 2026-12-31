"""V5F single-writer IPC operation. Only the desktop process ever settles a turn."""
import json
import os
import re
import time
from pathlib import Path

import bridge
import hub
import operations
from quality import classify


def location(root=None):
    base=Path(os.environ["LOCALAPPDATA"]).resolve()
    if hub.preview():
        # The WPF preview and isolated IPC fixtures both supply their own
        # data root. Never fall back to a real installation's grant.
        base=Path(root).parent if root is not None else hub.HERE.parent/".dorothy-preview"
        hub.require(base.name==".dorothy-preview" and base.resolve()==base)
    return base/"DorothyChannelsPilot"/"v1"


def valid(folder, lease, now):
    live = folder/"v5f.active"
    try:
        return (live.resolve()==live and live.read_text("ascii")==hub.QUEUE_PREFIX+lease
                and 0 <= now-live.stat().st_mtime < 12)
    except (OSError, ValueError):
        return False


def connect(person, folder):
    # No settings, API credentials, text or profile paths supplied over desktop IPC.
    settings = folder/"preferences.dpapi"
    if folder.resolve()!=folder or settings.resolve()!=settings or not settings.is_file():
        return None
    config = json.loads(hub.vault(settings.read_bytes(),False))
    lease = config.get("lease","")
    root = person.store.root
    if (config.get("consent")!="V5F" or not lease or str(root)!=config.get("root")
            or not valid(folder,lease,time.time())):
        return None
    if (person.store.uid!=config["uid"] or
            person.db.execute("select id from contacts where active=1").fetchall()!=[(config["contact"],)]):
        return None
    ledger = hub.Ledger(folder,bytes.fromhex(config["key"]))
    receiver = hub.Hub(root,ledger,config)
    receiver._guard = lambda: valid(folder,lease,time.time())
    enabled = set()
    port, token = config.get("qq_api"), config.get("qq_token")
    if ("qq" in receiver.permissions and "qq" in receiver.boxes
            and type(port) in (str,int) and re.fullmatch("[0-9]{4,5}",str(port))
            and 1024<=int(port)<=65535 and isinstance(token,str) and re.fullmatch("[!-~]{1,512}",token)):
        enabled.add("qq.reply")
    grant = None
    if "dy" in receiver.permissions and "dy_dm" in receiver.boxes:
        candidate = operations.Grant(receiver.dy,receiver.dy_owner,config.get("dy_token"),
                                     frozenset(["im.direct_message"]),config.get("dy_expiry"))
        if (candidate.valid(receiver.dy,"im.direct_message") and receiver.dy_peer != candidate.owner
                and re.fullmatch("[a-zA-Z0-9_-]{6,128}",candidate.owner)):
            grant = candidate
            enabled.add("dy.reply")
    return operations.Session(receiver,frozenset(enabled),qq_port=int(port) if "qq.reply" in enabled else 0,
                              qq_token=token if "qq.reply" in enabled else "",dy_peer=receiver.dy_peer,
                              grant=grant,armed=bool(enabled))


def take(session):
    gate = session.hub
    now = int(gate.ledger.now())
    with gate.ledger.transaction() as db:
        # An interrupted send may actually have succeeded. Never reclaim it automatically.
        reviewing = gate.holds(db)
        if reviewing:
            # Pause just the affected route, not the other dedicated account.
            db.executemany("""update delivery set status='paused',packet=null
                          where lease=? and status='ready' and id in
                          (select id from observation where kind=?)""",
                           [(gate.lease,kind) for kind in reviewing])
        rows = db.execute("""select d.id,d.packet,o.payload,o.kind,o.scope,o.source_time
            from delivery d join observation o using(id) where d.lease=? and d.status='ready'
            and o.expires>? and o.source_time<=? order by o.source_time,d.rowid limit 1""",
                          (gate.lease,now,now)).fetchone()
        if not rows:
            return None,"review" if reviewing else "idle"
        rid,packet,raw,kind,scope,at = rows
        event = None
        status = "blocked"
        key = "qq" if kind=="qq" else "dy_dm"
        if at < now-300:
            status = "expired"
        elif key not in gate.boxes or gate.silenced(key,db=db):
            status = "paused"
        elif gate.allowed():
            stamp,receipt,fields,proof = json.loads(hub.vault(packet,False))
            text = hub.vault(raw,False).decode()
            msg = operations.Event(*fields)
            box = gate.boxes[key]
            if (receipt==rid and gate.lease==stamp and hub.digest(gate.ledger.key,text)==proof
                    and scope==gate.scopes.get(key) and at==msg.at
                    and msg.account==box.handle and msg.peer==box.peer
                    and box.receipt(gate.ledger.key,msg.conversation,msg.mid)==rid
                    and (kind,msg.channel) in (("qq","qq"),("抖音私信","dy"))
                    and msg.channel+".reply" in session.enabled and classify(kind,"",text)=="dialogue"):
                # Never drop an otherwise valid second turn just because the previous
                # request is still within the 5s spacing rule.
                if db.execute("select 1 from sqlite_master where type='table' and name='operations'").fetchone():
                    owner = hub.digest(gate.ledger.key,"account",box.account)
                    last = db.execute("select max(ts) from operations where owner=? and op=?",
                                      (owner,msg.channel+".reply")).fetchone()[0]
                    if last is not None and now-last < 5:
                        return None,"spacing"
                operation=hub.digest(gate.ledger.key,"action",box.account,msg.channel+".reply",
                                     (msg.peer,msg.mid))
                db.execute("insert into dispatch_index values(?,?,?,?,?)",(rid,scope,kind,operation,now))
                db.execute("insert into dispatch_peer values(?,?)",(rid,box.recipient))
                event,status = msg,"claimed"
        else:
            status = "paused"
        db.execute("update delivery set status=?,packet=null where id=?",(status,rid))
        return ((rid,event) if event else None),status


def poll(person, folder=None):
    if person.wait:
        return {"sync":"busy"}
    try:
        session=connect(person,folder or location(person.store.root))
        if not session:
            return {"sync":"off"}
        ticket,status=take(session)
        if not ticket:
            return {"sync":status}
        rid,event=ticket
        try:
            result=bridge.dispatch(person,session,event)
        except Exception:
            # Do not make a second send when a platform or storage fault occurred.
            result="reconcile"
            if person.wait:
                person.cancel(person.wait["token"])
        with session.hub.ledger.transaction() as db:
            db.execute("update delivery set status=? where id=? and status='claimed'",(result,rid))
            if result not in ("uncertain","reconcile"):
                db.execute("delete from dispatch_index where id=?",(rid,))
        if result=="settled":
            label="QQ" if event.channel=="qq" else "抖音"
            return dict(person.view(label+" 私聊已收到平台回执，已同步。"),sync=result)
        return {"sync":result}
    except Exception:
        return {"sync":"fault"}
