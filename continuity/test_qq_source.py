"""Synthetic loopback only. No real client, external endpoints or account data."""
import hmac
from http.client import HTTPConnection
import json
import time
import unittest

import qq_source as qq


KEY = b"fixture-only-never-deploy"


class QQTest(unittest.TestCase):
    def setUp(self):
        self.accepted = []
        self.event = dict(post_type="message", message_type="private", sub_type="friend",
                          self_id=10001, user_id=10002, time=int(time.time()),
                          message_id=-76, message="你好！", sender={"user_id": 10002})
        self.server = qq.serve(0, "10001", ["10002"], KEY, self.store)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def store(self, *event):
        if event[2] == "模拟暂时写入失败":
            raise RuntimeError("internal fixture")
        self.accepted.append(event)
        return {"reply": "never send"}

    def request(self, event=None, *, key=KEY, body=None, path="/", extra=None, method="POST"):
        if body is None:
            body = json.dumps(self.event if event is None else event, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json; charset=UTF-8", "X-Self-ID": "10001"}
        if key:
            headers["X-Signature"] = "sha1=" + hmac.digest(key, body, "sha1").hex()
        headers.update(extra or {})
        addr, port = self.server.server_address
        self.assertEqual(addr, "127.0.0.1")
        client = HTTPConnection(addr, port, timeout=5)
        try:
            client.request(method, path, body, headers)
            response = client.getresponse()
            self.assertEqual(response.read(), b"")
            return response.status
        finally:
            client.close()

    def test_text_only_no_actions(self):
        self.assertEqual(self.request(), 204)
        segments = [{"type": "text", "data": {"text": s}} for s in ("醒", "醒")]
        self.assertEqual(self.request(dict(self.event, message=segments, message_id="8")), 204)
        self.assertEqual(self.accepted, [
            ("10002", "-76", "你好！", self.event["time"]),
            ("10002", "8", "醒醒", self.event["time"])])

    def test_account_scope_and_time(self):
        for patch in (dict(post_type="message_sent"), dict(message_type="group"),
                      dict(sub_type="group"), dict(sub_type="other"), dict(group_id=9),
                      dict(user_id=10001), dict(user_id=10003, sender={}),
                      dict(self_id=10003), dict(sender={"user_id": 10003}),
                      dict(time=self.event["time"] - 301), dict(time=self.event["time"] + 90),
                      dict(message_id=True), dict(message_id="x"), dict(time=0)):
            with self.subTest(patch=patch):
                self.assertEqual(self.request(dict(self.event, **patch)), 400)
        self.assertEqual(self.accepted, [])

    def test_nontext_and_limits(self):
        for text in ("", " ", "x\x00", "[CQ:image,file=1]", "a" * (qq.MAX_TEXT + 1),
                     [], [{"type": "text", "data": {"text": "嗨"}},
                          {"type": "image", "data": {"file": "x"}}]):
            self.assertEqual(self.request(dict(self.event, message=text)), 400)
        self.assertEqual(self.request(dict(self.event, raw_message="[CQ:record]")), 400)
        # Oversize requests must be rejected from the headers alone. A client
        # still writing a large body can observe WinError 10053 instead of 413.
        self.assertEqual(self.request(body=b"",extra={"Content-Length":str(qq.MAX_BYTES+1)}),413)
        self.assertEqual(self.accepted, [])

    def test_signed_bytes_only(self):
        self.assertEqual(self.request(key=None), 403)
        self.assertEqual(self.request(key=b"wrong"), 403)
        self.assertEqual(self.request(extra={"X-Self-ID": "10009"}), 403)
        self.assertEqual(self.request(extra={"Content-Type": "text/plain"}), 400)
        self.assertEqual(self.request(path="/api"), 404)
        self.assertGreaterEqual(self.request(method="GET"), 400)
        self.assertEqual(self.request(body=b"\xff"), 400)
        body = json.dumps(self.event).encode()
        self.assertEqual(self.request(body=b'{"user_id": 1,' + body[1:]), 400)
        self.assertEqual(self.accepted, [])

    def test_failed_commit_does_not_ack_and_listener_recovers(self):
        self.assertEqual(self.request(dict(self.event, message="模拟暂时写入失败")), 503)
        self.assertEqual(self.request(), 204)
        self.assertEqual(len(self.accepted), 1)

    def test_early_reject_does_not_wait_for_body_or_block_next_message(self):
        client = HTTPConnection(*self.server.server_address, timeout=1)
        try:
            client.putrequest("POST", "/")
            client.putheader("Content-Type", "application/json")
            client.putheader("Content-Length", str(qq.MAX_BYTES))
            client.endheaders()
            # Missing signature, no body. The server must reject on headers
            # alone. Keep this socket open until the next request completes.
            with client.sock.makefile("rb") as stream:
                self.assertIn(b" 403 ", stream.readline(512))
                self.assertEqual(self.accepted, [])
                self.assertEqual(self.request(), 204)
                self.assertEqual(len(self.accepted), 1)
        finally:
            client.close()

    def test_rejections_delivered_with_in_flight_body(self):
        for _ in range(12):
            self.assertEqual(self.request(extra={"X-Self-ID": "10009"}), 403)
            self.assertEqual(self.request(key=None, body=b"z"*qq.MAX_BYTES), 403)
            self.assertEqual(self.request(extra={"Content-Type": "text/plain"}), 400)
            self.assertEqual(self.request(path="/api"), 404)
            self.assertEqual(self.request(method="GET"), 501)
        self.assertEqual(self.accepted, [])

    def test_no_open_configuration(self):
        for peers, key in (([], KEY), (["10001"], KEY), (["*"], KEY), (["10002"], b"")):
            with self.assertRaises(ValueError):
                qq.serve(0, "10001", peers, key, self.store)


if __name__ == "__main__":
    unittest.main()
