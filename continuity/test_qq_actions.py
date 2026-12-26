"""Isolated HTTP loopback tests. No accounts or installed services are needed."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import time
import unittest
from unittest.mock import patch

import qq_actions as qq


def ok(**data):
    return {"status": "ok", "retcode": 0, "data": data}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        fixture = self.server
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        fixture.calls.append((self.path, self.headers.get("Authorization"), payload))
        status, reply = fixture.replies.pop(0)
        if status == -1:
            return
        if status == -2:
            time.sleep(.2)
            return
        body = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/should-never-follow")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class SendTests(unittest.TestCase):
    def setUp(self):
        server = self.server = HTTPServer(("127.0.0.1", 0), Handler)
        server.calls = []
        server.replies = []
        threading.Thread(target=server.serve_forever, args=(.03,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def send(self, **options):
        args = dict(port=self.server.server_port, token="synthetic_token", account="10001",
                    peer="10002", text="这是一条虚构消息。", allowed=lambda: True)
        args.update(options)
        return qq.send(**args)

    def test_signed_in_account_then_exactly_one_plain_message(self):
        for _ in range(2):
            self.server.replies.extend([(200, ok(user_id=10001)), (200, ok(message_id=-701))])
            self.assertEqual(self.send(), "-701")
        self.assertEqual(self.server.calls, [
            ("/get_login_info", "Bearer synthetic_token", {}),
            ("/send_private_msg", "Bearer synthetic_token",
             {"user_id": 10002, "message": "这是一条虚构消息。", "auto_escape": True})
        ] * 2)

    def test_unsafe_or_invalid_never_connect(self):
        for text in ("", "  ", "x" * 501, "1\n2", "\u200b", "a\0b", "[CQ:at,qq=all]",
                     "［ＣＱ：x］", "&#91;CQ:image]", "HTTPS://example.test", "example.org",
                     "127.0.0.1:123", "file:///C:/test", "www.test"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.send(text=text)
        for option in ({"peer": "10001"}, {"peer": "001"}, {"account": "x"}, {"token": ""},
                       {"token": "x\r\nx"}, {"allowed": lambda: False}, {"allowed": lambda: 1}):
            with self.assertRaises(ValueError):
                self.send(**option)
        with patch.object(qq, "HTTPConnection") as connect:
            for port in (0, True, -1, 65536):
                with self.assertRaises(ValueError):
                    self.send(port=port)
            connect.assert_not_called()
        self.assertFalse(self.server.calls)

    def test_login_validation_and_no_redirect(self):
        for response in ((200, ok(user_id=10002)), (302, ok(user_id=10001)),
                         (200, b"bad"), (401, {}), (200, ok(user_id=True))):
            self.server.replies.append(response)
            with self.assertRaises(ValueError):
                self.send()
        self.assertEqual([path for path, *_ in self.server.calls], ["/get_login_info"] * 5)

    def test_permission_revocation_before_submit(self):
        self.server.replies.append((200, ok(user_id="10001")))
        checks = iter((True, False))
        with self.assertRaises(ValueError):
            self.send(allowed=lambda: next(checks))
        self.assertEqual(len(self.server.calls), 1)

    def test_explicit_refusal(self):
        self.server.replies.extend([(200, ok(user_id=10001)),
                                    (200, {"status": "failed", "retcode": 100})])
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(len(self.server.calls), 2)

    def test_uncertain_or_lost_ack_never_retried(self):
        for response in ((200, ok(message_id=0)), (200, ok(message_id=False)),
                         (200, {"status": "async", "retcode": 1}),
                         (200, b'{"status":"ok","retcode":0,"data":{"message_id":1,"message_id":2}}'),
                         (200, ok()), (200, b"x" * 18000), (302, {}), (503, {}), (-1, {})):
            self.server.calls.clear()
            self.server.replies.extend([(200, ok(user_id=10001)), response])
            with self.subTest(status=response[0]), self.assertRaises(qq.Uncertain) as caught:
                self.send()
            self.assertNotIn("synthetic_token", str(caught.exception))
            self.assertEqual(len(self.server.calls), 2)

    def test_send_timeout_not_retried(self):
        self.server.replies.extend([(200, ok(user_id=10001)), (-2, {})])
        with patch.object(qq, "_TIMEOUT", .1), self.assertRaises(qq.Uncertain):
            self.send()
        self.assertEqual(len(self.server.calls), 2)
