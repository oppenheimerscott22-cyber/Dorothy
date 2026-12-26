"""One confirmed private text per call. Never follow redirects or retry a send."""
from contextlib import closing
from http.client import HTTPConnection
import html
import json
import re
import unicodedata
from typing import Callable


_TIMEOUT = 3.0
_MAX_RESPONSE = 16 * 1024
_ERROR = "QQ 私聊未发送，请核对授权、专号和本机接口。"
_UNKNOWN = "QQ 私聊结果未确认，请在客户端核对，勿重复发送。"
_LINK = re.compile(
    r"(?i)(?:[a-z][a-z0-9+.-]*://|//|\\\\|(?:https?|mailto|data|tel|file|mqqapi|javascript):"
    r"|www\.|localhost[:/]|[\w-]+\.(?:[a-z]{2,63}|xn--[\w-]+|中国|公司|网络|网址)"
    r"|(?:[0-9]{1,3}\.){3}[0-9]{1,3})"
)


class Uncertain(Exception):
    """Submission may have happened. Never enqueue an automatic retry."""


class _Refused(Exception):
    pass


def _require(ok):
    if not ok:
        raise ValueError


def _id(value):
    _require(type(value) is str and re.fullmatch(r"[1-9][0-9]{0,18}", value))
    _require(int(value) < 2**63)


def _plain(text):
    _require(type(text) is str and 0 < len(text) <= 500 and text.strip())
    folded = unicodedata.normalize("NFKC", html.unescape(text))
    for value in (text, folded):
        _require(not any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp")
                         for c in value))
    compact = "".join(folded.split())
    _require("[cq:" not in compact.casefold() and not _LINK.search(compact))


def _unique(pairs):
    values = dict(pairs)
    _require(len(values) == len(pairs))
    return values


def _result(response):
    if response.status in (400, 401, 403, 404, 406):
        raise _Refused
    _require(response.status == 200 and response.getheader("Content-Encoding") is None)
    lengths = response.headers.get_all("Content-Length", [])
    if lengths:
        _require(len(lengths) == 1 and response.getheader("Transfer-Encoding") is None)
        _require(re.fullmatch("[1-9][0-9]{0,5}", lengths[0]) and int(lengths[0]) <= _MAX_RESPONSE)
    raw = response.read(_MAX_RESPONSE + 1)
    _require(len(raw) <= _MAX_RESPONSE and (not lengths or int(lengths[0]) == len(raw)))
    packet = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                        parse_constant=lambda _: _require(False))
    _require(type(packet) is dict and type(packet["retcode"]) is int)
    if packet["status"] == "failed" and packet["retcode"] not in (0, 1):
        raise _Refused
    _require(packet["status"] == "ok" and packet["retcode"] == 0 and type(packet["data"]) is dict)
    return packet["data"]


def send(port: int, token: str, account: str, peer: str, text: str,
         allowed: Callable[[], bool]) -> str:
    """Use the dedicated local OneBot HTTP port, not the incoming webhook."""
    submitted = False
    try:
        _require(type(port) is int and 1024 <= port <= 65535)
        _require(type(token) is str and re.fullmatch(r"[!-~]{1,512}", token))
        _id(account)
        _id(peer)
        _require(peer != account)
        _plain(text)
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + token}
        payload = json.dumps({"user_id": int(peer), "message": text, "auto_escape": True},
                             ensure_ascii=False).encode("utf-8")
        _require(allowed() is True)
        # http.client uses a direct connection, no ambient proxy or redirect handler.
        with closing(HTTPConnection("127.0.0.1", port, timeout=_TIMEOUT)) as conn:
            conn.request("POST", "/get_login_info", body=b"{}", headers=headers)
            with conn.getresponse() as response:
                owner = _result(response)["user_id"]
            _require(type(owner) in (int, str) and str(owner) == account)
            if conn.sock is None:
                conn.connect()
            _require(allowed() is True)
            submitted = True
            conn.request("POST", "/send_private_msg", body=payload, headers=headers)
            with conn.getresponse() as response:
                mid = _result(response)["message_id"]
            _require(type(mid) in (int, str) and re.fullmatch(r"-?[1-9][0-9]{0,9}", str(mid)))
            _require(-(2**31) <= int(mid) < 2**31)
            return str(mid)
    except _Refused:
        raise ValueError(_ERROR) from None
    except Exception:
        if submitted:
            raise Uncertain(_UNKNOWN) from None
        raise ValueError(_ERROR) from None
