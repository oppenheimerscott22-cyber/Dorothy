"""Experimental signed, inbound-only Douyin IM for one explicitly linked peer.
There is no listener until the caller starts serve(). No persistent state or logs.
"""

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
import threading
import time
import unicodedata


PATH = "/douyin/webhook"
_LIMIT = 32768
_MAX_TEXT = 1000
_ID = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_OPAQUE = re.compile(r"@?[A-Za-z0-9+/_-]{1,510}={0,2}")


def _require(condition):
    if not condition:
        raise ValueError("无效抖音回调")


def _object(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs))
    return obj


def _invalid(_):
    raise ValueError


def _receipt(event, client_key, account, peer, now_ms):
    """Parse a verified event. A skipped event never reaches the resident mailbox."""
    _require(isinstance(event, dict))
    kind = event.get("event")
    c = event.get("content")
    _require(isinstance(c, dict))
    if kind == "verify_webhook":
        # Official callback validation also documents an empty client_key.
        n = c.get("challenge")
        _require(event.get("client_key") in ("", client_key)
                 and type(n) is int and 0 <= n < 2**63)
        return json.dumps({"challenge": n}, separators=(",", ":")).encode("ascii"), None
    _require(event.get("client_key") == client_key)
    if (kind != "im_receive_msg" or event.get("from_user_id") != peer
            or event.get("to_user_id") != account
            or type(c.get("conversation_type")) is not int or c["conversation_type"] != 1
            or c.get("message_type") != "text" or c.get("source", "") != ""):
        return b"{}", None

    # Prefer the explicit documented private-chat code (1) over the inconsistent
    # example showing 2. Avoid mixing forwarded media/cards with direct speech.
    _require(set(c) <= {"conversation_short_id", "server_message_id", "conversation_type",
                        "message_type", "source", "create_time", "user_infos", "index", "text"})
    users = c.get("user_infos", [])
    _require(isinstance(users, list) and len(users) <= 2)
    for user in users:
        _require(isinstance(user, dict) and user.get("open_id") in (account, peer))
    ts = c.get("create_time")
    _require(type(ts) is int and 10**12 <= ts < 10**13)
    if not -30000 <= now_ms - ts <= 300000:
        return b"{}", None
    conversation, message = c.get("conversation_short_id"), c.get("server_message_id")
    for key in (conversation, message):
        _require(isinstance(key, str) and _OPAQUE.fullmatch(key))
    text = c.get("text")
    _require(isinstance(text, str) and 0 < len(text) <= _MAX_TEXT and text.strip())
    _require(all(ch in "\r\n\t" or unicodedata.category(ch) not in ("Cs", "Cc", "Cf")
                 for ch in text))
    return b"{}", (peer, conversation, message, text, ts // 1000)


def _endpoint(client_key, secret, account, peer, accept):
    _require(all(isinstance(v, str) and _ID.fullmatch(v) for v in (client_key, account, peer)))
    _require(account != peer and isinstance(secret, bytes) and 0 < len(secret) <= 1024
             and callable(accept))

    def receive(signature, raw):
        if not isinstance(raw, bytes) or not 0 < len(raw) <= _LIMIT:
            return 413, b"{}"
        if not isinstance(signature, str) or not re.fullmatch("[a-f0-9]{40}", signature):
            return 403, b"{}"
        # Implement the platform protocol over exact bytes; never reserialize the body.
        expected = hashlib.sha1(secret + raw).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return 403, b"{}"
        try:
            event = json.loads(raw.decode("utf8"), object_pairs_hook=_object, parse_constant=_invalid)
            reply, record = _receipt(event, client_key, account, peer, time.time_ns() // 1000000)
        except (ValueError, RecursionError, OverflowError, TypeError):
            return 400, b"{}"
        if record is not None:
            try:
                accept(*record)
            except Exception:
                # No trace or message echo. The host must deduplicate platform retries.
                return 503, b"{}"
        return 200, reply

    return receive


class _PrivateServer(HTTPServer):
    allow_reuse_address = False

    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(2)
        return conn, addr

    def handle_error(self, request, client_address):
        pass


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_error(self, code, *args, **kwargs):
        self._reply(code, b"{}")

    def _reply(self, code, body):
        self.close_connection = True
        self.send_response_only(code)
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        headers = self.headers
        if self.path != PATH:
            return self._reply(404, b"{}")
        if (headers.defects or any(x in headers for x in (
                "Transfer-Encoding", "Content-Encoding", "Expect"))
                or any(len(headers.get_all(x, [])) != 1 for x in (
                    "Content-Type", "Content-Length", "X-Douyin-Signature"))
                or not re.fullmatch(r'application/json(?:\s*;\s*charset="?utf-8"?)?',
                                    headers["Content-Type"], re.I)
                or not re.fullmatch(r"[1-9][0-9]{0,4}", headers["Content-Length"])):
            return self._reply(400, b"{}")
        size = int(headers["Content-Length"])
        if size > _LIMIT:
            return self._reply(413, b"{}")
        raw = self.rfile.read(size)
        if len(raw) != size:
            return self._reply(400, b"{}")
        self._reply(*self.server.receive(headers["X-Douyin-Signature"], raw))


def serve(port: int, client_key: str, secret: bytes, account: str, peer: str, accept):
    """Start one loopback-only receiver; caller owns shutdown() then server_close()."""
    _require(type(port) is int and 1024 <= port <= 65535)
    receive = _endpoint(client_key, secret, account, peer, accept)
    server = _PrivateServer(("127.0.0.1", port), _Handler)
    server.receive = receive
    try:
        threading.Thread(target=server.serve_forever, args=(0.2,), daemon=True,
                         name="Dorothy-Douyin-Inbox").start()
    except Exception:
        server.server_close()
        raise
    return server
