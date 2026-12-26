"""Offline turn-form checks. No Desktop, profiles, model or timing dependencies."""
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if (HERE.parent / 'engine').is_dir():
    sys.path.insert(0, str(HERE.parent / 'engine'))
else:
    sys.path[:0] = [str(HERE), str(HERE.parents[1] / 'V5B' / 'frozen')]

import dialogue
import presence


def requested(text):
    return presence.request(dialogue.norm(dialogue._clean(text)))


class ContextPresence(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket', side_effect=AssertionError('offline')))
        self.enterContext(patch('socket.getaddrinfo', side_effect=AssertionError('offline')))
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            PRAGMA trusted_schema=off;
            CREATE TABLE current_events(id INTEGER PRIMARY KEY,kind,utterance,response,excluded,ts);
            CREATE TABLE current_notes(k,v,excluded);
        """)
        self.body = SimpleNamespace(lines=2, asleep=False, at=1780000000.)

    def render(self, text, choice=0, serial=0):
        count = self.db.total_changes
        answer = dialogue.compose(self.db, text, choice, [], serial, self.body)
        self.assertEqual(self.db.total_changes, count)
        return answer

    def direct(self, text, kind):
        self.assertEqual(requested(text), kind, text)
        mode, local = dialogue.plan(self.db, text)
        self.assertTrue(local, text)
        if kind in ('quiet', 'space'):
            self.assertEqual(mode, 0)
        for serial in (0, 2, 5):
            for choice in (0, 1):
                answer = self.render(text, choice, serial)
                self.assertTrue(answer, text)
                self.assertNotRegex(answer, r'[?？「]|昵称|亲爱的|宝贝|我爱你|建议你|你应该')
                if kind == 'hug':
                    self.assertRegex(answer, '文字|行字|屏幕')
                    self.assertIn('抱', answer)
                else:
                    self.assertNotRegex(answer, '抱|碰你')
                if kind == 'chat':
                    self.assertIn('聊', answer)
                    self.assertNotRegex(answer, '安静|不打扰|等你')
                if kind == 'listen':
                    self.assertIn('听', answer)
                if kind in ('silence', 'ack'):
                    self.assertLessEqual(len(answer), 3 if kind == 'ack' else 10)

    def test_long_preface_is_not_a_reason_to_ignore_a_boundary(self):
        preface = ('白天的事情隔了几天还没处理完，来回奔波好多趟，' * 10)
        for end, kind in [('请你先别说话，让我缓口气。', 'silence'),
                          ('你能暂时安静一会儿吗？', 'silence'),
                          ('这条你不必回我。', 'ack'),
                          ('这会儿你先听我讲完。', 'listen'),
                          ('你能在这儿陪我一阵吗？', 'quiet'),
                          ('我想自己静一静。', 'space'),
                          ('你能陪我说几句话吗？', 'chat')]:
            with self.subTest(end=end):
                self.direct(preface + end, kind)

    def test_no_answer_is_only_a_short_closing(self):
        for text in ('不用回复这条。', '我写完了，请不要回答。', '别回我了。',
                     '你听着就好，不必回复。', '这次不需要回应我。'):
            with self.subTest(text=text):
                self.direct(text, 'ack')

    def test_pause_and_listening_are_not_a_follow_up_question(self):
        for kind, texts in (
            ('silence', ['先别说话。', '你先安静会儿。', '暂时安静一下。', '你暂时不要讲话。',
                         '衣服还没晾，先别说了，我缓缓。', '我想让你暂时安静。']),
            ('listen', ['先听我讲完。', '听听就好。', '我不想分析，听听就好。', '别帮我分析，你就听着就好。',
                        '别追问，先听着就行。', '听我说就好，不用劝。']),
            ('quiet', ['你能陪我一会儿吗？', '我只是想让你陪一会儿。',
                       '和我一起坐一会儿吧。', '我昨天又迟到了，陪我坐一会儿吧。']),
        ):
            for text in texts:
                with self.subTest(text=text):
                    self.direct(text, kind)

    def test_no_question_alone_keeps_original_listening_route(self):
        for text in ('别追问，我昨天去看了玫瑰花。', '不要反问，今天轮到我值班。',
                     '别问我了，我刚从实验室回来。'):
            with self.subTest(text=text):
                self.assertEqual(requested(text), '')
                self.assertNotRegex(self.render(text,1), '[？?]')

    def test_current_explicit_chat_wins_over_previous_quiet(self):
        self.db.execute("INSERT INTO current_events VALUES(1,'turn','你陪我一会儿。','我在。',0,1)")
        self.db.execute('PRAGMA query_only=on')
        for text in ('别安静了，陪我聊聊。', '你能陪我聊一会吗？', '想请你陪我聊两分钟。',
                     '你先陪我聊聊昨晚的球赛吧。', '陪我说说话吧。', '跟我聊一会儿天好吗？',
                     '先别说话。不，还是陪我聊两句吧。', '你不用回复了。改主意了，能陪我聊一会儿吗？'):
            with self.subTest(text=text):
                self.direct(text, 'chat')

    def test_text_only_hug_without_unwanted_forms_of_address(self):
        for text in ('请用一行字抱抱我。', '别叫我小名，给我一个文字拥抱就好。',
                     '你可以给我一个拥抱吗？不过别给我起昵称。', '我想抱抱你。',
                     '朋友说“我想抱抱你”，但我现在需要一个文字拥抱。'):
            with self.subTest(text=text):
                self.direct(text, 'hug')

    def test_preserve_refusal_across_turn_of_phrase(self):
        for begin in ('想要个拥抱，', '能抱抱我吗？', '请用文字拥抱我。'):
            for end in ('我不同意。', '算了。', '我没准备好。', '我反悔了。', '不对，我是说别抱我。',
                        '我不想你再抱我了。', '我才发现我不需要。', '先不要了。', '别这样。'):
                with self.subTest(begin=begin, end=end):
                    self.direct(begin + end, 'ack')
        for text, kind in [('我不希望你抱我，抱抱我。', 'ack'), ('我不愿被拥抱，抱抱我。', 'ack'),
                           ('我不想被抱，陪我聊聊就行。', 'chat'),
                           ('用文字抱抱我，先别抱了，你陪着就好。', 'quiet'),
                           ('请别抱我。', 'ack'), ('别给我起昵称。', 'ack')]:
            self.direct(text, kind)

    def test_reported_and_conditional_boundaries(self):
        for opening in ('老师说', '她问我', '同桌昨晚发消息说', '我问我姐', '我曾经说过', '我收到一条短信',
                        '同事写道', '我希望你帮我写个故事', '请翻译这句台词', '如果有人问', '比如'):
            for body in ('你能抱抱我吗？', '你能陪我一会吗？', '我想请你陪我聊几句。', '我想自己静静。',
                         '现在暂时安静。', '别回复。', '听听就好。'):
                for form in ('，{}', '：“{}”', '：「{}」'):
                    text = opening + form.format(body)
                    with self.subTest(text=text):
                        self.assertEqual(requested(text), '')

    def test_contrast_can_change_speaker_but_not_escape_a_hypothesis(self):
        turn = '她说，先别说话，但我现在想请你陪我聊几句。'
        self.direct(turn, 'chat')
        for frame in ('如果', '比如', '请你翻译这句话：'):
            self.assertEqual(requested(frame + turn), '')

    def test_descriptions_negations_and_speaker_switches(self):
        for text in ('你不用陪我一会儿。', '别人都安静下来了。', '我现在很安静。',
                     '我想听你聊聊今天的见闻。', '不要回复别人的帖子。', '我没说让你别回复。',
                     '我不是让你先安静。', '别安静，陪我妈聊几句。', '我想抱抱你家的猫。',
                     '我希望弟弟能陪我聊两句。', '抱抱我，这句话是对猫说的。',
                     '听听就好，这是她刚刚发给我的。', '请你翻译下面两句话。先别说话。你能抱抱我吗？',
                     '用文字拥抱是什么意思？', '他对我说：“先别说话。', '「抱抱我」出自哪本小说？',
                     '我才想起当时的那句话，先别说话是她的要求。', '如果他问，听听就好。'):
            with self.subTest(text=text):
                self.assertEqual(requested(text), '')

    def test_self_correction_is_not_a_command(self):
        for before, after in [('我不是走神，', '只是想安静一会儿'),
                              ('我不是在偷懒，', '而是想自己静一静')]:
            text = before + after + '。'
            self.assertEqual(requested(text), '')
            self.assertIn(after[2:], self.render(text))
        self.direct('我不是在说你。你先别说话。', 'silence')

    def test_spaced_first_person_clauses_preserve_original_boundaries(self):
        for first, last in [('我很想家', '我又有点期待'), ('和同学聚餐很高兴', '可我也有点疲惫')]:
            for middle in ('走出校门的那一刻', '走到路口，抬头看了看天'):
                for choice in (0, 1):
                    text = f'{first}，{middle}，{last}。'
                    with self.subTest(text=text, choice=choice):
                        answer = self.render(text, choice)
                        self.assertIn(f'「{first}」和「{last}」', answer)
                        self.assertNotIn(middle, answer)
                        self.assertNotRegex(answer, '因为|所以|说明|你一定|我觉得你')
        for text in ('我很想家，刚才说错了，我又有点期待。', '我很想家，她看了看天，又有点期待。',
                     '她说我很想家，走到校门口，我又有点期待。', '我很想家，老师问我，我又有点期待。'):
            self.assertNotIn('」和「', self.render(text) or '')

    def test_equal_form_after_removing_only_exact_current_quote(self):
        for frame in ('我今天特别{}。', '我今天格外{}。'):
            for choice in (0, 1):
                forms = set()
                for word in ('轻松', '紧张', '疲惫', '失落', '欣慰'):
                    text = frame.format(word)
                    answer = self.render(text,choice)
                    direct = '「' + text[:-1] + '」'
                    self.assertIn(direct, answer)
                    rest = answer.replace(direct, '「原话」')
                    self.assertNotIn(word, rest)
                    self.assertNotRegex(rest, '你一定|我感到|我觉得你')
                    forms.add((dialogue.plan(self.db, text), rest))
                self.assertEqual(len(forms), 1)

    def test_empty_sleep_and_size_limits(self):
        self.assertEqual(presence.request('甲' * 4000 + '，先别说话'), '')
        for text in ('', '  ', '。', None):
            self.assertEqual(presence.request(text), '')
            self.assertIsNone(self.render(text))
        self.body.asleep = True
        for text in ('陪我聊几句。', '用文字抱抱我。', '别回复。'):
            self.assertIsNone(self.render(text))


if __name__ == '__main__':
    unittest.main()
