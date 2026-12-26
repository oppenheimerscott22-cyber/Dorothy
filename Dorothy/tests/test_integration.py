"""Desktop boundary regressions using the packaged CPU model and fresh SQLite archives.

Only outbound transports are faked. No real profile, account, web request or UI.
"""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
import ipc
from core import Desktop, checksum
from local_cpu import open_model, torch
import providers
import sources


class DesktopBoundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta = ipc.model_assets()
        cls.model = open_model()
        torch.set_num_threads(1)
        if cls.model.bundle.dev.type != 'cpu' or cls.meta['purpose'] != 'desktop':
            raise RuntimeError('desktop CPU model required')

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(
            prefix='dorothy-integration-', dir=os.environ.get('TEMP'))))
        self.now = 1770000000.
        self.requests = []
        self.answer = '这是本次合成表达。'
        self.enterContext(patch.object(providers, '_post', side_effect=AssertionError('unexpected POST')))
        self.download = self.enterContext(patch.object(sources, '_download',
                                                        side_effect=AssertionError('unexpected public read')))
        self.open()
        self.addCleanup(lambda: self.app.close())

    def open(self):
        self.app = Desktop(self.root, self.model, active=self.meta['personal'],
                           clock=lambda: self.now, transport=self.transport)

    def restart(self):
        self.app.close()
        self.open()

    def transport(self, req):
        self.assertEqual(req.full_url, providers.CATALOG['deepseek'][2])
        data = json.loads(req.data)
        code = data['messages'][-1]['content']
        self.requests.append(data)
        if code == '7 + 8 = ?':
            text = '15'
        elif 'form' in json.loads(code):
            text = self.answer
        else:
            text = '{"understanding":"合成问题","material":"合成素材"}'
        return {'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': text}}]}

    def act(self, op, **fields):
        return self.app.handle({'op': op, **fields})

    def state(self):
        return self.act('hello')['state']

    def enable(self, *, share=True):
        _, _, address, model = providers.CATALOG['deepseek']
        result = self.act('config', provider='deepseek', url=address, model=model,
                          key='fixture-only-not-a-service-key', enable=True, share=share)
        self.assertEqual((result['state']['cloud'], result['state']['share']), (True, share))

    def draft(self, text):
        self.now += 180
        d = self.act('begin', text=text)['draft']
        self.assertTrue(d['reply'].strip())
        self.assertEqual(d['text'], text)
        return d

    def confirm(self, draft):
        return self.act('confirm', token=draft['token'], digest=checksum(draft['reply']))['state']

    def talk(self, text):
        return self.confirm(self.draft(text))['history'][0]

    def inbox(self, action, **params):
        return self.act('inbox', action=action, **params)

    def saved(self):
        # Include the actual committed bytes, not merely GUI counters or a token.
        db = self.app.db
        state = db.execute('SELECT turns,version,body,learned,brain,digest,binding FROM state').fetchone()
        turns, version, body, learned, brain, digest, binding = state
        self.assertEqual(hashlib.sha256(brain).hexdigest(), digest)
        events = db.execute('SELECT id,receipt,kind,ts,utterance,response,cue,meta,peer,'
                            'pinned,excluded,cycles FROM events ORDER BY id').fetchall()
        self.assertEqual(len(events), version)
        notes = db.execute('SELECT peer,k,v,src FROM notes ORDER BY src').fetchall()
        raw = json.dumps([body, learned, events, notes], ensure_ascii=False).encode()
        return (turns, version, binding, digest, hashlib.sha256(raw).hexdigest(),
                db.execute('SELECT provider,enabled,share FROM preferences').fetchone(),
                db.execute('SELECT id FROM contacts WHERE active=1').fetchone()[0])

    def test_same_name_and_identical_notes_keep_distinct_sources(self):
        first = self.act('contact', kind='rename', name='本地来客甲')['state']
        a = first['peer']
        name_a = self.talk('我叫小满')
        shared = '记住：周六观察海边的候鸟'
        common_a = self.talk(shared)
        note_a = self.talk('记住：蓝色纸船放在西窗')
        self.act('label', id=note_a['id'], domain='moment', name='甲的文字标签')
        self.enable()
        # Address-book aliases are unique; two people may give the same spoken name.
        with self.assertRaises(providers.Invalid):
            self.act('contact', kind='add', name='本地来客甲')
        self.assertTrue(self.state()['cloud'] and self.state()['share'])
        other = self.act('contact', kind='add', name='本地来客乙')['state']
        b = other['peer']
        self.assertNotEqual(a, b)
        self.assertEqual((other['id'], other['turns']), (first['id'], 3))
        self.assertEqual((other['contactTurns'], other['pins'], other['history']), (0, 0, []))
        self.assertFalse(other['cloud'] or other['share'])
        self.assertEqual(self.act('trace')['trace']['count'], 0)
        self.assertIn('还没告诉', self.talk('我叫什么？')['reply'])
        for op, args in [('edit', dict(kind='exclude')), ('label', dict(domain='moment', name='误用'))]:
            with self.assertRaises(providers.Invalid):
                self.act(op, id=note_a['id'], **args)
        name_b = self.talk('我叫小满')
        common_b = self.talk(shared)
        self.talk('记住：橙色风筝挂在东墙')
        notes = self.app.db.execute('SELECT peer,k,src FROM notes ORDER BY src').fetchall()
        self.assertEqual(len(notes), 6)
        self.assertEqual([(peer, src) for peer, key, src in notes if key == 'name'],
                         [(a, name_a['id']), (b, name_b['id'])])
        ids = {common_a['id'], common_b['id']}
        self.assertEqual([(peer, src) for peer, _, src in notes if src in ids],
                         [(a, common_a['id']), (b, common_b['id'])])
        self.assertEqual(len({k for _, k, src in notes if src in ids}), 1)
        self.assertEqual(self.requests, [])
        self.enable()
        self.talk('请解释风筝为什么能飞起来')
        self.assertEqual(len(self.requests), 2)
        for payload in self.requests:
            self.assertIn('橙色风筝', str(payload))
            for hidden in ('蓝色纸船', '甲的文字标签', '本地来客甲', '本地来客乙'):
                self.assertNotIn(hidden, str(payload))
        self.talk('我叫小池')
        self.assertEqual([row['id'] for row in self.act('history', filter='hidden')['items']], [name_b['id']])
        state = self.act('contact', kind='select', id=a)['state']
        self.assertFalse(state['cloud'] or state['share'])
        self.assertEqual((state['contactTurns'], state['pins']), (3, 3))
        self.assertEqual(state['history'][0]['labels'][0]['name'], '甲的文字标签')
        self.assertEqual(self.act('history', filter='hidden')['items'], [])
        self.assertIn('小满', self.talk('我叫什么？')['reply'])
        self.assertEqual(len(self.requests), 2)
        self.restart()
        self.assertEqual(self.state()['peer'], a)
        self.assertFalse(self.state()['cloud'] or self.state()['share'])
        self.assertNotIn('橙色风筝', str(self.act('history')))
        self.assertEqual(self.act('trace')['trace']['count'], 4)

    def test_excluded_quote_cannot_reenter_through_a_saved_reply(self):
        marker = '琥珀桥下的青石标记'
        item = self.talk('记住：' + marker)
        # The first echo is from a local skill, the second from a mock language reply.
        self.assertIn(marker, self.talk('我上一句说了什么')['reply'])
        self.enable()
        self.answer = '上次提到的是' + marker + '。'
        self.assertIn(marker, self.talk('请整理上次的观察内容')['reply'])
        self.assertEqual(len(self.requests), 2)
        self.assertTrue(all(marker in str(x) for x in self.requests))
        self.act('edit', id=item['id'], kind='exclude')
        self.restart()
        self.assertEqual(self.state()['pins'], 0)
        self.assertTrue(self.state()['share'])
        self.requests.clear()
        self.answer = '另一段合成文字。'
        self.talk('请解释桥梁的结构')
        self.assertEqual(len(self.requests), 2)
        for wire in self.requests:
            self.assertNotIn(marker, str(wire))
            payload = json.loads(wire['messages'][-1]['content'])
            self.assertEqual(payload['kept'], [])
            self.assertEqual(len(payload['recent']), 2)
            self.assertTrue(all(set(x) == {'user'} for x in payload['recent']))
        self.act('off')
        self.talk('再来一段普通输入')
        self.assertEqual(len(self.requests), 2)

    def test_descriptions_are_not_learning_or_cloud_material(self):
        first = self.talk('开始合成记录')
        second = self.talk('接着记录第二段')
        self.enable()
        before = self.saved()
        measured = self.act('trace')['trace']['recent']
        with self.assertRaises(providers.Invalid):
            self.act('label', id=first['id'], domain='bond', name='尚无前后对照')
        for domain, word in [('moment', '铅灰时刻'), ('moment', '暖色时刻'), ('bond', '草叶关系')]:
            self.act('label', id=second['id'], domain=domain, name=word)
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.requests, [])
        self.restart()
        self.assertEqual(self.saved(), before)
        trace = self.act('trace')['trace']
        self.assertEqual(trace['recent'], measured)
        self.assertEqual(trace['matches'], {'moment': [], 'bond': []})
        self.assertEqual(len(self.state()['history'][0]['labels']), 3)
        self.act('label', id=second['id'], domain='moment', name='铅灰时刻', remove=True)
        self.assertEqual(self.saved(), before)
        self.talk('请说明怎样观察一株植物')
        self.assertEqual(len(self.requests), 2)
        for word in ('铅灰时刻', '暖色时刻', '草叶关系'):
            self.assertNotIn(word, str(self.requests))
        self.act('edit', kind='exclude', id=second['id'])
        self.assertEqual(self.act('history', filter='hidden')['items'][0]['labels'], [])

    def test_references_never_become_turns_or_model_context(self):
        self.talk('记住：周日完成植物观察')
        self.enable()
        before = self.saved()
        self.assertEqual(self.act('begin', text='查资料：香樟树')['reference']['results'], [])
        item = self.inbox('add', kind='manual', source='模拟植物志',
                          text='香樟树属于常绿乔木，枝叶带有明显的樟脑气味，适合种植在温暖湿润的地方。')['inbox']['items'][0]
        self.assertEqual(item['status'], 'pending')
        self.assertEqual(self.inbox('lookup', query='香樟树')['results'], [])
        self.inbox('approve', id=item['id'])
        for prefix in ('查资料：', '搜资料', '查阅资料，', '/find ', '／ＦＩＮＤ：'):
            with self.subTest(prefix=prefix):
                reply = self.act('begin', text=prefix + '香樟树')
                self.assertEqual([r['id'] for r in reply['reference']['results']], [item['id']])
                self.assertIsNone(self.app.wait)
        self.assertIn('notice', self.act('begin', text='查资料：'))
        with self.assertRaises(providers.Invalid):
            self.act('begin', text='/find ' + '长' * 121)
        self.inbox('mute', source_id=item['source_id'])
        self.assertEqual(self.act('begin', text='查资料：香樟树')['reference']['results'], [])
        self.inbox('unmute', source_id=item['source_id'])
        self.restart()
        self.assertEqual(len(self.inbox('lookup', query='香樟树')['results']), 1)
        self.assertEqual(before, self.saved())
        self.assertEqual(self.requests, [])
        self.download.assert_not_called()
        self.talk('请解释植物怎样适应环境')
        self.assertEqual(len(self.requests), 2)
        for word in ('香樟树', '模拟植物志', '樟脑气味'):
            self.assertNotIn(word, str(self.requests))
        self.inbox('withdraw', id=item['id'])
        self.assertEqual(self.inbox('lookup', query='香樟树')['results'], [])

    def test_preset_requires_explicit_read_and_isolated_approval(self):
        self.enable()
        before = self.saved()
        self.inbox('list')
        self.download.assert_not_called()
        feed = ('<rss version="2.0"><channel><item><title>模拟天文资料</title>'
                '<description>蓝色星云的可见光来自稀薄气体与附近恒星发出的辐射。</description>'
                '</item></channel></rss>')
        self.download.side_effect = None
        self.download.return_value = ('application/rss+xml', feed.encode())
        item = self.inbox('preset', key='nasa')['inbox']['items'][0]
        self.download.assert_called_once_with(sources.PRESETS['nasa'][1], preset=True)
        self.assertEqual(self.inbox('lookup', query='蓝色星云')['results'], [])
        self.inbox('approve', id=item['id'])
        self.assertEqual(len(self.inbox('lookup', query='蓝色星云')['results']), 1)
        self.inbox('mute', source_id=item['source_id'])
        with self.assertRaises(providers.Invalid):
            self.inbox('preset', key='nasa')
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(self.inbox('lookup', query='蓝色星云')['results'], [])
        self.assertEqual(before, self.saved())
        self.assertEqual(self.requests, [])

    def test_sleep_rejects_new_inputs_until_wake(self):
        self.talk('记住：明天记录海水温度')
        self.enable()
        self.act('care', kind='sleep')
        self.restart()
        before = self.saved()
        self.now += 7200
        for text in ('普通对话', '记住：不应被记下', '查资料：海水', '喂食', '别叫醒我'):
            result = self.act('begin', text=text)
            self.assertTrue(result['state']['body']['asleep'])
            self.assertIsNone(self.app.wait)
        for op, fields in [
                ('contact', dict(kind='add', name='新来客')),
                ('inbox', dict(action='add', text='不允许睡眠中新增的合成资料内容。')),
                ('inbox', dict(action='preset', key='nasa')),
                ('inbox', dict(action='fetch', url='https://fixture.invalid/')),
                ('test', {})]:
            with self.subTest(op=op), self.assertRaises(providers.Invalid):
                self.act(op, **fields)
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.requests, [])
        self.download.assert_not_called()
        woke = self.act('begin', text='醒醒')['state']
        self.assertFalse(woke['body']['asleep'])
        self.assertEqual((woke['turns'], woke['updates'], woke['pins']), (1, 0, 1))
        self.assertEqual(woke['history'][-1]['cycles'], 1)
        self.assertEqual(self.requests, [])
        self.act('test')
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0]['messages'][-1]['content'], '7 + 8 = ?')
        self.assertNotIn('海水温度', str(self.requests))

    def test_pending_blocks_other_writes_cancel_and_reboot_do_not_learn(self):
        a = self.state()['peer']
        b = self.act('contact', kind='add', name='已存在的对话者')['state']['peer']
        self.act('contact', kind='select', id=a)
        initial = self.talk('第一次合成接触')
        self.enable()
        before = self.saved()
        first = self.draft('请分析第一段合成问题')
        for op, fields in [
                ('contact', dict(kind='select', id=b)),
                ('contact', dict(kind='add', name='不会新建')),
                ('contact', dict(kind='rename', name='不会改名')),
                ('create', dict(name='不会生成的档案')),
                ('select', dict(id=self.app.store.uid)),
                ('edit', dict(kind='pin', id=initial['id'])),
                ('label', dict(domain='moment', id=initial['id'], name='不会留下')),
                ('inbox', dict(action='preset', key='nasa')),
                ('care', dict(kind='sleep')), ('test', {}),
                ('confirm', dict(token=first['token'], digest=checksum('不匹配')))]:
            with self.subTest(op=op), self.assertRaises(providers.Invalid):
                self.act(op, **fields)
        self.assertEqual(self.saved(), before)
        self.act('cancel', token=first['token'])
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.act('trace')['trace']['count'], 1)
        self.assertEqual(len(self.requests), 2)
        self.download.assert_not_called()
        second = self.draft('记住：未显示的资料')
        self.restart()
        self.assertIsNone(self.app.wait)
        with self.assertRaises(providers.Invalid):
            self.confirm(second)
        self.assertEqual(self.saved(), before)
        self.assertEqual((self.state()['pins'], self.state()['updates']), (0, 0))
        done = self.draft('记住：真正显示的资料')
        final = self.confirm(done)
        self.assertEqual((final['turns'], final['updates'], final['pins']), (2, 1, 1))
        after = self.saved()
        self.restart()
        with self.assertRaises(providers.Invalid):
            self.act('confirm', token=done['token'], digest=checksum('不是显示的文字'))
        duplicate = self.confirm(done)
        self.assertEqual(self.saved(), after)
        self.assertEqual(duplicate['history'], final['history'])
        self.assertEqual(self.act('trace')['trace']['count'], 2)
        self.assertEqual(len(self.requests), 2)

    def test_sqlite_abort_rolls_back_receipt_notes_and_peer_state(self):
        self.talk('我叫小岚')
        before = self.saved()
        trace = self.act('trace')
        # Temporary trigger exists only in this disposable profile's connection.
        self.app.db.execute("""CREATE TEMP TRIGGER integration_abort BEFORE UPDATE ON state
                               BEGIN SELECT RAISE(ABORT,'fixture abort'); END""")
        draft = self.draft('我叫小沐')
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'fixture abort'):
            self.confirm(draft)
        self.assertIsNone(self.app.wait)
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.act('trace'), trace)
        self.assertEqual(self.act('history', filter='hidden')['items'], [])
        self.restart()
        with self.assertRaises(providers.Invalid):
            self.confirm(draft)
        self.assertEqual(self.saved(), before)
        self.assertIn('小岚', self.talk('我叫什么？')['reply'])
        self.assertEqual(self.state()['turns'], 2)
        self.assertEqual(self.state()['updates'], 1)

    def test_damaged_archive_cannot_replace_a_healthy_selection(self):
        event = self.talk('记住：无花果树正在生长')
        self.act('label', id=event['id'], domain='moment', name='模拟描述')
        self.act('care', kind='sleep')
        self.act('care', kind='wake')
        old_uid = self.app.store.uid
        original = self.saved()
        old_path = (self.root / (old_uid + '.db')).resolve(strict=True)
        self.assertEqual(old_path.parent, self.root.resolve())
        healthy = self.act('create', name='独立对照')['state']['id']
        self.talk('我叫小雨')
        before = self.saved()
        # The archive is both readable and complete immediately before damage.
        restored = self.act('select', id=old_uid)['state']
        self.assertEqual(self.saved(), original)
        self.assertEqual(restored['history'][-1]['labels'][0]['name'], '模拟描述')
        self.act('select', id=healthy)
        self.assertEqual(self.saved(), before)
        # Keep row counts and the saved snapshot intact; damage only committed text.
        with closing(sqlite3.connect(old_path)) as separate, separate:
            changed = separate.execute("UPDATE events SET response=? WHERE id=?", ('模拟损坏', event['id']))
            self.assertEqual(changed.rowcount, 1)
        with self.assertRaisesRegex(providers.Invalid, '经历日志'):
            self.act('select', id=old_uid)
        self.assertEqual(self.saved(), before)
        self.restart()
        self.assertEqual(self.app.store.uid, healthy)
        self.assertEqual(self.saved(), before)
        self.assertNotIn('无花果', str(self.act('history')))
        with closing(sqlite3.connect(old_path)) as separate:
            self.assertEqual(separate.execute('SELECT response FROM events WHERE id=?',
                                              (event['id'],)).fetchone()[0], '模拟损坏')
        self.assertEqual(self.requests, [])


if __name__ == '__main__':
    unittest.main()
