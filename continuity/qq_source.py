"""Read-only OneBot v11 friend messages. No outgoing actions or chat engine."""
import hmac
import json
import re
import socket
import threading
import time
import unicodedata
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Callable


MAX_BYTES = 32768
MAX_TEXT = 2000


def _check(ok):
    if not ok:
        raise ValueError("invalid private event")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _check(key not in result)
        result[key] = value
    return result


def _account(value):
    _check(type(value) in (int, str) and re.fullmatch(r"[1-9][0-9]{0,18}", str(value)))
    return str(value)


def _text(value):
    if type(value) is list:
        _check(0 < len(value) <= 32)
        parts = []
        for segment in value:
            _check(type(segment) is dict and segment["type"] == "text")
            data = segment["data"]
            _check(type(data) is dict and type(data["text"]) is str)
            parts.append(data["text"])
        value = "".join(parts)
    _check(type(value) is str and len(value) <= MAX_TEXT and value.strip())
    _check(not any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\t\n\r"
                   for c in value))
    _check("[cq:" not in unicodedata.normalize("NFKC", value).casefold())
    return value


def _parse(raw, account, peers):
    msg = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                     parse_constant=lambda _: _check(False))
    _check(type(msg) is dict and msg["post_type"] == "message"
           and msg["message_type"] == "private" and msg["sub_type"] == "friend"
           and "group_id" not in msg and _account(msg["self_id"]) == account)
    peer = _account(msg["user_id"])
    sender = msg.get("sender", {})
    _check(peer in peers and peer != account and type(sender) is dict
           and _account(sender.get("user_id", peer)) == peer)
    ts, mid = msg["time"], msg["message_id"]
    now = int(time.time())
    _check(type(ts) is int and now - 300 <= ts <= now + 30)
    _check(type(mid) in (int, str) and re.fullmatch(r"0|-?[1-9][0-9]{0,18}", str(mid)))
    if "raw_message" in msg:
        _text(msg["raw_message"])
    return peer, str(mid), _text(msg["message"]), ts


class _Server(HTTPServer):
    # Single writer, no unlimited thread pool, no printing exceptions or messages.
    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(3)
        return conn, addr

    def handle_error(self, request, client_address):
        pass


def serve(port: int, account: str, peers: list[str], secret: bytes,
          accept: Callable[[str, str, str, int], None]) -> HTTPServer:
    """accept persists or deduplicates one observation; raise on storage failure."""
    _check(type(port) is int and 0 <= port <= 65535 and callable(accept))
    _check(type(secret) is bytes and len(secret.strip()) >= 16)
    _check(type(account) is str and _account(account) and type(peers) is list
           and peers and all(type(p) is str for p in peers))
    allowed = frozenset(_account(p) for p in peers)
    _check(account not in allowed)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _empty(self, status):
            self.close_connection = True
            self.send_response_only(status)
            self.send_header("Connection", "close")
            self.send_header("Content-Length", "0")
            self.end_headers()
            if status >= 400:
                # A Windows close with an unread request body can reset the
                # connection before the client sees the rejection. Send the
                # response first. Discard at most one event, for at most 50 ms;
                # never parse it, wait on a declared length or call accept().
                try:
                    self.wfile.flush()
                    self.connection.shutdown(socket.SHUT_WR)
                    deadline = time.monotonic() + 0.05
                    remaining = MAX_BYTES
                    while remaining and (wait := deadline - time.monotonic()) > 0:
                        self.connection.settimeout(wait)
                        block = self.connection.recv(min(remaining, 8192))
                        if not block:
                            break
                        remaining -= len(block)
                except OSError:
                    # Already disconnected. The decision was made above.
                    return

        def send_error(self, code, message=None, explain=None):
            self._empty(code)

        def do_POST(self):
            if self.path != "/" or self.client_address[0] != "127.0.0.1":
                return self._empty(404)
            h = self.headers
            if ("Transfer-Encoding" in h or "Content-Encoding" in h
                    or len(h.get_all("Content-Type", [])) != 1
                    or h.get_content_type() != "application/json"
                    or len(h.get_all("Content-Length", [])) != 1
                    or not re.fullmatch("[1-9][0-9]{0,7}", h["Content-Length"])):
                return self._empty(400)
            size = int(h["Content-Length"])
            if size > MAX_BYTES:
                return self._empty(413)
            if (len(h.get_all("X-Signature", [])) != 1
                    or not re.fullmatch("sha1=[0-9a-f]{40}", h["X-Signature"])
                    or h.get_all("X-Self-ID", [account]) != [account]):
                return self._empty(403)
            raw = self.rfile.read(size)
            expected = "sha1=" + hmac.digest(secret, raw, "sha1").hex()
            if len(raw) != size or not hmac.compare_digest(expected, h["X-Signature"]):
                return self._empty(403)
            try:
                args = _parse(raw, account, allowed)
            except (ValueError, KeyError, TypeError, RecursionError):
                return self._empty(400)
            try:
                accept(*args)
            except Exception:
                return self._empty(503)
            self._empty(204)

    server = _Server(("127.0.0.1", port), Handler)
    try:
        threading.Thread(target=server.serve_forever, args=(0.1,),
                         name="Dorothy-QQ-receive", daemon=True).start()
    except Exception:
        server.server_close()
        raise
    return server
