"""Synthetic opt-out fixtures. Template counts are not independent samples."""
from itertools import product
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.append(str(Path(__file__).resolve().parent))
import hub
import quality


def requests():
    for words in product(
            ("", "请", "请你", "桃乐丝，", "我现在很忙，", "能不能"),
            ("别", "不要"), ("", "再"),
            ("给我发", "给我发消息", "给我发私信", "发信息给我", "与我联系", "给我回消息", "回复我", "打扰我"),
            ("", "了。", "了，谢谢。")):
        yield "".join(words)


class Quiet(unittest.TestCase):
    def check_stop(self, text):
        self.assertTrue(hub.quiet(text), text)
        for kind in ("qq", "抖音私信"):
            self.assertIn(quality.classify(kind, "", text), ("reject", "hold"), text)

    def test_explicit_stop_has_priority(self):
        rows = set(requests())
        self.assertEqual(len(rows), 576)
        for text in sorted(rows):
            self.check_stop(text)

    def test_backwards_compatibility_and_new_phrasings(self):
        for text in (
                "别回我了", "别再联系我", "别说了", "我想静一静", "让我静静", "我不想聊天",
                "暂时不想再跟你说话了", "我不想被打扰。", "停止回复", "退订", "请勿打扰。",
                "不要再给我发私信了。", "请别再给我发消息。", "我不想你再联系我。", "停止发消息。",
                "请你停止给我发消息。", "我不想再收到你的私信了。", "请勿再与我联系。",
                "你不用再回复我了。", "别回复我的消息。", "请 不 要 再 给 我 发 ！", "拜托你别回了好吗？",
                "Dorothy，别再给我回复了。", "我不希望你再给我发信息了。", "我现在有事，请不要联系我。",
                "他说的是“明天见”，请别再联系我。", "“别回复我”只是台词。请不要再给我发。"):
            self.check_stop(text)

    def test_not_messaging_or_not_me(self):
        for text in (
                "这次考试的结果特别理想。", "我今天特别发愁。", "我们都特别理解你。",
                "这边交通特别发达。", "别回家太晚。", "别发烧了。", "别发脾气。",
                "请不要再联系她。", "别打扰他。", "我不想和同事聊天。",
                "别说这个话题。", "我不想再聊这件事了。", "老师让大家一起讨论如何退订会员。"):
            self.assertFalse(hub.quiet(text), text)
            for kind in ("qq", "抖音私信"):
                self.assertEqual(quality.classify(kind, "", text), "dialogue", text)

    def test_ambiguous_is_held_not_persisted(self):
        for text in (
                "“别回我了。”", "「请别再给我发消息。」", '"不要给我发私信了。"', "『停止发消息』",
                "他说，别再联系我。", "同事说请你别打扰她。", "朋友说：别给我发消息。", "别再给他发消息了。",
                "比如，别再给我发私信。", "如果我说‘请别再给我发’，该怎么办？",
                "我不是说别理我。", "不要停止回复我。", "我已经退订。", "我没说让你别回我。",
                "你不想聊天？", "你想静一静？", "别回我了，这句话是同事说的。", "别联系我，只是台词。",
                "这条消息不用回复。", "请不要再给我发图片了。", "你可以不回复我。"):
            self.assertFalse(hub.quiet(text), text)
            for kind in ("qq", "抖音私信"):
                self.assertIn(quality.classify(kind, "", text), ("reject", "hold"), text)

    def test_private_scope_survives_maintenance(self):
        with tempfile.TemporaryDirectory(prefix="quiet-test-") as folder:
            root = Path(folder).resolve()
            now = [1712361600.]
            def ledger():
                return hub.Ledger(root, b"x"*32, lambda: now[0])
            box = ledger()
            with box.transaction() as db:
                db.execute("insert into quiet values('legacy')")
            self.assertEqual(box.record("qq", "qq", "q1", "", "“别回我了。”", now[0]), "隔离")
            self.assertFalse(box.silenced("qq"))
            # A separate risk filter may reject an otherwise explicit opt-out.
            self.assertIn(box.record("qq", "qq", "q2", "", "请你别再给我发私信了。", now[0]),
                          ("隔离", "拦截"))
            box.record("public", "字幕", "p1", "", "请不要再给我发消息。", now[0])
            self.assertFalse(box.silenced("public"))
            self.assertFalse(box.silenced("dy_dm"))
            self.assertTrue(box.silenced("qq"))
            with box.transaction() as db:
                self.assertEqual(db.execute("select count(*) from observation where scope='qq'").fetchone(), (0,))
            box.forget(("qq", "legacy", "public"))
            now[0] += 40*hub.DAY
            again = ledger()
            self.assertTrue(again.silenced("legacy"))
            self.assertTrue(again.silenced("qq"))


if __name__ == "__main__":
    unittest.main()
