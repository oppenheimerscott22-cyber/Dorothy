"""Synthetic in-memory envelopes and HTTP streams only; never open sockets."""

from contextlib import redirect_stderr
import hashlib
from io import BytesIO, StringIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import dy_inbox as dy

NOW = 1760000000333
SECRET = b"synthetic-secret"


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf8")


def sign(raw):
    return hashlib.sha1(SECRET + raw).hexdigest()


class Inbox(unittest.TestCase):
    def setUp(self):
        self.accept = Mock()
        self.endpoint = dy._endpoint("fixture", SECRET, "owner", "friend", self.accept)
        self.payload = {"event": "im_receive_msg", "client_key": "fixture",
                        "from_user_id": "friend", "to_user_id": "owner",
                        "content": {"conversation_type": 1, "message_type": "text",
                                    "conversation_short_id": "@test/c+==", "server_message_id": "@msg==",
                                    "text": "窗台上有薄荷。", "create_time": NOW}}
        timer = patch.object(dy.time, "time_ns", return_value=NOW * 10**6)
        timer.start()
        self.addCleanup(timer.stop)

    def call(self, obj):
        raw = encode(obj)
        return self.endpoint(sign(raw), raw)

    def test_verified_private_text_and_opaque_ids(self):
        self.assertEqual(self.call(self.payload), (200, b"{}"))
        self.accept.assert_called_once_with("friend", "@test/c+==", "@msg==", "窗台上有薄荷。", NOW // 1000)

    def test_challenge_is_signed_control_not_mail(self):
        data = dict(client_key="", event="verify_webhook", content={"challenge": 12345})
        self.assertEqual(self.call(data), (200, b'{"challenge":12345}'))
        self.assertEqual(self.endpoint(None, encode(data))[0], 403)
        self.assertEqual(self.call(dict(data, content={"challenge": True}))[0], 400)
        self.accept.assert_not_called()

    def test_exact_bytes_only(self):
        raw = encode(self.payload)
        for bad in ("", "0" * 40, sign(raw+b" "), sign(raw).upper(), "★" * 40):
            self.assertEqual(self.endpoint(bad, raw)[0], 403)
        for bad in (b'{"event":0,' + raw[1:], b"\xff", b'{}{}', b"[]", b"null", b"NaN"):
            self.assertEqual(self.endpoint(sign(bad), bad)[0], 400)
        self.accept.assert_not_called()

    def test_not_direct_human_message(self):
        for k, v in (("event", "im_send_msg"), ("event", "im_group_receive_msg"),
                     ("from_user_id", "unknown"), ("to_user_id", "wrong"), ("client_key", "wrong")):
            self.call(dict(self.payload, **{k: v}))
        for k, v in (("conversation_type", 2), ("conversation_type", True),
                     ("conversation_type", "1"), ("message_type", "other"),
                     ("message_type", "image"), ("source", "bot"), ("attachment", "x"),
                     ("user_infos", [{"open_id": "other"}]), ("create_time", NOW - 300001),
                     ("create_time", NOW + 30001), ("create_time", NOW // 1000),
                     ("create_time", float(NOW)), ("text", "hi\0"), ("text", "\t"),
                     ("text", "X" * 1001), ("text", {}), ("server_message_id", ""),
                     ("conversation_short_id", "line\nbreak")):
            self.call(dict(self.payload, content={**self.payload["content"], k: v}))
        self.accept.assert_not_called()

    def test_failed_mailbox_is_retryable_without_echo(self):
        self.accept.side_effect = ValueError("fixture-private")
        self.assertEqual(self.call(self.payload), (503, b"{}"))

    def request(self, path=dy.PATH, extra="", method="POST", raw=None):
        raw = raw if raw is not None else encode(self.payload)
        request = (f"{method} {path} HTTP/1.1\r\nContent-Type: application/json; charset=utf-8\r\n"
                   f"Content-Length: {len(raw)}\r\nX-Douyin-Signature: {sign(raw)}\r\n"
                   f"{extra}\r\n").encode("ascii") + raw
        stream = Mock()
        stream.makefile.return_value = BytesIO(request)
        written = BytesIO()
        stream.sendall.side_effect = written.write
        capture = StringIO()
        with redirect_stderr(capture):
            dy._Handler(stream, ("127.0.0.1", 0), SimpleNamespace(receive=self.endpoint))
        self.assertEqual(capture.getvalue(), "")
        return written.getvalue()

    def test_synthetic_http(self):
        self.assertIn(b"200 OK", self.request())
        self.accept.assert_called_once()

    def test_reject_duplicate_or_ambiguous_headers(self):
        for extra in ("Content-Length: 0\r\n", "X-Douyin-Signature: other\r\n",
                      "Content-Encoding: gzip\r\n", "Transfer-Encoding: chunked\r\n"):
            self.assertIn(b"400 Bad Request", self.request(extra=extra))
        self.assertIn(b"404 Not Found", self.request(path="/"))
        self.assertIn(b"501", self.request(method="GET"))
        self.assertIn(b"413", self.request(raw=b"A" * 32769))
        self.accept.assert_not_called()

    def test_explicit_loopback_only_and_bad_config(self):
        with patch.object(dy, "_PrivateServer") as server, patch.object(dy.threading, "Thread") as thread:
            for bad in (0, 65536, True):
                with self.assertRaises(ValueError):
                    dy.serve(bad, "app", SECRET, "a", "b", self.accept)
            with self.assertRaises(ValueError):
                dy.serve(8000, "app", SECRET, "a", "a", self.accept)
            server.assert_not_called()
            listener = dy.serve(19001, "app", SECRET, "a", "b", self.accept)
            server.assert_called_once_with(("127.0.0.1", 19001), dy._Handler)
            thread.return_value.start.assert_called_once()
            self.assertIs(listener, server.return_value)
