"""Short corrections stay pending. Only synthetic excerpts and in-memory SQLite."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
import inbox


def bulletin(detail):
    return ('沿河文化馆在布告栏贴出了春季工作记录，备注栏写着：' + detail
            + '。原始记录由档案室妥善保管，借阅时可以核对纸本。')


def call(db, action, **args):
    return inbox.handle(db, dict(op='inbox', action=action, **args), 1730000000)


class RevisionSlots(unittest.TestCase):
    def setUp(self):
        net = patch.object(inbox.sources, 'fetch', side_effect=AssertionError('offline'))
        net.start()
        self.addCleanup(net.stop)

    def retained(self, left, right):
        old, new = bulletin(left), bulletin(right)
        a, b = inbox._Signature(old), inbox._Signature(new)
        self.assertEqual(inbox._relation(a, b), 'revision')
        self.assertEqual(inbox._relation(b, a), 'revision')
        with closing(sqlite3.connect(':memory:')) as db:
            first = call(db, 'add', text=old)['inbox']['items'][0]
            call(db, 'approve', id=first['id'])
            result = call(db, 'add', text=new, source='现场核对')
            update = result['inbox']
            self.assertEqual(update['stats'], dict(accepted=1, duplicate=0, blocked=0, limited=0))
            self.assertEqual(update['intake']['revisions'], 1)
            self.assertIn('关键差异', result['notice'])
            self.assertEqual((update['pending'], update['approved']), (1, 1))
            self.assertEqual(update['items'][0]['excerpt'], new)
            self.assertEqual([r['id'] for r in inbox.lookup(db, '文化馆')], [first['id']])
            repost = call(db, 'add', text='【转载】'+new.replace('，', '   '), source='抄送')['inbox']
            self.assertEqual(repost['stats']['duplicate'], 1)
            self.assertEqual(repost['intake']['revisions'], 0)
            self.assertEqual((repost['pending'], repost['approved']), (1, 1))

    def test_weekday_still_visible_inside_frequency_and_week_offset(self):
        for prefix in ('本周', '每周', '下周', '上周', '隔周', '第二周', '每个星期', '这礼拜'):
            with self.subTest(prefix=prefix):
                self.retained(prefix+'二清早清点书目', prefix+'六清早清点书目')

    def test_conditions_and_opposite_steps(self):
        for old, new in (
            ('单日发放工具', '双日发放工具'),
            ('奇数排先领取', '偶数排先领取'),
            ('工作日接待散客', '休息日接待散客'),
            ('朗读前敲铃', '朗读后敲铃'),
            ('取景时合上遮光板', '取景时掀开遮光板'),
            ('调试时拧紧固定螺丝', '调试时拧松固定螺丝'),
            ('记录时取出隔片', '记录时放入隔片'),
            ('演示时接通电源', '演示时断开电源'),
        ):
            with self.subTest(old=old, new=new):
                self.retained(old, new)

    def test_role_work_material_and_artifact(self):
        for old, new in (
            ('视频的剪辑人是沈林', '视频的剪辑人是沈桐'),
            ('由宋安平主持朗读', '由宋雨平主持朗读'),
            ('图册的名称为山前古道', '图册的名称为山前旧道'),
            ('合唱曲目《河湾里的春日清晨》', '合唱曲目《河湾里的春日清晨曲》'),
            ('版画用梨木雕刻', '版画用桦木雕刻'),
            ('花圃留给孩子种豌豆', '花圃留给孩子种蚕豆'),
            ('玻璃柜里陈列的是修复后的铜灯', '玻璃柜里陈列的是修复后的石印'),
            ('初次办理请出示借阅证', '初次办理请出示学生证'),
        ):
            with self.subTest(old=old, new=new):
                self.retained(old, new)

    def test_ordinary_edits_are_not_new_facts(self):
        raw = bulletin('本周日早上打开琴盒，曲谱选自《岛上的信》')
        with closing(sqlite3.connect(':memory:')) as db:
            call(db, 'add', text=raw)
            for copy in (
                '【转载自：文化周刊】'+raw,
                '来源：公共文化简讯。'+raw.replace('，', '  '),
                raw+'（责任编辑：纸本资料组）',
                raw.replace('纸本', '纸稿').replace('《', '').replace('》', ''),
                raw.replace('《岛上的信》', '《岛上 的 信》'),
                raw.replace('春季工作记录', '春季工作纪要'),
                raw.replace('妥善保管', '仔细保管'),
                raw.replace('打开琴盒', '掀开琴盒'),
                raw.replace('原始记录', '原记录'),
            ):
                with self.subTest(copy=copy):
                    out = call(db, 'add', text=copy, title='异地排版')['inbox']
                    self.assertEqual(out['stats']['duplicate'], 1)
                    self.assertEqual(out['intake']['revisions'], 0)
                    self.assertEqual(out['pending'], 1)

    def test_role_or_title_does_not_capture_the_next_clause(self):
        for old, new in (
            ('片名是《鹿鸣》，首场放映', '片名是《鹿鸣》，首次放映'),
            ('相片按通用规范登记', '相片按通用标准登记'),
            ('由负责人认真整理', '由负责人仔细整理'),
            ('采用的文字近期再议', '采用的文字稍后再议'),
        ):
            with self.subTest(old=old, new=new):
                a, b = map(inbox._Signature, (bulletin(old), bulletin(new)))
                self.assertEqual(inbox._relation(a, b), 'duplicate')
                self.assertEqual(inbox._relation(b, a), 'duplicate')

    def test_in_batch_revisions_and_their_reprints(self):
        old = bulletin('每周二下午整理旧书')
        new = old.replace('周二', '周六')
        last = new.replace('下午', '上午')
        batch = '\n\n'.join([old, new, '转载：'+old, last, '【转发】'+new])
        with closing(sqlite3.connect(':memory:')) as db:
            out = call(db, 'add', text=batch, kind='file')['inbox']
            self.assertEqual(out['stats'], dict(accepted=3, duplicate=2, blocked=0, limited=0))
            self.assertEqual(out['intake']['revisions'], 2)
            self.assertEqual([row['excerpt'] for row in out['items']], [old, new, last])
            self.assertFalse(inbox.lookup(db, '旧书'))
            self.assertEqual(call(db, 'add', text=new)['inbox']['stats']['duplicate'], 1)


if __name__ == '__main__':
    unittest.main()
