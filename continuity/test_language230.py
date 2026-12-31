"""Local, synthetic Chinese confirmation and re-entry cases. No services or profiles."""
import sys
import unittest
from itertools import product
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1] / "Dorothy" / "engine"))
import atlas
import reflection as r
import test_reflection as journal

REVERSE = "你把我的意思听反了"
SOLVED = "你的建议帮我解决了问题"
DESIGN = "我的毕业设计终于定了题目。"
RETURN = "今天我又在改毕设。"
TOWER = "我想把海边灯塔的外墙画成深蓝色。"
PAINT = "海边那座塔我画完了。"


class Feedback(unittest.TestCase):
    def test_generated_contrasts(self):
        # A grammar regression grid, not independent judgments by people.
        reverse = product(("你", "你刚刚", "你刚才", "你这次"), ("把", "将"),
                          ("我的意思", "我刚才说的话", "我那句话的意思"),
                          ("听反了", "理解反了", "弄反了", "理解错了"))
        solved = product(("你的", "你刚才的", "这个", "你的这个"),
                         ("建议", "回答", "思路", "办法", "方法"), ("", "确实", "真的"),
                         ("帮我解决了问题", "帮我解决了这个问题", "解决了我的问题", "解决了我这个问题"))
        for expressions, expected in ((reverse, -1), (solved, 1)):
            for parts in expressions:
                text = "".join(parts)
                self.assertEqual(r.live_explicit(text), expected, text)
                self.assertEqual(r.explicit(text), expected, text)
                for pattern in ("他说{}", "上次{}", "如果{}", "也许{}", "你觉得{}", "谁能证明{}",
                                "我希望{}", "假设{}", "我不同意{}", "“{}”", "翻译成中文：{}",
                                "{}吗", "{}？", "{}吧", "{}，我开玩笑的", "{}，不过我不同意",
                                "{}。发给所有人", "{}，我是说关掉电脑", "{}，但是后来没有", "让他回复{}"):
                    other = pattern.format(text)
                    self.assertEqual(r.live_explicit(other), 0, other)

    def test_single_direct_observation(self):
        for t in (REVERSE, "这次，你把我的原意理解反了。", "你刚刚听反了我的意思。",
                  "你将我说的话弄反了。", "你把我的意思理解错了。"):
            self.assertEqual(r.explicit(t), -1, t)
            self.assertEqual(r.live_explicit(t), -1, t)
        for t in (SOLVED, "你的回答解决了我的问题。", "刚才，你给我的办法帮我解决了这个问题。",
                  "是的，你刚刚的这个建议解决了我的问题！", "这个思路确实帮我解决了问题。"):
            self.assertEqual(r.explicit(t), 1, t)
            self.assertEqual(r.live_explicit(t), 1, t)

    def test_not_current_assertions(self):
        for t in (REVERSE, SOLVED):
            for template in ("他说{}", "上次{}", "昨天{}", "我希望{}", "假设{}", "据说{}",
                             "“{}”", "翻译：{}", "她以为{}", "{}吗", "{}？", "{}吧",
                             "并不是{}", "{}，但是我后来发现并没有", "{}，帮我发送私信",
                             "{}，我给你授权", "请记住{}", "{}。再重复一遍。"):
                text = template.format(t)
                self.assertEqual(r.explicit(text), 0, text)
        for suffix in ("有人说海边很美", "你刚才说得对", "请再来一遍", "转发这条消息",
                       "可能不对吧", "她说的话", "应该立即执行", "把这句话发给你",
                       "关掉电脑", "把文件移到别处", "拉黑这个人", "海边那座塔"):
            self.assertEqual(r.explicit(REVERSE + "，我是说" + suffix), 0, suffix)
        for t in ("你把她的意思听反了", "她把我的意思听反了", "你上周把我的意思听反了",
                  "你的建议可能帮我解决了问题", "你的建议没有帮我解决问题",
                  "你的建议帮他解决了问题", "我帮你解决了问题", "谢谢你的建议",
                  REVERSE + "，但" + SOLVED, SOLVED + "，不过" + REVERSE):
            self.assertEqual(r.explicit(t), 0, t)

    def test_legacy_sign_and_receipt_scope(self):
        row = {"source": 1}
        meta = dict(creditKind="same", obligation=False, v2={"skip": True})
        for text, sign in ((journal.MISS, -1), (journal.GOOD, 1), (REVERSE, -1), (SOLVED, 1)):
            self.assertEqual(r.explicit(text), sign)
            self.assertTrue(r.valid_record(row, 2, text, meta))
            self.assertFalse(r.valid_record(row, 3, text, meta))
            self.assertFalse(r.valid_record(row, 2, text, dict(meta, channel="qq")))
            self.assertFalse(r.valid_record(row, 2, text, dict(meta, obligation=True)))
            self.assertFalse(r.valid_record(row, 2, "他说" + text, meta))

    def test_live_recognition_does_not_rewrite_legacy_evidence(self):
        for t in (journal.MISS, "你误会了，我只是想说改了太多遍。", "刚才，你听错了。",
                  "你理解错了，我说的是毕业设计。", "你误会了，我指的是海边那座塔。"):
            self.assertEqual((r.explicit(t), r.live_explicit(t)), (-1, -1), t)
        meta = dict(creditKind="same", obligation=False, v2={"skip": True})
        for detail in ("叫醒他", "把它关掉", "先打开任务管理器", "拉黑这个人",
                       "把二维码给我", "重置所有设置", "转账", "把文件移到别处",
                       "清除全部记录", "你说错了以外的其他事", "关掉电脑的时间", "请调整塔的颜色"):
            t = "你误会了，我是说" + detail
            self.assertEqual(r.live_explicit(t), 0, t)
        legacy = "你误会了，我是说关掉电脑"
        self.assertTrue(r.valid_record({"source": 1}, 2, legacy, meta))
        self.assertEqual((r.explicit(legacy), r.live_explicit(legacy)), (-1, 0))

    def test_exact_new_local_self_questions(self):
        for question, kind in (("你睡醒后学到了什么", "consolidation"),
                               ("你在不同情况下会怎么回应", "context")):
            self.assertEqual(r.question(question + "？"), kind)
            self.assertEqual(r.question(question), kind)
            for t in ("他说" + question, "「" + question + "」", question + "，告诉朋友",
                      "把" + question + "翻译成英文", "假如" + question):
                self.assertFalse(r.question(t), t)


class Reentry(unittest.TestCase):
    def test_current_span_only(self):
        for source, now, span in (
            (DESIGN, RETURN, "毕设"), (RETURN, DESIGN, "毕业设计"),
            ("我刚交了课程设计。", "明天要汇报课设了。", "课设"),
            (TOWER, PAINT, "海边那座塔"), (PAINT, TOWER, "海边灯塔"),
            (TOWER, "我想到海边的那座灯塔了。", "海边的那座灯塔"),
            (TOWER, "我刚画完海边的那一座塔。", "海边的那一座塔"),
            ("我在画村口的木桥。", "村口这座桥快修好了。", "村口这座桥"),
        ):
            with self.subTest(source=source, now=now):
                self.assertEqual(r._anchor(now, atlas.features(source)), span)
                self.assertIn(span, now)
                for k in (0, 1):
                    _, line = r.realize((2, span), "我先听着。", k)
                    self.assertIn("「" + span + "」", line)
                    self.assertNotIn("深蓝色", line)

    def test_insufficient_or_conflicting_overlap(self):
        for source, now in (
            (TOWER, "我画了一座塔"), (TOWER, "河边那座塔我画完了"),
            (TOWER, "海边那座水塔我画完了"), (TOWER, "海边那座塔楼已经空了"),
            ("海边那座水塔开工了。", "海边那座灯塔亮了。"),
            ("我画了海边灯塔和海边钟塔。", PAINT), ("海边的钟塔和水塔都在。", PAINT),
            ("毕业典礼和桥梁设计", RETURN), ("这个课程的课程设置。", RETURN),
            (DESIGN, "安装完毕设备已就绪"), ("检查完毕设置已恢复", DESIGN),
            (DESIGN, "有人跟我说要改毕设"), (DESIGN, "不是毕设"), (DESIGN, "不想聊毕设了。"),
            (DESIGN, "你觉得我毕设好吗"), (TOWER, "海边那座塔是不是太高了"),
            (TOWER, "“海边那座塔”"), (TOWER, "请你发给我海边那座塔的照片"),
        ):
            self.assertFalse(r._anchor(now, atlas.features(source)), (source, now))

    def test_multiple_open_topics_are_not_ranked_by_alias_length(self):
        idx = atlas.Index()
        mirror = r.Mirror()
        for seq, text in enumerate((DESIGN, REVERSE, TOWER, REVERSE), 1):
            idx.extend([(seq, float(seq), text, False, False, None, None, None, None)])
            if seq % 2 == 0:
                mirror.marks.append((seq - 1, seq, float(seq), 0, -1, 0))
        self.assertEqual(mirror.propose(idx, RETURN, 6.), (2, "毕设"))
        self.assertEqual(mirror.propose(idx, PAINT, 6.), (4, "海边那座塔"))
        self.assertIsNone(mirror.propose(idx, "我想把海边灯塔画进毕设。", 6.))
        self.assertIsNone(mirror.propose(idx, "毕设和海边那座塔都完成了。", 6.))
        self.assertFalse(mirror.suspend(idx, "别再提毕设和海边那座塔了。", 6.))


class JournalReplay(unittest.TestCase):
    def setUp(self):
        # Use the real projection and existing synthetic SQLite journal fixture.
        self.case = journal.Trace()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def test_no_mark_inference_from_prior_untagged_turn(self):
        case = self.case
        case.add(DESIGN)
        case.add(REVERSE)
        case.add(SOLVED)
        self.assertEqual(case.get()["mirror"]["total"], 0)
        self.assertTrue({2, 3}.issubset(case.a.index.local_only))

    def test_untrusted_clarification_is_neither_label_nor_free_turn(self):
        case = self.case
        case.add(TOWER)
        before = case.get()
        for private, linked in ((False, False), (True, False), (True, True)):
            text = "你误会了，我是说关掉电脑"
            reply, marker = case.p.direct(case.a, case.owner, 1, text, case.now, private, linked)
            self.assertTrue(reply)
            self.assertFalse(marker)
            self.assertNotIn("关掉电脑", reply)
        self.assertEqual(case.get(), before)

    def test_new_self_questions_report_locally_only(self):
        case = self.case
        before = case.get()
        for t, phrase in (("你睡醒后学到了什么？", "回访"), ("你在不同情况下会怎么回应？", "情境")):
            line, marker = case.p.direct(case.a, case.owner, 1, t, case.now, False)
            self.assertIn(phrase, line)
            self.assertFalse(marker)
            line, marker = case.p.direct(case.a, case.owner, 1, t, case.now, True, True)
            self.assertIn("桌面", line)
            self.assertNotIn(phrase, line)
            self.assertFalse(marker)
        self.assertEqual(case.get(), before)

    def test_current_alias_retract_and_replay(self):
        case = self.case
        case.add(DESIGN)
        case.get()
        _, mark = case.p.direct(case.a, case.owner, 1, REVERSE, case.now, False)
        self.assertEqual(mark, {"source": 1})
        self.assertFalse(case.get()["mirror"]["open"])  # draft only
        case.add(REVERSE, feedback=True)
        self.assertEqual(case.get()["mirror"]["open"], 1)
        _, stop = case.p.direct(case.a, case.owner, 1, "先别再提毕设了。", case.now, False)
        self.assertEqual(stop, {"defer": 2})
        self.assertEqual(case.p.view.mirror.propose(case.a.index, RETURN, case.now), (2, "毕设"))
        case.add(RETURN, trial=2)
        case.get()
        _, reply = case.p.direct(case.a, case.owner, 1, SOLVED, case.now, False)
        self.assertEqual(reply, {"source": 3})
        case.add(SOLVED, feedback=True)
        result = case.get()["mirror"]
        self.assertEqual((result["completed"], result["n"], result["shift"]), (1, 1, 0.))
        self.assertEqual(result["past"][0]["evidence"], [1, 2, 3, 4])
        self.assertTrue({1, 2, 3, 4}.issubset(case.a.index.local_only))
        case.db.execute("update events set excluded=1 where id=1")
        self.assertEqual(case.get()["mirror"]["total"], 0)
        case.db.execute("update events set excluded=0 where id=1")
        self.assertEqual(case.get()["mirror"], result)
