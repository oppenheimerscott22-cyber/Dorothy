"""End-to-end public cycles in a disposable ledger; no browser or real network."""
from contextlib import ExitStack
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import patch

import hub
import operations as ops
import public_watch as pw


FIRST = "长江流域的河道在丰水期会明显变宽，滩地被淹没。"
SECOND = "长江流域的河道在丰水期会明显变宽，河岸柳叶迎风摇动。"
THIRD = "长江流域的河道在丰水期会明显变宽，轮渡靠近码头。"
COMMENT = "长江流域的河道在丰水期真壮观。"
PRIVATE = "我今天把旧笔记本装进了行李箱。"
VID = 7350000000000000000


class CycleTest(unittest.TestCase):
    def setUp(self):
        s = ExitStack()
        self.addCleanup(s.close)
        self.root = Path(s.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.now = int(time.time())
        self.state = hub.State("a"*32, 1, "测试", "甲", 0, False, .9)
        self.read = s.enter_context(patch.object(hub, "state", return_value=self.state))
        self.ledger = hub.Ledger(self.root/"cache", b"L"*32, lambda: self.now)
        self.source = self.root/"test.mp4"
        self.source.write_bytes(b"\0\0\0 ftypTEST")
        self.cfg = dict(root=str(self.root), uid=self.state.uid, contact=1,
                        douyin="test_account", dy_peer="test_peer", dy_reply=True,
                        lease="8"*32, consent="V5F", public_consent="V5F.1",
                        watch=True, public_actions=["like"])
        self.person = hub.Hub(self.root, self.ledger, self.cfg)
        self.person.pulse()
        self.report = []
        self.text = FIRST
        self.vid = VID
        # Isolate every I/O boundary; use the real policy, feedback, DB and guards.
        self.net = s.enter_context(patch.object(socket.socket, "connect",
                                               side_effect=AssertionError("unexpected network")))
        self.browser = s.enter_context(patch.object(pw.douyin_source, "watch", side_effect=self.watch))
        self.click = s.enter_context(patch.object(ops.douyin_actions, "perform", return_value="ack"))
        self.post = s.enter_context(patch.object(ops, "post", side_effect=self.response))
        self.draw = s.enter_context(patch.object(pw.policy, "_RANDOM"))
        self.draw.choices.side_effect = lambda options, **kw: [options[0]]
        self.seal()

    def tearDown(self):
        self.net.assert_not_called()

    def seal(self, **overrides):
        data = {**self.cfg, **overrides}
        path = self.person.alive.parent/"preferences.dpapi"
        path.write_bytes(hub.vault(json.dumps(data).encode()))

    def watch(self, profile, account, allowed, emit):
        self.assertTrue(allowed())
        self.assertEqual(account, self.cfg["douyin"])
        emit(str(self.vid), "", self.text)
        return 1

    def response(self, path, grant, kind, body):
        if path == "/im/send/msg/":
            return {"msg_id": "mock-private"}
        return {ops._USER: {"data": {"open_id": self.cfg["pub_owner"]}},
                ops._UPLOAD: {"data": {"video": {"video_id": "mock-upload"}}},
                ops._CREATE: {"data": {"item_id": "mock-created"}}}[path]

    def configure(self, action):
        self.cfg["public_actions"] = [action]
        if action == "publish":
            self.cfg.update(work=pw.approve(self.source, COMMENT), pub_owner="sample-owner",
                            pub_expiry=self.now+86400, pub_token="synthetic-publish", watch=False)
        elif action == "comment":
            self.cfg["comment_lines"] = pw.comments("窗台上的花开了。\n" + COMMENT)
        self.seal()
        self.person = hub.Hub(self.root, self.ledger, self.cfg)

    def cycle(self):
        return pw.cycle(self.person, self.root if self.cfg["watch"] else None,
                        self.cfg, self.report.append)

    def advance(self, text=SECOND):
        self.now += 3601
        self.text = text
        self.vid += 1
        # Ledger time advances by a simulated hour; lease freshness uses wall time.
        os.utime(self.person.alive, None)

    def preview(self, action, rating=1):
        self.configure(action)
        self.assertEqual(self.cycle(), "preview")
        self.click.assert_not_called()
        self.post.assert_not_called()
        (rid, label), = pw.history(self.person)
        self.assertIn("本地预演", label)
        self.assertNotIn(COMMENT, label)
        self.assertNotIn(FIRST, label)
        self.assertTrue(pw.feedback(self.person, rid, rating))
        self.assertFalse(pw.feedback(self.person, rid, -rating))
        self.advance()

    def private(self, fail=False):
        self.assertEqual(self.person.verified_dm("test_peer", "c1", "m1", PRIVATE, self.now), "暂存")
        event = ops.Event("dy", self.person.dy, self.person.dy_peer, "m1", self.now, "c1")
        grant = ops.Grant(self.person.dy, "test_owner", "synthetic-direct",
                          frozenset(["im.direct_message"]), self.now+3600)
        private = ops.Session(self.person, frozenset(["dy.reply"]), grant=grant,
                              dy_peer=self.person.dy_peer, armed=True)
        if fail:
            self.post.side_effect = TimeoutError()
            with self.assertRaises(ops.Uncertain):
                private.reply(event, "今天旅途顺利吗？")
        else:
            self.assertEqual(private.reply(event, "今天旅途顺利吗？"), "mock-private")

    def test_like(self):
        self.preview("like")
        self.assertEqual(self.cycle(), "ack")
        self.assertEqual(self.click.call_args.args[2:5], ("like", str(self.vid), ""))
        self.assertEqual(self.cycle(), "idle")
        self.click.assert_called_once()

    def test_follow(self):
        self.preview("follow")
        self.assertEqual(self.cycle(), "ack")
        self.assertEqual(self.click.call_args.args[2:5], ("follow", str(self.vid), ""))

    def test_only_approved_comment(self):
        self.preview("comment")
        self.private()
        self.assertEqual(self.cycle(), "ack")
        self.assertEqual(self.click.call_args.args[2:5], ("comment", str(self.vid), COMMENT))
        self.assertNotEqual(COMMENT, self.text)
        self.assertNotIn(PRIVATE, str(pw.history(self.person)))
        self.advance(THIRD)
        self.assertEqual(self.cycle(), "idle")
        self.click.assert_called_once()

    def test_no_comment_from_caption_or_unrelated_lines(self):
        self.configure("comment")
        self.text = "沿海的盐田被海水淹没，远处的几只渔船慢慢回到港口。"
        self.assertEqual(self.cycle(), "idle")
        self.assertEqual(pw.history(self.person), [])
        self.advance()
        self.cfg["comment_lines"] = [SECOND]
        self.assertEqual(self.cycle(), "paused")
        self.click.assert_not_called()

    def test_publish_without_browser(self):
        self.preview("publish")
        self.assertEqual(self.cycle(), "ack")
        self.browser.assert_not_called()
        self.assertEqual([c.args[0] for c in self.post.call_args_list], [ops._USER, ops._UPLOAD, ops._CREATE])
        self.assertEqual(json.loads(self.post.call_args.args[-1]),
                         {"video_id":"mock-upload", "text":COMMENT, "private_status":0})
        self.advance()
        self.assertEqual(self.cycle(), "idle")
        self.assertEqual(self.post.call_count, 3)

    def test_skip_never_calls_transport(self):
        self.draw.choices.side_effect = lambda options, **kw: ["skip"]
        self.assertEqual(self.cycle(), "skip")
        self.assertIn("不行动", pw.history(self.person)[0][1])
        self.click.assert_not_called()
        self.post.assert_not_called()

    def test_negative_rating_keeps_action_local(self):
        self.preview("like", -1)
        self.assertEqual(self.cycle(), "preview")
        self.click.assert_not_called()

    def test_two_distinct_public_experiences_are_not_ratings(self):
        self.assertEqual(self.cycle(), "preview")
        self.advance()
        self.assertEqual(self.cycle(), "preview")
        self.advance(THIRD)
        self.assertEqual(self.cycle(), "ack")
        self.click.assert_called_once()
        with self.ledger.transaction() as db:
            self.assertEqual(db.execute("select count(rating) from public_log").fetchone()[0], 0)

    def test_revoke_before_browser_returns(self):
        self.preview("like")
        def end_session(*args):
            self.watch(*args)
            self.person.disarm()
        self.browser.side_effect = end_session
        self.assertEqual(self.cycle(), "paused")
        self.click.assert_not_called()

    def test_expired_public_grant(self):
        self.configure("publish")
        self.cfg["pub_expiry"] = self.now - 20
        self.seal()
        self.assertEqual(self.cycle(), "idle")
        self.assertEqual(pw.history(self.person), [])
        self.browser.assert_not_called()
        self.post.assert_not_called()

    def test_stale_lease_or_revocation(self):
        self.preview("follow")
        stale = time.time()-30
        os.utime(self.person.alive, (stale, stale))
        self.assertEqual(self.cycle(), "paused")
        os.utime(self.person.alive, None)
        self.seal(lease="a"*32)
        self.assertEqual(self.cycle(), "paused")
        self.seal(public_actions=[])
        self.assertEqual(self.cycle(), "paused")
        self.seal()
        self.person.disarm()
        self.assertEqual(self.cycle(), "paused")
        self.browser.assert_called_once()
        self.click.assert_not_called()

    def test_other_individual_sleep_or_contact_change(self):
        self.preview("like")
        for other in [replace(self.state, asleep=True), replace(self.state, contact=2),
                      replace(self.state, uid="b"*32)]:
            self.read.return_value = other
            self.assertEqual(self.cycle(), "paused")
        self.cfg.update(uid=self.read.return_value.uid)
        self.seal()
        self.person = hub.Hub(self.root, self.ledger, self.cfg)
        self.assertEqual(pw.history(self.person), [])
        self.assertEqual(self.cycle(), "preview")
        self.click.assert_not_called()

    def test_uncertain_public_does_not_freeze_dm(self):
        self.preview("like")
        self.click.side_effect = TimeoutError()
        self.assertEqual(self.cycle(), "uncertain")
        pending = pw.pending(self.person)
        self.assertEqual(len(pending), 1)
        self.person = hub.Hub(self.root, self.ledger, self.cfg)
        self.assertEqual(self.cycle(), "review")
        self.private()
        with self.assertRaises(hub.Paused):
            pw.dismiss(self.person, (("different", "like", self.now),))
        self.assertTrue(pw.dismiss(self.person, pending))
        self.assertEqual(pw.pending(self.person), ())
        self.advance()
        self.assertEqual(self.cycle(), "idle")  # Do not replay an acknowledged dismissal.
        self.click.assert_called_once()

    def test_uncertain_dm_does_not_freeze_public(self):
        self.preview("follow")
        self.private(fail=True)
        self.assertEqual(self.cycle(), "ack")
        self.click.assert_called_once()

    def test_source_replaced(self):
        self.preview("publish")
        self.source.write_bytes(b"\0\0\0 ftypEDIT")
        self.assertEqual(self.cycle(), "idle")
        self.assertIn("作品已变更", self.report[-1])
        self.post.assert_not_called()

    def test_missing_source_does_not_stop_watching(self):
        self.configure("publish")
        self.cfg.update(public_actions=["like", "publish"], watch=True)
        self.seal()
        self.person = hub.Hub(self.root, self.ledger, self.cfg)
        self.source.unlink()
        self.assertEqual(self.cycle(), "preview")
        self.assertTrue(any("作品已变更" in item for item in self.report))
        self.browser.assert_called_once()
        self.post.assert_not_called()

    def test_comment_detail_expires_and_never_shows_private_notes(self):
        self.configure("comment")
        self.private()
        self.assertEqual(self.cycle(), "preview")
        rid = pw.history(self.person)[0][0]
        text = pw.detail(self.person, rid)
        self.assertIn(COMMENT, text)
        self.assertIn(FIRST, text)
        self.assertNotIn(PRIVATE, text)
        self.now += 4*hub.DAY
        self.seal(comment_lines=[])
        expired = pw.detail(self.person, rid)
        self.assertNotIn(COMMENT, expired)
        self.assertNotIn(FIRST, expired)
        self.read.return_value = replace(self.state, asleep=True)
        with self.assertRaises(hub.Paused):
            pw.detail(self.person, rid)

    def test_publish_detail_and_one_rating_per_work(self):
        self.preview("publish")
        self.assertEqual(self.cycle(), "ack")
        rid = pw.history(self.person)[0][0]
        self.assertIn(COMMENT, pw.detail(self.person, rid))
        self.assertFalse(pw.feedback(self.person, rid, 1))

    def test_wrong_publisher(self):
        self.preview("publish")
        self.post.side_effect = [{"data":{"open_id":"other_account"}}]
        self.assertEqual(self.cycle(), "held")
        self.post.assert_called_once()

    def test_revoked_during_upload(self):
        self.preview("publish")
        def revoke(path, *args):
            if path == ops._UPLOAD:
                self.seal(public_actions=[])
            return self.response(path, *args)
        self.post.side_effect = revoke
        self.assertEqual(self.cycle(), "held")
        self.assertEqual([c.args[0] for c in self.post.call_args_list], [ops._USER, ops._UPLOAD])


if __name__ == "__main__":
    unittest.main()
