"""Offline Chinese intent regressions, with synthetic turns and no provider."""
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
from body import Body, command
import dialogue
import episodes
import language
import skills


class IntentTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None, cached_statements=0)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            PRAGMA trusted_schema=off;
            CREATE TABLE events(id INTEGER PRIMARY KEY,ts REAL DEFAULT 1700000000,kind TEXT,
                                utterance TEXT,response TEXT,excluded INTEGER,peer INTEGER);
            CREATE VIEW current_events AS SELECT * FROM events WHERE peer=1;
            CREATE TABLE current_notes(k TEXT,v TEXT,src INTEGER);
        """)
        self.body = Body(100.)
        for target in ('socket.socket', 'socket.getaddrinfo', 'language.assist'):
            blocker = patch(target, side_effect=AssertionError('offline only'))
            blocker.start()
            self.addCleanup(blocker.stop)

    def add(self, text, reply='', *, peer=1, excluded=0, kind='turn'):
        return self.db.execute("""INSERT INTO events(kind,utterance,response,excluded,peer)
                                   VALUES(?,?,?,?,?)""", (kind, text, reply, excluded, peer)).lastrowid

    def exact(self, text):
        return skills.local_skill(self.db, text, self.body, episodes.category(text), [], 0)

    def say(self, text, *, choice=1, save=False):
        self.assertIsNone(self.exact(text), text)
        mode = skills.obligation(text)
        action = choice if mode is None else mode
        serial = self.db.execute("SELECT count(*) FROM current_events WHERE kind='turn'").fetchone()[0]
        before = self.db.total_changes
        reply = language.offline(self.db, text, action, [], serial, self.body)
        self.assertEqual(before, self.db.total_changes)
        self.assertTrue(reply and reply.strip())
        if save:
            self.add(text, reply)
        return reply

    def test_speaker_request_outside_a_report(self):
        for intro in ('朋友说：“别给我建议，听我说就好。”', '她说「只听我说」。',
                      '同学告诉我，不要给我建议。', '老师说不要分析，',
                      '室友说：“他说‘只听我说’，别反问。”', '妈妈说"别给建议"。',
                      "她问：'别分析，好吗？'", '朋友说：别给我任何建议，听我说就好。'):
            with self.subTest(intro=intro):
                text = intro + '我明天要交论文，请你帮我安排一下。'
                self.assertEqual(skills.obligation(text), 1)
                answer = self.say(text, choice=0)
                self.assertIn('倒推', answer)
                self.assertIn('论文', answer)
                self.assertNotRegex(answer, '只听|先听|别给|听我说|反问|朋友|老师')
        answer = self.say('她说：“我今天要交报告，帮我分析。”我明天交论文，请你帮我安排一下。')
        self.assertIn('明天交论文', answer)
        self.assertNotIn('报告', answer)

    def test_report_alone_cannot_force_or_carry_a_choice(self):
        for text in ('朋友说：“别给我建议，听我说就好。”', '老师说帮我分析一下。', '我告诉他不要给我建议。',
                     '小林说：给我建议。', '她不想听你的建议。', '他问：“怎么办？”',
                     '她说「帮我分析一下」', '朋友说：“别给我建议。', '我跟同学说不要分析。'):
            with self.subTest(text=text):
                self.assertIsNone(skills.obligation(text))
                self.assertFalse(skills.intent(text).asks)
        self.say('老师说：“只听我说，别给我建议。”', save=True)
        self.assertIn('第一步', self.say('我准备学游泳。'))
        self.assertIn('倒推', self.say('我跟朋友明天交作业，请你帮我安排一下。'))

    def test_double_negation_does_not_silence_a_request(self):
        for prefix in ('我不是不想听建议', '我并不是不想听你的建议', '我不是说别给我建议',
                       '我不是让你别给建议', '我并非不需要建议'):
            with self.subTest(prefix=prefix):
                self.assertIsNone(skills.obligation(prefix))
                self.assertFalse(skills.intent(prefix).asks)
                text = prefix + '，明天就要交报告了，帮我分析一下。'
                self.assertEqual(skills.obligation(text), 1)
                self.assertIn('倒推', self.say(text))

    def test_true_boundaries_win_over_quoted_advice_and_soft_preferences(self):
        for text in ('我今天就是想说两句，别给我任何建议。', '我不想听你的建议', '请你先别给我提任何建议。',
                     '我没让你给我建议。', '别帮我安排。', '先听我说，不用给我建议。',
                     '朋友说：“请帮我分析。”我现在不想听你的建议。', '我不是不想听建议，但请先让我说完。'):
            with self.subTest(text=text):
                self.assertEqual(skills.obligation(text), 0)
                self.assertNotRegex(self.say(text), r'第一步|倒推|建议你|试试|要不要|应该|[?？]')
        self.say('我不想听你的建议。', save=True)
        self.assertNotIn('？', self.say('我准备学游泳。'))
        self.assertIn('倒推', self.say('明天就要交报告了，帮我分析一下。'))

    def test_prior_correction_and_followup(self):
        self.add('我周六去看展。')
        answer = self.say('我之前说的不是周六，是周日。', save=True)
        self.assertIn('周日', answer)
        self.assertNotRegex(answer, '没找到|周六')
        for question in ('我刚才说的是周六还是周日？', '我之前说的是周六还是周日？', '上次我说的是周六还是周日？'):
            with self.subTest(question=question):
                answer = self.say(question, save=True)
                self.assertIn('周日', answer)
                self.assertNotIn('周六', answer)
        self.assertEqual(self.db.execute('SELECT count(*) FROM current_notes').fetchone()[0], 0)
        self.assertEqual(self.db.execute('SELECT utterance FROM events WHERE id=1').fetchone()[0], '我周六去看展。')

    def test_memory_lookup_still_works_and_correction_requires_own_words(self):
        self.add('我打算野餐。')
        self.assertIn('野餐', self.exact('还记得野餐吗？'))
        self.assertIn('野餐', self.exact('我之前说的野餐呢？'))
        self.assertIsNone(self.exact('我之前说今天会去野餐。'))
        for text in ('我刚才说的并不是红茶，是绿茶。', '之前我说的是绿茶，而不是红茶。',
                     '上次我说错了，不是红茶，是绿茶。', '我之前说过的不是红茶，是绿茶。'):
            with self.subTest(text=text):
                answer = self.say(text)
                self.assertIn('绿茶', answer)
                self.assertNotIn('红茶', answer)
        for text in ('他说我之前说的不是红茶，是绿茶。', '如果我之前说的不是红茶，是绿茶。',
                     '我之前说的不是红茶，是绿茶吗？', '朋友说：“我上次说的不是红茶，是绿茶。”'):
            self.assertIsNone(dialogue._correction(text))

    def test_visible_reply_pointer_only_no_quotation_or_generated_content(self):
        wanted = self.add('我喜欢青苹果', '你想试试其他水果吗？')
        self.add('已排除用户原话', '已排除回复', excluded=1)
        self.add('另一对象', '另一对象回复', peer=2)
        self.add('睡觉', '已入睡', kind='sleep')
        reads = []

        def authorize(op, table, col, database, origin):
            # The view's SELECT * is expanded when compiling the query.
            # Only columns requested by the outer statement are read back.
            if op == sqlite3.SQLITE_READ and origin is None:
                reads.append(col)
                if col in ('utterance', 'response'):
                    return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(authorize)
        try:
            for text in ('刚才你说了什么？', '上次你说过什么？', '上一句你讲了什么？',
                         '你上一句是什么？', '你刚刚说了啥？', '你刚才跟我说的是什么？',
                         '请复述一下你刚才说的话。', '刚才你说的是青苹果还是樱桃？'):
                with self.subTest(text=text):
                    reply = self.exact(text)
                    self.assertIn(f'#{wanted}', reply)
                    self.assertIn('经历', reply)
                    self.assertNotRegex(reply, '青苹果|水果|已排除|另一对象|已入睡|你说')
                    self.assertEqual(language.offline(self.db, text, 1, [], 4, self.body), reply)
        finally:
            self.db.set_authorizer(None)
        self.assertIn('id', reads)
        self.assertIn('青苹果', self.exact('我刚才说了什么？'))
        self.assertIsNone(self.exact('她问：“刚才你说了什么？”'))
        self.assertIsNone(self.exact('刚才他说了什么？'))

    def test_reply_pointer_empty_or_all_excluded(self):
        for _ in range(2):
            self.assertIn('还没有', self.exact('刚才你说了什么？'))
            self.add('已排除', '旧回复', excluded=1)

    def test_bedtime_is_not_a_task_or_a_care_command(self):
        for text in ('我准备睡觉了，晚安。', '我先去睡啦，明天见。', '晚安，我现在要去睡觉了。',
                     '我打算先去睡觉了。', '我去睡了，晚安呀！'):
            for choice in (0, 1):
                with self.subTest(text=text, choice=choice):
                    self.assertIsNone(command(text))
                    self.assertIsNone(skills.obligation(text))
                    answer = self.say(text, choice=choice)
                    self.assertIn('晚安', answer)
                    self.assertNotRegex(answer, '开始|准备|第一步|？|入睡')
        for text in ('我今天不想睡觉。', '她说：“我准备睡觉了，晚安。”', '我还没准备睡觉。'):
            self.assertNotIn('晚安', self.say(text))
        self.assertFalse(self.body.asleep)
        self.assertEqual(self.body.nights, 0)

    def test_empty_sleep_and_commands_still_precede_language(self):
        for text in ('', '  ', '睡觉', '多萝西，请醒醒。', '吃饭'):
            self.assertIsNone(dialogue.compose(self.db, text, 1, [], 0, self.body))
        sleeping = Body(101., asleep=True)
        for text in ('我准备睡觉了，晚安。', '刚才你说了什么？', '帮我分析一下。'):
            self.assertIsNone(dialogue.compose(self.db, text, 1, [], 0, sleeping))
        self.assertTrue(sleeping.asleep)

    def test_neutral_scenery_not_forced_or_routed(self):
        for text in ('杏花落到青石台阶旁', '风又吹到白杨树那边', '热水壶响了两次', '玻璃瓶映出天光',
                     '老街开了一家面馆', '池塘里的莲叶展开了', '窗外有一只白鹭', '小路两旁种着油菜',
                     '旧相机里还有几张照片', '今天沿着铁路线散步', '翻到一张车站的明信片', '又听到鸟在屋顶叫',
                     '客厅里放着一副围棋', '冰箱里还留着半个苹果'):
            with self.subTest(text=text):
                self.assertIsNone(skills.obligation(text))
                self.assertFalse(skills.intent(text).asks)
                self.assertIsNone(self.exact(text))


if __name__ == '__main__':
    unittest.main()
