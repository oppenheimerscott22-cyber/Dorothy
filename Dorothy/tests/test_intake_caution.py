"""A soft hint is neither a new rejection rule nor an automatic approval."""
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
import inbox


class IntakeCueTest(unittest.TestCase):
    def test_advisory_only(self):
        db = sqlite3.connect(':memory:', isolation_level='IMMEDIATE')
        self.addCleanup(db.close)
        def call(action='list', **opts):
            return inbox.handle(db, dict(op='inbox', action=action, **opts), 1700001.)['inbox']
        text = '那一摞旧杂志每本六元，挑中的给我留言。我周五下午从图书馆门口经过，到时把杂志带到长椅旁。'
        data = call('add', source='书友随笔', title='整理书架', text=text)
        self.assertEqual((data['pending'], data['approved']), (1, 0))
        original = data['items'][0]
        self.assertIn('可能', original['caution'])
        self.assertEqual(call()['items'], [original])
        self.assertEqual(inbox.lookup(db, '旧杂志'), [])
        self.assertNotIn('caution', {a[1] for a in db.execute('pragma table_info(inbox_items)')})
        call('approve', id=original['id'])
        approved = call(status='approved')['items'][0]
        self.assertNotIn('caution', approved)
        self.assertEqual(approved['excerpt'], text)
        self.assertEqual(inbox.lookup(db, '旧杂志')[0]['excerpt'], text)
        call('withdraw', id=original['id'])
        self.assertEqual(inbox.lookup(db, '旧杂志'), [])

    def test_related_not_scattered(self):
        for text in ('门票二十元，场馆入口设有无障碍通道，周一闭馆。',
                     '请在下面写上名字，志愿者会按顺序发放材料。',
                     '今天买菜花了十块钱，回家路上又花了十块钱买水。',
                     '每本六元。' + '两座城市之间的公路依山傍水。' * 10 + '感兴趣的同学请给我留言。',
                     '课上老师讲解如何识别“每本六元，挑中的给我留言”这样的推销话术。'):
            with self.subTest(text=text):
                self.assertEqual(inbox._caution('', text), '')
        for text in ('剩下的画册每本三十六，想看的朋友挑好封面颜色发给我。',
                     '请留下尺码，我明天统一核算运费，按收件地址的距离分摊。'):
            self.assertTrue(inbox._caution('', text))


if __name__ == '__main__':
    unittest.main()
