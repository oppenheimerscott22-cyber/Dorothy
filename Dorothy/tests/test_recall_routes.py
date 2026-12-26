"""Local shelf routing and offline realization on synthetic, in-memory records."""
from pathlib import Path
import json
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
import ipc  # establish the packaged model import roots; never call main()
import core
import dialogue
import episodes
import inbox
import language
import skills
from body import Body
from providers import Invalid
from storage import SCHEMA


class MemoryCase(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('PRAGMA foreign_keys=ON;\n' + SCHEMA)
        self.db.execute("INSERT INTO preferences VALUES('local',1,1)")
        self.body = Body(1761200000.)
        for target in ('socket.socket', 'socket.getaddrinfo', 'language.complete', 'core.assist'):
            self.enterContext(patch(target, side_effect=AssertionError('unexpected call: ' + target)))


class ShelfRoute(MemoryCase):
    def setUp(self):
        super().setUp()
        # Run the real begin -> handle -> lookup/compare path without loading
        # weights, a registry, an account, or any on-disk profile.
        self.app = core.Desktop.__new__(core.Desktop)
        self.app.store = SimpleNamespace(db=self.db, body=self.body)
        self.app.clock = lambda: self.body.at
        self.app.wait = None
        self.app.view = lambda notice='': dict(notice=notice)
        self.sense = self.enterContext(patch('body.Body.sense', side_effect=AssertionError('unexpected turn')))
        self.enterContext(patch('core.encounter.begin', side_effect=AssertionError('unexpected appraisal')))

    def read(self, text):
        before = self.db.total_changes
        try:
            return self.app.handle(dict(op='begin', text=text))
        finally:
            self.assertIsNone(self.app.wait)
            self.assertEqual(before, self.db.total_changes)

    def test_compact_book_titles_and_questions_read_only_approved_entries(self):
        title = '池畔植物图鉴'
        text = '香樟树的花期通常在春季，池塘西岸的香樟树今年已经开花，观察时请留在步道内。'
        entry = inbox.handle(self.db, dict(op='inbox', action='add', kind='manual',
                           source='校园观察小组', title=title, text=text), self.body.at)['inbox']['items'][0]
        self.assertEqual(self.read('查资料《池畔植物图鉴》')['reference']['results'], [])
        self.assertEqual(self.read('对照资料香樟树的花期？')['reference']['results'], [])
        inbox.handle(self.db, dict(op='inbox', action='approve', id=entry['id']), self.body.at)
        self.db.execute('PRAGMA query_only=ON')
        hits = self.read('对照资料香樟树的花期？')['reference']['results']
        self.assertEqual([h['id'] for h in hits], [entry['id']])
        for cmd, term in (
            ('查资料《池畔植物图鉴》', title), ('查资料“香樟树”', '香樟树'),
            ('查资料香樟树的花期', '香樟树的花期'), ('搜资料香樟树', '香樟树'),
            ('查阅资料「香樟树」！', '香樟树'), ('/find "香樟树"', '香樟树'),
            ('／ＦＩＮＤ：香樟树', '香樟树'), ('查资料（香樟树）', '香樟树'),
            ('请帮我查资料《池畔植物图鉴》', title), ('麻烦你搜资料：香樟树', '香樟树'),
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(core.reference_query(cmd), term)
                result = self.read(cmd)['reference']
                self.assertEqual(result['query'], term)
                self.assertEqual([h['id'] for h in result['results']], [entry['id']])
        for cmd in ('对照资料香樟树雨后有什么变化？', '资料对照“香樟树的花期？”',
                    '/compare「香樟树的花期？」', '／ＣＯＭＰＡＲＥ：香樟树的花期？',
                    '请对照资料《池畔植物图鉴》里的香樟树什么时候开花？'):
            with self.subTest(cmd=cmd):
                result = self.read(cmd)['reference']
                self.assertTrue(result['compare'])
                self.assertFalse(result['hints'])
                self.assertIn('香樟树', result['query'])
                for hit in result['results']:
                    self.assertEqual(hit['id'], entry['id'])
        self.sense.assert_not_called()

    def test_empty_malformed_and_too_long_do_not_start_a_turn(self):
        for cmd in ('查资料：', '对照资料：', '/find', '/compare', '搜资料“”', '查资料“香樟树',
                    '资料对照【未闭合', '对照资料：\u2063', '查资料：\u2800', '查资料：「　」'):
            with self.subTest(cmd=cmd):
                answer = self.read(cmd)
                self.assertTrue(answer['notice'])
                self.assertIs(answer['retainDraft'], True)
                self.assertNotIn('draft', answer)
        for prefix in ('查资料', '对照资料', '/find ', '/compare '):
            with self.subTest(prefix=prefix), self.assertRaises(Invalid):
                self.read(prefix + '树' * 121)
        self.sense.assert_not_called()

    def test_narrative_and_reported_commands_are_still_chat(self):
        class ConversationStarted(Exception):
            pass
        self.sense.side_effect = ConversationStarted
        for text in ('查资料的时候遇到了一件有意思的事。', '查资料时发生了什么？',
                     '查资料之前要做什么', '搜资料真难', '查阅资料发现了问题',
                     '查资料时很开心', '查资料时总犯困', '查资料也太难了吧',
                     '查资料是一件乐事。', '我想查资料', '“查资料：星星”', '/finder', '/comparex'):
            with self.subTest(text=text):
                self.assertIsNone(dialogue.reference_route(text))
                self.assertIsNone(core.reference_query(text))
                with self.assertRaises(ConversationStarted):
                    self.read(text)

    def test_sleep_precedes_shelf_read(self):
        self.app.store.body = Body(self.body.at, asleep=True)
        for text in ('查资料“银杏”', '对照资料银杏的花期？'):
            self.assertIn('叫醒', self.read(text)['notice'])
        self.sense.assert_not_called()


class OfflineRecall(MemoryCase):
    def add(self, text, reply=''):
        return self.db.execute("""INSERT INTO events(receipt,kind,ts,utterance,response,cue,meta)
            VALUES(lower(hex(randomblob(16))),'turn',?,?,?,0,'{}')""",
            (self.body.at, text, reply)).lastrowid

    def answers(self, text, related=None):
        if related is None:
            related = episodes.evidence(self.db, text)[2]
        before = self.db.total_changes
        serial = self.db.execute("SELECT count(*) FROM current_events WHERE kind='turn'").fetchone()[0]
        replies = [language.offline(self.db, text, k, related, serial, self.body) for k in (0, 1)]
        self.assertEqual(before, self.db.total_changes)
        self.assertTrue(all(s and s.strip() for s in replies))
        return replies

    def test_private_turn_never_reappears_in_an_unanswered_question(self):
        raw = '我在花园种了薄荷，门口牌子上写着密码。'
        self.add(raw, self.answers(raw)[0])
        question = '花园种了薄荷会开花吗？'
        self.assertEqual(episodes.evidence(self.db, question)[2][0]['quote'], raw)
        a, b = self.answers(question)
        self.assertNotRegex(a + b, '门口|牌子|密码')
        self.assertEqual(a, b)  # unsupported factual questions earn no contrast

    def test_latest_replacement_wins_for_both_options_and_both_actions(self):
        self.add('周六下午去河边野餐。')
        self.add('不是周六，是周日。')
        for text in ('去河边野餐是周六还是周日？', '去河边野餐是周日还是周六？'):
            self.assertIn('周六下午', episodes.evidence(self.db, text)[2][0]['quote'])
            for reply in self.answers(text):
                self.assertIn('周日', reply)
                self.assertNotIn('周六', reply)
        self.add('这件事先别再提。')
        for reply in self.answers('河边野餐附近有能避雨的地方吗？'):
            self.assertNotRegex(reply, '周六|周日')

    def test_stale_excluded_or_different_speaker_candidates_do_not_escape(self):
        question = '青石步道在哪里？'
        ident = self.add('青石步道旁边挂着黄色风筝。')
        related = episodes.evidence(self.db, question)[2]
        self.assertEqual(related[0]['id'], ident)
        self.db.execute('UPDATE events SET excluded=1 WHERE id=?', (ident,))
        self.assertNotIn('黄色风筝', ''.join(self.answers(question, related)))
        self.db.execute('UPDATE events SET excluded=0 WHERE id=?', (ident,))
        self.db.execute('UPDATE contacts SET active=0')
        self.db.execute("INSERT INTO contacts VALUES(2,'对象乙',1)")
        self.assertNotIn('黄色风筝', ''.join(self.answers(question, related)))

    def test_verified_continuation_and_repeat_still_work(self):
        raw = '我昨天种了一盆薄荷。'
        self.add(raw)
        for reply in self.answers('今天它又长出新叶子了。'):
            self.assertIn('薄荷', reply)
        for reply in self.answers(raw):
            self.assertRegex(reply, '提过|原来|又提|说过|又说|对上')


class PrivateFields(MemoryCase):
    def record(self, text, *, pin=False, peer=1, excluded=False):
        ident = self.db.execute("""INSERT INTO events(receipt,kind,ts,utterance,response,cue,meta,peer,excluded)
            VALUES(lower(hex(randomblob(16))),'turn',?,?,'机器生成的文字',0,'{}',?,?)""",
            (self.body.at, text, peer, int(excluded))).lastrowid
        if pin:
            episodes.edit(self.db, ident, 'pin')
        return dict(id=ident, quote=episodes.cut(text, 140))

    def payloads(self, text, related=()):
        sent = []

        def substitute(db, instruction, raw, **kwargs):
            sent.append(json.loads(raw))
            if len(sent) == 1:
                return '{"understanding":"合成问题","material":"核对既有记录"}'
            return '可以核对观察记录。'

        before = self.db.total_changes
        with patch('language.complete', side_effect=substitute):
            answer, _, _ = language.assist(self.db, text, 1, self.body, related)
        self.assertEqual(before, self.db.total_changes)
        if sent:
            self.assertTrue(answer)
            self.assertEqual(len(sent), 2)
        return sent

    def skill(self, text, related=()):
        return skills.local_skill(self.db, text, self.body, episodes.category(text), related, 2)

    def test_value_stays_local_even_with_provider_and_sharing_enabled(self):
        for text in ('我的密码是仅供演示的占位串。', '验证码：000000', '微信号：演示用账号',
                     '联系人邮箱为demo@example.invalid。', '座机 (010)00000000',
                     '号码是１３８－００００－００００', '示例电话 +1 (202) 555-0130',
                     '手机号：000 0000 0000', '家庭住址在示例路零号。', 'api_key = 演示占位字',
                     '我住在示例大道零号。', 'QQ 号：DEMO', '联系电话（010）-00000000',
                     '银行卡号：0000 0000 0000 0000', '身份证号为000000000000000000'):
            with self.subTest(text=text):
                self.assertTrue(dialogue.plan(self.db, text)[1])
                self.assertEqual(self.payloads(text), [])
                for action in (0, 1):
                    reply = language.offline(self.db, text, action, [], 0, self.body)
                    self.assertIn('本机', reply)
                    self.assertNotIn(text, reply)
                    self.assertNotRegex(reply, '占位串|0000|example.invalid|示例路|演示用账号')
        item = self.skill('记住：密码是仅供演示的占位串。')
        self.assertIn('本机', item)
        self.assertNotIn('占位串', item)

    def test_topics_urls_and_ordinary_questions_can_still_use_the_provider(self):
        for text in ('如何设置密码？', '密码是加密后的字符串吗？', 'API key 是什么意思？',
                     '验证码为几位数字？', '手机号是11位数字吗？', '邮箱有什么用途？',
                     '密码是随机生成的吗？', 'API key 是公开的吗？', '微信是通讯软件吗？',
                     '家庭住址为什么要保密？', '我住在信号很好的地方。', 'What is an API key?', '@校园观察小组',
                     'https://example.invalid/view/13800000000', '请解释微信号与手机号的区别。'):
            with self.subTest(text=text):
                self.assertFalse(dialogue.plan(self.db, text)[1])
                self.assertEqual(self.payloads(text)[0]['current'], text)

    def test_original_is_checked_before_all_three_history_clips(self):
        visible = self.record('池畔的薄荷已经开花。', pin=True)
        private = self.record('记住：天台上有小花盆，验证码：000000。', pin=True)
        long = self.record('西窗下的纸船。' + '一阵风掠过湖边。' * 80 + '邮箱 demo@example.invalid', pin=True)
        self.assertNotIn('邮箱', long['quote'])
        self.assertNotIn('邮箱', episodes.pinned(self.db, 1)[0]['quote'])
        self.db.execute('PRAGMA query_only=ON')
        sent = self.payloads('春天到了吗？', [long, private, visible])
        for payload in sent:
            self.assertEqual(payload['recent'], [{'user': visible['quote']}])
            self.assertEqual(payload['related'], [visible['quote']])
            self.assertEqual(payload['kept'], [visible['quote']])
            self.assertNotRegex(str(payload), '纸船|花盆|验证码|邮箱|机器生成')
        for text in ('我刚才说了什么？', '还记得纸船吗？', '还记得小花盆吗？', '你记住了什么？'):
            answer = self.skill(text)
            self.assertIn('经历', answer)
            self.assertNotRegex(answer, '纸船|花盆|验证码|邮箱|机器生成')
        self.assertIn('薄荷', self.skill('你记住了什么？'))
        self.assertNotIn('纸船', self.skill('还记得纸船漂到哪里了吗？', [long]))

    def test_missing_stale_foreign_or_hidden_evidence_is_not_sent(self):
        self.db.execute("INSERT INTO contacts VALUES(2,'其他对象',0)")
        normal = self.record('正常的一段原话。')
        hidden = self.record('已经排除的文字。', excluded=True)
        foreign = self.record('另一位的原话。', peer=2)
        for related in ([hidden, foreign, dict(quote='没有记录编号')],
                        [dict(normal, quote='被替换的摘录')]):
            for data in self.payloads('普通问题', related):
                self.assertEqual(data['related'], [])
                self.assertEqual(data['recent'], [{'user': normal['quote']}])
        self.db.execute('UPDATE preferences SET share=0')
        for payload in self.payloads('普通问题', [normal]):
            self.assertFalse({'recent', 'kept', 'related'} & set(payload))
            self.assertNotIn(normal['quote'], str(payload))


if __name__ == '__main__':
    unittest.main()
