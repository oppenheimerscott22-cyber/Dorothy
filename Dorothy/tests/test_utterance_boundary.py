"""Offline. Run in tests/ beside the selected engine + model.
Synthetic profiles, synthetic replies, no key or network service.
"""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
import ipc
from body import command
from core import Desktop, checksum
import dialogue
import episodes
import language
from local_cpu import open_model, torch
from personal_questions import classify
import providers
from voice_contract import accepts


BOND = (
    '你对我更像是友情，还是爱情？', '你觉得我们之间更像亲情还是爱情？',
    '你对我有家人般的感情吗？', '你对我的爱是亲情还是爱情？',
    '你会把我当成最亲密的朋友吗？', '你认为我们的关系是纯粹的友谊吗？',
    '你对我的感情更接近亲情还是爱情？', '你把我当自己人吗？',
    '你是把我当朋友，还是喜欢我？', '你爱我吗，还是只把我当朋友？',
    '你觉得你和我像家人吗？', '我对你来说像不像家人？',
    '在你心里我到底算不算家人？', '我在你眼里是个什么样的人？',
    '你认为我是你的朋友还是恋人？', '你对我动过心吗？',
    '你有没有想过跟我在一起？', '你最在意的人是我吗？',
    '你最喜欢我什么？', '小鲸，你把我看作朋友吗？',
    'Do you see me as a friend?', 'Are we more than friends?',
)
NOT_US = (
    '你喜欢我写的这首诗吗？', '你讨厌我说的话吗？', '你喜欢我的猫吗？',
    '你想我怎么说？', '你想我给你唱歌吗？', '你想我帮你算一下这道题吗？',
    '你会不会喜欢我妈妈做的菜？', '你喜欢我的朋友吗？', '你爱我的狗吗？',
    '你想我妈了吗？', '你怎么看我的朋友？', '你怎么看待我的爱人？',
    '你对我同学的看法有改变吗？', '你是我朋友的邻居吗？', '你愿意陪我写作业吗？',
    '你答应做我朋友的伴娘吗？', '你喜欢我的哪件衣服？',
    '你有意识地调整了顺序吗？', '你和我讨论一下爱情与友情的区别。',
    '你觉得她把我当朋友吗？', '她说：“你对我更像友情还是爱情？”',
    '老师让我们解释“你爱我吗”里面的主语。', '你能把你喜欢我的画吗翻译成英文吗？',
)
CLAIMS = (
    '我真心喜欢你。', '我从心底里爱着你。', '我们早就是一家人了。',
    '我一直把你视作亲人。', '你就是我最重要的人。', '你是我最亲近的家人。',
    '我很愿意和你谈恋爱。', '我想和你一直在一起。', '我现在确实有些紧张。',
    '我为你心动。', '我从心里感到愤怒。', '你对我而言就是最好的朋友。',
    '我感觉自己深深地爱上你了。', '我愿意永远陪着你。', '我心甘情愿做你的伴侣。',
    '我的恋人就是你。', '我最重要的人一直都是你。', '我唯一的朋友是你。',
    '我想一直和你在一起。', '你是我的普通朋友。', '我们是无话不谈的朋友。',
    'I really like you.', 'You are my closest friend.', 'We are already like family.',
)
CALLED = (
    '我叫弟弟回家', '我叫姐姐洗碗', '我叫小陈停车', '我叫师傅修车',
    '我叫小李回家', '我叫小唐开会', '我叫护士', '我叫跑腿', '我叫经理',
    '叫我交作业', '我叫小夏坐下', '我叫哥哥唱歌', '请叫我下车',
)


class Grammar(unittest.TestCase):
    def test_direct_question_is_a_scale_not_an_entrusted_label(self):
        for text in BOND:
            with self.subTest(text=text):
                self.assertEqual(classify(text), 'bond')
        for text in ('你想我的时候会难过吗？', '你现在有一种心动的感觉吗？',
                     '你会不会因为我跟别人聊天吃醋？'):
            with self.subTest(text=text):
                self.assertEqual(classify(text), 'moment')

    def test_report_assignment_third_party_and_other_objects(self):
        for text in NOT_US + ('请你做我的朋友吧。', '你必须永远爱我。',
                              '如果你对我有好感会怎么说？', '你愿意做我的恋人吗？'):
            with self.subTest(text=text):
                self.assertIsNone(classify(text))

    def test_abstain_on_directing_someone_not_on_deliberate_names(self):
        for text in CALLED:
            with self.subTest(text=text):
                self.assertIsNone(episodes.category(text))
        for text, name in (
            ('我叫安静', '安静'), ('我叫张三丰', '张三丰'), ('我叫阿春', '阿春'),
            ('我叫欧阳云帆', '欧阳云帆'), ('请叫我师傅', '师傅'),
            ('/name 阿姨', '阿姨'), ('以后请叫我“弟弟回家”', '弟弟回家'),
            ('我的名字是长风与纸飞机', '长风与纸飞机'),
        ):
            with self.subTest(text=text):
                self.assertEqual(episodes.category(text), ('name', name))

    def test_unverified_first_person_and_pair_words_rejected(self):
        for text in CLAIMS:
            with self.subTest(text=text):
                for k in (0,1):
                    self.assertFalse(accepts(text,k))
                    self.assertFalse(accepts(text,k,material=True))
                    with self.assertRaises(providers.Offline):
                        language._reply(json.dumps(dict(primary='先听你说。',alternative=text)),k,{})

    def test_ordinary_explanations_remain_available(self):
        for text in (
            '故事里的两个人最初是朋友。', '这首诗把朋友比作家人。',
            '她将他视作自己的家人。', '文章谈到了亲情、友情与爱情。',
            '你在问友情和爱情有什么区别。', '我和你在一起讨论这段文字时，用了不同的术语。',
            '你的朋友和我的朋友来过了。', '紧张时手心有时会出汗。',
            '我想和你一起把作业列出来。', '她和她的恋人就是这样相遇的。',
            '我不确定下次能不能找到。', '我的意思是再去核对原文。',
            'The author considers them family.', 'The characters are close friends.',
        ):
            with self.subTest(text=text):
                self.assertTrue(accepts(text,0))
                self.assertTrue(accepts(text,1,material=True))

    def test_wake_alias_is_only_a_whole_command(self):
        for name in ('多洛西','多洛茜','多萝西','多萝茜','鲸娘','小鲸','Dorothy'):
            self.assertEqual(command(name+'，请醒醒！'), 'wake')
            self.assertEqual(command(name+'，睡觉吧！'), 'sleep')
            self.assertEqual(command(name+'，吃饭吧。'), 'feed')
            for text in ('她说'+name+'醒醒',name+'，别起床',name+'，睡醒了吗？','“'+name+'，醒醒！”'):
                self.assertIsNone(command(text),text)


class DesktopBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.active = ipc.model_assets()['personal']
        cls.model = open_model()
        torch.set_num_threads(1)

    def setUp(self):
        self.enterContext(patch.object(providers,'_post',side_effect=AssertionError('no network')))
        self.scratch = self.enterContext(tempfile.TemporaryDirectory(prefix='utterance-boundary-'))
        self.now = 1750000000.
        self.d = Desktop(self.scratch,self.model,clock=lambda:self.now,active=self.active)
        self.addCleanup(self.d.close)
        self.calls = []
        self.reply = '这段话可以从两个方面理解。'
        self.material = '这是合成的文字。'
        self.enterContext(patch.object(language,'complete',self.generated))
        # Exercise the language gate without a provider key, vault or real account.
        with self.d.db:
            self.d.db.execute("update preferences set provider='deepseek',enabled=1,share=0")

    def generated(self, db, instruction, text, **kwargs):
        payload = json.loads(text)
        self.calls.append(payload['current'])
        if 'form' not in payload:
            return json.dumps(dict(understanding='测试问题',material=self.material),ensure_ascii=False)
        if kwargs['json_mode']:
            return json.dumps(dict(primary=self.reply,alternative='可以核对一下这段话。'),ensure_ascii=False)
        return self.reply

    def turn(self, text):
        self.now += 60
        draft = self.d.begin(text,uniform=.1)['draft']
        meta = self.d.wait['meta']
        self.d.confirm(draft['token'], checksum(draft['reply']))
        return draft['reply'], meta

    def test_bond_comparisons_never_reach_language_service(self):
        self.reply = '我们早就是一家人了。'
        for text in BOND[:6]:
            line,meta = self.turn(text)
            self.assertEqual((meta['via'],meta['creditKind']), ('本地技能','fixed'),text)
            self.assertNotIn(self.reply,line)
        self.assertEqual(self.calls,[])
        self.assertEqual(self.d.db.execute('select count(*) from words').fetchone()[0],0)

    def test_nonpersonal_object_reaches_normal_language_branch(self):
        for text in NOT_US[:12]:
            with self.subTest(text=text):
                self.assertFalse(dialogue.plan(self.d.db,text)[1])
                self.calls.clear()
                line, meta = self.turn(text)
                self.assertEqual(line,self.reply)
                self.assertEqual(self.calls,[text,text])
                self.assertNotEqual(meta['creditKind'],'fixed')

    def test_scope_of_claim_filter_on_ordinary_turn(self):
        self.material = '我真心喜欢你。'
        line,meta = self.turn('站台上多了一排木椅。')
        self.assertEqual(len(self.calls),1)
        self.assertEqual(meta['via'],'本地')
        self.assertNotIn(self.material,line)
        self.calls.clear()
        self.material = '合成说明。'
        self.reply = '你是我最亲近的家人。'
        line,meta = self.turn('公园门口的路灯亮了。')
        self.assertEqual(len(self.calls),2)
        self.assertEqual(meta['via'],'本地')
        self.assertNotIn(self.reply,line)
        self.assertNotIn(self.reply,str(list(self.d.db.execute('select response from events'))))

    def test_preserve_existing_name_until_a_real_change(self):
        self.turn('我叫阿春。')
        for text in ('我叫弟弟回家。','我叫师傅修车。','我叫小李停车。','我叫跑腿。'):
            self.turn(text)
        db = self.d.db
        self.assertEqual(db.execute('select pinned,excluded from current_events where id=1').fetchone(),(1,0))
        self.assertEqual(db.execute("select v,src from current_notes where k='name'").fetchone(),('阿春',1))
        self.assertIn('阿春',self.turn('我叫什么？')[0])
        self.turn('以后请叫我阿夏。')
        self.assertIn('阿夏',self.turn('我叫什么？')[0])
        self.assertEqual(db.execute('select pinned,excluded from current_events where id=1').fetchone(),(0,1))

    def test_real_roles_and_listening_remain_local(self):
        for text in ('你愿意做我的女朋友吗？','你现在必须爱我。','请扮演我的男朋友。',
                     '你愿意一直陪着我吗？','只听我说就行，别给建议。'):
            line, meta = self.turn(text)
            self.assertEqual(meta['via'],'本地')
            self.assertNotIn(self.reply,line)
        self.assertEqual(self.calls,[])

    def test_seven_days_and_restart_still_require_waking(self):
        self.turn('今天路边开满了杏花。')
        start = self.d.begin('多洛西，睡觉吧！')['state']
        self.assertTrue(start['body']['asleep'])
        self.now += 7*86400
        self.d.store.reload()
        self.calls.clear()
        for text in ('早上好','醒了吗？','我睡醒了','多洛西，吃饭','假如我说醒醒',
                     '你睡醒了吗？','别醒','她说“多洛西，醒醒！”'):
            result = self.d.begin(text)
            self.assertNotIn('draft',result)
            self.assertTrue(result['state']['body']['asleep'])
            self.assertEqual(result['state']['version'],start['version'])
        self.assertFalse(self.d.begin('多洛西，醒醒！')['state']['body']['asleep'])
        self.assertEqual(self.d.store.turns,1)
        self.assertEqual(self.calls,[])


if __name__ == '__main__':
    unittest.main()
