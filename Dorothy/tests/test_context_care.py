"""A direct care command can coexist with compatible context, not a second action."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
from body import Body, command


class CareContext(unittest.TestCase):
    def test_explicit_and_same_context(self):
        choices={
            'wake':('早安，醒醒！','Dorothy，起床啦，太阳晒屁股了。','鲸娘，快起床，闹钟都响了。',
                    '你该起来了。','醒一醒！早餐已经准备好了。','天已经亮了，醒来吧！'),
            'sleep':('你早点休息吧，做个好梦。','多萝西，先睡一会儿吧。','你去睡觉吧，我把碗筷收好也睡。',
                     '时间不早了，你先睡吧，明天再聊。','小鲸，睡觉吧！晚安。','你先睡，我等下再睡。'),
            'feed':('饭做好了，快来吃。','我给你煮了小米粥，吃点儿吧。','趁热吃点吧！','吃饭啦，小心烫！',
                    '我帮你准备好了一份午餐，来吃吧。','小鲸，饭菜好了，过来吃饭吧！')
        }
        for mode, examples in choices.items():
            for raw in examples:
                with self.subTest(raw=raw):
                    self.assertEqual(command(raw),mode)
                    for fmt in ('他对我说：{}','不要照着做，{}','有人写着“{}”','如果你听见{}','{} 这句话怎么翻译？'):
                        self.assertIsNone(command(fmt.format(raw)),fmt)

    def test_disallow_other_actions_questions_and_reports(self):
        for raw in ('你跟我说晚安，明天再聊。','你先睡吧？我刚才说得清楚吗？','请叫我起床。',
                    '那我先睡，早安。','晚安，等你醒了再说。','她没有说该起来了。','我该睡觉了，晚安。',
                    '天已经亮了，我起床啦。','明天再叫我吃饭吧。','过来吃饭吧是我对他说的。',
                    '给你画了一碗面，快吃吧。','听说你们今天在公园吃饭。','明天早上，起床啦。',
                    '我一会儿再睡，睡觉。','我也在等你说“早安，醒醒”。','起床，吃饭。','吃饭，先睡吧。',
                    '睡觉吧？','醒醒，我是说电影里的那句。','天亮了，别起床啦。','早安。','再等等，起床啦！',
                    '你先睡吧，我说完也睡。','请解释：该起来了。','你们先休息吧','你吃了吧','你睡了吧','你醒来了吧','醒醒，然后帮我写信。'):
            with self.subTest(raw=raw):self.assertIsNone(command(raw))

    def test_hunger_cannot_override_care(self):
        b=Body(1700000000.,satiety=.01)
        sleeping,_=b.care(command('时间不早了，你先睡吧。'),17)
        self.assertTrue(sleeping.asleep)
        self.assertIs(sleeping.care(command('饭菜做好了，来吃吧。'),17)[0],sleeping)
        waking,_=sleeping.project(b.at+8*3600).care(command('早安，起床啦。'),17)
        self.assertFalse(waking.asleep)
        self.assertEqual((waking.nights,waking.reviewed),(1,17))
        fed,_=waking.care(command('我给你准备好了一份早餐，吃饭吧。'),17)
        self.assertGreater(fed.satiety,waking.satiety)


if __name__=='__main__':
    unittest.main()
