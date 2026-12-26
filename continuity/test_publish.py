"""Publication protocol tests: synthetic HTTPS replies only, no account or network."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import time
import unittest
from unittest.mock import MagicMock, patch

import operations as ops


def packet(**values):
    return {"data": {"error_code": 0, **values}, "extra": {"error_code": 0, "sub_error_code": 0}}


UPLOAD = packet(video={"video_id": "@fresh/r+==", "width": 720})
CREATED = packet(item_id="@new/work+==", video_id="7215132967188972345")


class Publication(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.path = root / "private-name.mp4"
        self.original = b"\x00\x00\x00\x20ftypTEST"
        self.path.write_bytes(self.original)
        self.sha = sha256(self.original).hexdigest()
        self.grant = ops.Grant("dedicated", "owner_id", "act.test-not-a-token",
                               frozenset(["video.create.bind"]), time.time() + 600)
        self.hub = SimpleNamespace(dy="dedicated", allowed=lambda: True,
                                   ledger=ops.hub.Ledger(root/"ledger", b"X"*32))
        self.session = ops.Session(self.hub, frozenset(["publish"]), grant=self.grant, armed=True)
        fake = patch.object(ops, "HTTPSConnection")
        self.https = fake.start()
        self.addCleanup(fake.stop)
        self.conn = self.https.return_value
        self.replies = [UPLOAD, CREATED]

        def answer():
            response = MagicMock()
            response.__enter__.return_value = response
            response.status = 200
            value = self.replies.pop(0)
            if callable(value):
                value = value()
            if isinstance(value, Exception):
                raise value
            response.read.return_value = value if isinstance(value, bytes) else json.dumps(value).encode()
            return response

        self.conn.getresponse.side_effect = answer

    def submit(self):
        return self.session.publish(self.path, "河边的一朵花", self.sha, public=True, original=True)

    def test_multipart_and_creation_receipt(self):
        self.assertEqual(self.submit(), "@new/work+==")
        up, create = self.conn.request.call_args_list
        self.assertEqual(up.args, ("POST", ops._UPLOAD + "?open_id=owner_id"))
        self.assertEqual(create.args, ("POST", ops._CREATE + "?open_id=owner_id"))
        self.assertEqual(up.kwargs["headers"]["access-token"], self.grant.token)
        self.assertIn(b'name="video"', up.kwargs["body"])
        self.assertNotIn(b"private-name", up.kwargs["body"])
        self.assertIn(self.original, up.kwargs["body"])
        self.assertEqual(json.loads(create.kwargs["body"]),
                         dict(video_id="@fresh/r+==", text="河边的一朵花", private_status=0))

    def owner_info(self, value):
        self.session.grant = replace(self.grant, scopes=self.grant.scopes | {"user_info"})
        self.replies.insert(0, {"err_no": 0, "data": {"error_code": "0", "open_id": value}})

    def test_bound_open_id_and_token(self):
        self.owner_info("owner_id")
        self.assertEqual(self.submit(), "@new/work+==")
        request = self.conn.request.call_args_list[0]
        self.assertEqual(request.args, ("POST", "/oauth/userinfo/"))
        self.assertEqual(request.kwargs["headers"]["Content-Type"], "application/json")
        self.assertEqual(json.loads(request.kwargs["body"]),
                         {"open_id": "owner_id", "access_token": self.grant.token})

    def test_wrong_authorization_subject(self):
        self.owner_info("other")
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(self.conn.request.call_count, 1)

    def test_invalid_grants_make_no_requests(self):
        for overrides in (dict(expires=time.time() + 30), dict(expires=float("inf")),
                          dict(handle="someone"), dict(scopes=frozenset(["video.create"])),
                          dict(scopes="video.create.bind"), dict(token="bus_act.not-allowed"),
                          dict(token="clt.not-allowed")):
            self.session.grant = replace(self.grant, **overrides)
            with self.assertRaises(ValueError):
                self.submit()
        self.https.assert_not_called()

    def test_file_changed_before_validation(self):
        self.owner_info("owner_id")
        self.path.write_bytes(self.original + b"!")
        with self.assertRaises(ValueError):
            self.submit()
        self.https.assert_not_called()

    def test_file_changed_during_upload(self):
        def change():
            self.path.write_bytes(self.original + b"!")
            return UPLOAD
        self.replies[0] = change
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(self.conn.request.call_count, 1)

    def test_grant_changed_during_upload(self):
        def change():
            self.session.grant = replace(self.grant, owner="another-id")
            return UPLOAD
        self.replies[0] = change
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(self.conn.request.call_count, 1)

    def test_expiry_during_upload(self):
        now = time.time()
        with patch.object(ops.time, "time", return_value=now) as clock:
            def advance():
                clock.return_value = now + 599
                return UPLOAD
            self.replies[0] = advance
            with self.assertRaises(ValueError):
                self.submit()
        self.assertEqual(self.conn.request.call_count, 1)

    def test_no_replay_on_failed_upload_receipt(self):
        self.replies[0] = TimeoutError()
        with self.assertRaises(ops.Uncertain):
            self.submit()
        self.session.blocked.clear()
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(self.conn.request.call_count, 1)

    def test_explicit_expiry_rejection(self):
        self.replies[1] = packet(error_code=28001008)
        with self.assertRaises(ValueError):
            self.submit()
        self.assertFalse(self.session.blocked)

    def test_never_take_plain_video_id_as_creation_ack(self):
        self.replies[1] = packet(video_id="7215132967188972345")
        with self.assertRaises(ops.Uncertain):
            self.submit()
        self.assertIn(self.hub.dy, self.session.blocked)

    def test_reject_ambiguous_acks(self):
        for broken in (packet(item_id="<nil>"), packet(item_id="  "), packet(item_id=14),
                       packet(item_id="a", open_id="another"), packet(item_id="a", private_status=1),
                       dict(CREATED, extra=dict(error_code=0, sub_error_code=5)),
                       dict(CREATED, err_no=55), b'{"data":{},"data":{"item_id":"d","error_code":0}}'):
            self.replies = [broken]
            with self.assertRaises((ValueError, KeyError)):
                ops.post(ops._CREATE, self.grant, "application/json", b"{}")
