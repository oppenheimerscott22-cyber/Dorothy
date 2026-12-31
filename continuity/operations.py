"""V5F action boundary. Separate authorized private and public sessions.
Trusted host supplies a bound session, scoped OAuth response and private delivery
grants. Observations are not intents. No scheduler, network listener or token store.
"""
from contextlib import closing
from dataclasses import dataclass, field
import hashlib
from http.client import HTTPSConnection
import json
import math
from pathlib import Path
import re
import secrets
import time
from urllib.parse import urlencode

import hub
import qq_actions
import douyin_actions


class Uncertain(Exception):
    """Potentially submitted. Do not replay."""


def check(ok):
    if not ok:
        raise ValueError("未满足执行条件")


_UPLOAD = "/api/douyin/v1/video/upload_video/"
_CREATE = "/api/douyin/v1/video/create_video/"
_USER = "/oauth/userinfo/"
_SCOPE = "video.create.bind"


def _unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs))
    return result


def _asset(value):
    # Opaque upload and work identifiers are strings, not plaintext video numbers.
    check(isinstance(value, str) and re.fullmatch(r"@?[A-Za-z0-9+/_-]{1,4096}={0,2}", value)
          and value.lower() not in {"0", "nil", "null", "none", "false", "undefined"})
    return value


def _publish_grant(grant, account):
    return (isinstance(grant, Grant) and isinstance(grant.scopes, frozenset)
            and isinstance(grant.expires, (int, float)) and math.isfinite(grant.expires)
            and isinstance(account, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", account)
            and isinstance(grant.owner, str) and grant.owner.isascii()
            and isinstance(grant.token, str) and not grant.token.startswith(("bus_act.", "clt."))
            and grant.valid(account, _SCOPE))


class _Rejected(ValueError):
    """Explicit platform rejection without a conflicting success identifier."""


def _publication_response(packet, path, grant):
    data = packet["data"]
    extra = packet.get("extra", {})
    if path == _USER:
        check(str(packet["err_no"]) == "0" and str(data["error_code"]) == "0"
              and data.get("open_id") == grant.owner)
        return {"data": {"open_id": grant.owner}}
    check(isinstance(data, dict) and isinstance(extra, dict))
    codes = {str(obj[key]) for obj in (packet, data, extra)
             for key in ("err_no", "error_code", "sub_error_code") if key in obj}
    errors = codes - {"0"}
    if errors and errors <= {"210005", "2100005", "2114006", "2114007", "2190005", "2190007",
                            "28001003", "28001007", "28001008", "28001014", "28001016",
                            "28001018", "28001019", "28003017"} and not any(
            k in data for k in ("video", "item_id", "video_id")):
        raise _Rejected()
    check(not errors and str(data["error_code"]) == "0")
    if "extra" in packet:
        check(str(extra["error_code"]) == "0")
    for obj in (data, packet):
        check(obj.get("open_id", grant.owner) == grant.owner)
    if path == _UPLOAD:
        _asset(data["video"]["video_id"])
    else:
        _asset(data["item_id"])
        if "private_status" in data:
            check(type(data["private_status"]) is int and data["private_status"] == 0)
    return packet


def _publication_post(path, grant, kind, payload):
    check(_publish_grant(grant, grant.handle))
    headers = {"Content-Type": kind}
    url = path
    if path == _USER:
        check(grant.valid(grant.handle, "user_info"))
    else:
        url += "?" + urlencode({"open_id": grant.owner})
        headers["access-token"] = grant.token
    with closing(HTTPSConnection("open.douyin.com", timeout=20)) as conn:
        conn.request("POST", url, body=payload, headers=headers)
        with conn.getresponse() as response:
            check(response.status == 200)
            raw = response.read(65537)
            check(len(raw) <= 65536)
            return _publication_response(json.loads(raw.decode("utf8"), object_pairs_hook=_unique),
                                         path, grant)


def _dm_receipt(raw, owner, payload):
    """Only settle an unambiguous single-recipient reply.

    The legacy receipt needs only data.error_code and a top-level msg_id.
    Optional details cannot overrule a failure or name a different route.
    The request's msg_id identifies the incoming message, not the new reply.
    """
    packet = json.loads(raw.decode("utf8"), object_pairs_hook=_unique, parse_constant=lambda _: check(False))
    request = json.loads(payload, object_pairs_hook=_unique)
    check(isinstance(packet, dict) and isinstance(request, dict))
    data = packet.get("data")
    check(isinstance(data, dict) and "error_code" in data)
    mid = _asset(packet.get("msg_id"))
    target = {"open_id": owner, "from_user_id": owner, "to_user_id": request.get("to_user_id"),
              "conversation_id": request.get("conversation_id"),
              "conversation_short_id": request.get("conversation_id"), "msg_id": mid}

    def verify(row):
        check(isinstance(row, dict))
        for name in ("err_no", "err_code", "error_code", "sub_error_code"):
            if name in row:
                check(str(row[name]) == "0")
        for name in ("all_send_success", "send_success", "success"):
            if name in row:
                check(row[name] is True)
        for name in target.keys() & row.keys():
            check(target[name] and row[name] == target[name])

    for row in (packet, data, packet.get("extra", {})):
        verify(row)
        if "send_msg_status_list" in row:
            statuses = row["send_msg_status_list"]
            check(isinstance(statuses, list) and len(statuses) == 1)
            status = statuses[0]
            verify(status)
            check("error_code" in status and "send_msg_status_list" not in status)
    return packet


def post(path, grant, kind, payload):
    if path in (_UPLOAD, _CREATE, _USER):
        return _publication_post(path, grant, kind, payload)
    check(path == "/im/send/msg/")
    path += "?" + urlencode({"open_id": grant.owner})
    with closing(HTTPSConnection("open.douyin.com", timeout=20)) as conn:
        conn.request("POST", path, body=payload, headers={"Content-Type": kind, "access-token":grant.token})
        with conn.getresponse() as response:
            check(response.status == 200)
            raw = response.read(65537)
            check(len(raw) <= 65536)
            return _dm_receipt(raw, grant.owner, payload)


@dataclass(frozen=True, repr=False)
class Grant:
    # From a trusted OAuth host, never from a webpage, chat message or subtitle.
    handle: str
    owner: str
    token: str
    scopes: frozenset[str]
    expires: float

    def valid(self, account, scope):
        return (self.handle == account and bool(account) and type(self.expires) in (int,float)
                and time.time()+60 < self.expires < 253402300800
                and scope in self.scopes and isinstance(self.owner,str)
                and bool(re.fullmatch(r"[\w-]{6,160}",self.owner))
                and isinstance(self.token,str) and bool(re.fullmatch(r"[!-~]{10,4096}", self.token)))


@dataclass(frozen=True, repr=False)
class Event:
    # Issued by a verified adapter, not an LLM.
    channel: str
    account: str
    peer: str
    mid: str
    at: int
    conversation: str = ""


def available(db, owner, op, key, now):
    """Check eligibility without reserving capacity. Rechecked in the sending transaction."""
    cap = {"qq.reply":60, "dy.reply":24, "like":4, "follow":1, "comment":2, "publish":1}[op]
    group=op if op in ("qq.reply","dy.reply") else "public"
    if db.execute("""select 1 from operations where owner=? and status='pending'
                and (case when op in ('qq.reply','dy.reply') then op else 'public' end)=?""",
                (owner,group)).fetchone() or db.execute("select 1 from operations where k=?",(key,)).fetchone():
        return False
    n,last = db.execute("select count(*),max(ts) from operations where owner=? and op=? and ts>?",
                        (owner, op, now-hub.DAY)).fetchone()
    return n<cap and (not n or now-last >= (5 if op.endswith(".reply") else 600))


@dataclass(repr=False)
class Session:
    hub: hub.Hub
    enabled: frozenset[str]
    profile: Path | None = None
    grant: Grant | None = None
    qq_port: int = 0
    qq_token: str = ""
    dy_peer: str = ""
    # All operations disabled unless a host explicitly arms this in memory.
    armed: bool = False
    blocked: set = field(default_factory=set)

    def _allowed(self, op, account):
        return (self.armed is True and op in self.enabled and account not in self.blocked
                and self.hub.allowed() and bool(account))

    def _once(self, op, account, event, fn, extra=lambda: True):
        ledger = self.hub.ledger
        def allowed():
            return self._allowed(op,account) and extra()
        check(allowed())
        identity = self.hub.reply_account(op.split(".")[0]) if op.endswith(".reply") else account
        key = hub.digest(ledger.key, "action", identity, op, event)
        owner = hub.digest(ledger.key, "account", identity)
        now = int(ledger.now())
        with ledger.transaction() as db:
            db.execute("""create table if not exists operations(
                k text primary key,owner text,op text,ts integer,status text,proof text)""")
            # Crash, lost network or ambiguous response: fail closed even on restart.
            check(available(db,owner,op,key,now))
            if identity != account:
                legacy = hub.digest(ledger.key, "action", account, op, event)
                check(not db.execute("select 1 from operations where k=? and owner=?", (legacy,owner)).fetchone())
            db.execute("insert into operations values(?,?,?,?,'pending',null)",(key,owner,op,now))
        try:
            check(allowed())
            result = fn(allowed)
            check_is_valid = isinstance(result, str) and result.strip() and result != "<nil>"
            if not check_is_valid:
                raise Uncertain()
        except ValueError:
            with ledger.transaction() as db:
                db.execute("update operations set status='rejected' where k=?", (key,))
            raise ValueError("操作未执行或平台明确拒绝") from None
        except Exception:
            self.blocked.add(account)
            raise Uncertain("回执不明，已暂停，禁止自动重试") from None
        with ledger.transaction() as db:
            db.execute("update operations set status=?,proof=? where k=?",
                       ("already" if result=="already" else "ack",hub.digest(ledger.key,result),key))
        return result

    def reply_permitted(self, event):
        if event.channel not in ("qq","dy"):
            return False
        is_qq = event.channel == "qq"
        account = self.hub.qq if is_qq else self.hub.dy
        if (event.account != account or event.peer != (self.hub.peer if is_qq else self.hub.dy_peer)
                or not self._allowed(event.channel+".reply",account)):
            return False
        if is_qq:
            return not event.conversation
        return bool(self.grant and self.grant.valid(account,"im.direct_message") and event.conversation
                    and event.peer == self.dy_peer and event.peer != self.grant.owner
                    and (not self.hub.dy_owner or self.hub.dy_owner == self.grant.owner))

    def reply(self, event, text):
        check(event.channel in ("qq","dy") and 0 < len(text) <= 500 and event.mid and event.peer)
        check(not hub.inbox._risk(text) and not hub.body.command(text))
        qq_actions._plain(text)
        is_qq = event.channel == "qq"
        account = self.hub.qq if is_qq else self.hub.dy
        check(account == event.account and event.peer == (self.hub.peer if is_qq else self.dy_peer))
        def permit():
            if not (0 <= self.hub.ledger.now()-event.at <= 300):
                return False
            channel = "qq" if is_qq else "dy_dm"
            if (not self.hub.mail(channel,event.peer,event.conversation,event.mid,event.at)
                    or self.hub.silenced(channel)):
                return False
            return self.reply_permitted(event)
        def send(allowed):
            if is_qq:
                return qq_actions.send(self.qq_port,self.qq_token,account,event.peer,text,allowed)
            payload = {"to_user_id": event.peer, "conversation_id": event.conversation,
                       "msg_id":event.mid, "scene":"im_reply_msg", "content":{"msg_type":1,"text":{"text":text}}}
            check(allowed())
            try:
                return post("/im/send/msg/",self.grant,"application/json",json.dumps(payload).encode())["msg_id"]
            except Exception:
                raise Uncertain() from None
        return self._once(event.channel+".reply",account,(event.peer,event.mid),send,permit)

    def interact(self, action, video, public_text=""):
        check(action in ("like","follow","comment") and self.profile and re.fullmatch("[0-9]{15,22}",video))
        check((action=="comment") == bool(public_text) and not hub.inbox._risk(public_text))
        if public_text:
            qq_actions._plain(public_text)
        # Only a recent, accepted observation permits an action on that exact clip.
        def watched():
            ledger = self.hub.ledger
            rid = hub.digest(ledger.key, "dy", self.hub.dy, video)
            with ledger.transaction() as db:
                return bool(db.execute("""select 1 from observation where id=? and scope=?
                        and ts>=? and kind='字幕'""", (rid,self.hub.scopes["dy"],ledger.now()-3600)).fetchone())
        return self._once(action,self.hub.dy,video,lambda permitted:
            douyin_actions.perform(self.profile,self.hub.dy,action,video,public_text,permitted),watched)

    def publish(self, path, caption, sha, *, original=False, public=False):
        grant, account = self.grant, self.hub.dy

        def same_authorization():
            return (self.grant is grant and self.hub.dy == account
                    and _publish_grant(grant, account))

        check(public is True and original is True and same_authorization()
              and self._allowed("publish", account)
              and isinstance(path, Path) and path.is_absolute()
              and isinstance(sha, str) and re.fullmatch("[a-f0-9]{64}", sha)
              and isinstance(caption, str) and 0 < len(caption) <= 1000 and caption.strip()
              and not hub.inbox._risk(caption))

        def snapshot():
            try:
                check(path.is_file() and path.resolve() == path and path.suffix.lower() == ".mp4"
                      and 12 <= path.stat().st_size <= 50_000_000)
                with path.open("rb") as f:
                    media = f.read(50_000_001)
                check(12 <= len(media) <= 50_000_000 and media[4:8] == b"ftyp"
                      and hashlib.sha256(media).hexdigest() == sha)
                return media
            except OSError:
                raise ValueError("作品文件不可用") from None

        snapshot()  # Refuse an invalid source before contacting even the identity endpoint.

        def send(allowed):
            if "user_info" in grant.scopes:
                check(allowed())
                try:
                    form = json.dumps({"open_id": grant.owner, "access_token": grant.token}).encode()
                    owner = post(_USER, grant, "application/json", form)["data"]["open_id"]
                    check(owner == grant.owner)
                except Exception:
                    raise ValueError from None
            media = snapshot()
            boundary = secrets.token_hex(24)
            header = (f'--{boundary}\r\nContent-Disposition: form-data; name="video"; '
                      'filename="original.mp4"\r\nContent-Type: video/mp4\r\n\r\n')
            payload = header.encode() + media + f"\r\n--{boundary}--\r\n".encode()
            del media
            check(allowed())
            try:
                packet = post(_UPLOAD, grant, "multipart/form-data; boundary=" + boundary, payload)
                file_id = _asset(packet["data"]["video"]["video_id"])
            except _Rejected:
                raise ValueError from None
            except Exception:
                # Upload may have reached the platform. Do not deliver it twice.
                raise Uncertain() from None
            del payload
            check(allowed())
            snapshot()  # Cancel creation if the approved source changed during the upload.
            body = json.dumps({"video_id": file_id, "text": caption, "private_status": 0}).encode()
            check(allowed())
            try:
                packet = post(_CREATE, grant, "application/json", body)
                return _asset(packet["data"]["item_id"])
            except _Rejected:
                raise ValueError from None
            except Exception:
                raise Uncertain() from None

        return self._once("publish", account, sha, send, same_authorization)
