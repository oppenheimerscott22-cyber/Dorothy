"""Offline contract for binding.py. No datasets, user history or model."""
from collections import Counter
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent / 'engine' if HERE.name == 'tests' else HERE))
try:
    from binding import bind, focus
finally:
    sys.path.pop(0)


def pair(a, b, first, other, focus, join='；', opening='答应陪我'):
    return (a + opening + '，后来' + first + join +
            b + opening + '，后来' + other + '。这次我决定再约' + focus + '。')


def pairs(s):
    return Counter(zip(s,s[1:]))


class BindingTests(unittest.TestCase):
    def test_same_bigrams_are_not_the_same_assignment(self):
        a = pair('小林','小叶','准时到了','临时改期','小林','；').replace('。这次','；这次')
        b = pair('小林','小叶','临时改期','准时到了','小林','；').replace('。这次','；这次')
        self.assertEqual((len(a),Counter(a),pairs(a)),(len(b),Counter(b),pairs(b)))
        self.assertEqual(bind(a),('准时到了','临时改期'))
        self.assertEqual(bind(b),('临时改期','准时到了'))

    def test_permutation_of_slot_name_and_question(self):
        # No evaluation of these arbitrary operations is meaningful.
        names = [('小春','小秋'),('阿远','阿星'),('老章','老冯'),
                 ('甲','乙'),('林舟','苏晨'),('A','B'),('Mia','Alex'),('小A','小B')]
        changes = [('带来一根蓝绳','带来一卷黄纸'),('写下东边','写下西边'),
                   ('没有拿走旧本','拿走了旧本'),('约在雨后','约在天亮前')]
        for a,b in names:
            for z,w in changes:
                for sep in ('；','。','，','\n'):
                    with self.subTest(names=(a,b),event=z,separator=sep):
                        self.assertEqual(bind(pair(a,b,z,w,a,sep)),(z,w))
                        self.assertEqual(bind(pair(b,a,w,z,a,sep)),(z,w))
                        self.assertEqual(bind(pair(a,b,z,w,b,sep)),(w,z))

    def test_local_reference_is_separate_from_anonymous_pair(self):
        for left,right in [('小云','小雨'),('阿山','阿禾'),('安宁','林松'),('甲','乙')]:
            for target in (left,right):
                text = pair(left,right,'在北门等','没有见面',target)
                anon = bind(text)
                self.assertEqual(focus(text),(target,anon[0]))
                self.assertFalse(any(name in s for name in (left,right) for s in anon))

    def test_question_and_separate_sentence_boundaries(self):
        events = '小北答应代取书，结果带了两本；小南答应代取书，结果没有去。'
        for q in ('小南呢？','还记得小南那次吗？','小南上次怎么样？',
                  '下一次，我打算让小南负责。','我想起的是小南。',
                  '下回如果再见到小南，你觉得会怎样？'):
            self.assertEqual(bind(events+q),('没有去','带了两本'),q)

    def test_repeated_own_subject_is_not_a_third_person(self):
        text = '小南答应送信，后来小南及时送到了；小北答应送信，后来小北只送回信封。请再联系小北。'
        self.assertEqual(bind(text),('只送回信封','及时送到了'))
        text = '第一次小南答应送信，后来只送回信封。第二次小北答应送信，后来及时送到了。下回还是找小北。'
        self.assertEqual(bind(text),('及时送到了','只送回信封'))

    def test_object_in_introduction_and_named_reference(self):
        text = '我约了小林，后来按约出现；我约了小安，后来另选了时间。下次再找小安。'
        self.assertEqual(bind(text),('另选了时间','按约出现'))
        text = '陈晴说会把东西交给我，结果交了；张吉说会把东西交给我，结果没交。下次让陈晴负责。'
        self.assertEqual(bind(text),('说会把东西交给我，结果交了','说会把东西交给我，结果没交'))

    def test_shared_negation_attribution_and_repair_are_not_stripped(self):
        text = '小春没答应，后来打了电话；小秋没答应，后来没有打电话。找小秋。'
        self.assertEqual(bind(text),('没答应，后来没有打电话','没答应，后来打了电话'))
        text = '小春原本说会到，实际没来；小秋原本说会到，实际来了。小春呢？'
        self.assertEqual(bind(text),('原本说会到，实际没来','原本说会到，实际来了'))
        text = '小春答应了，后来没去。更正：小春是去了；小秋答应了，后来没去。再找小春。'
        x,y = bind(text)
        self.assertIn('没去',x)
        self.assertIn('更正',x)
        self.assertIn('是去了',x)
        self.assertNotIn('更正',y)
        self.assertNotIn('小春',x)
        self.assertNotIn('小秋',y)
        self.assertEqual(bind('据说小秋按约出现；据说小春没有出现。再约小春。'),
                         ('据说没有出现','据说按约出现'))

    def test_nested_speech_keeps_its_source_and_polarity(self):
        text = '阿岚转述：“他说‘没到’，后来才改口。”；阿宁转述：“他说‘到了’，之后没再改口。”再问阿宁。'
        x,y = bind(text)
        self.assertTrue(x.startswith('转述'))
        self.assertTrue(y.startswith('转述'))
        self.assertIn('‘到了’',x)
        self.assertIn('没再改口',x)
        self.assertIn('‘没到’',y)
        self.assertIn('后来才改口',y)
        self.assertNotIn('再问',x+y)
        self.assertEqual(bind('小北说“我没去；我等了你。”；小南说“我去了；我等了你。”再问小北。'),
                         ('说“我没去;我等了你。”','说“我去了;我等了你。”'))

    def test_no_anonymous_guess_or_cross_assignment(self):
        for text in (
            '今天答应出门；明天答应回来。还是今天。',
            '早上说不来，晚上又说要来。现在想问早上。',
            '我明天跑步，后天看书，还是明天吧。',
            '我们去了河边，他们去了镇上。再找他们。',
            '她说会来，他说不来。下回找她。',
            '小桥下面有人，小路旁边没人。再选小桥。',
            '公园说要开门，影院说要关门。这次找公园。',
            '图书馆：关门了；公园：有人在。还是公园。',
            '散步：去了河边。骑车：绕湖一周。下次我选散步。',
            '画画让我放松，听歌让我清醒。今天我选画画。',
            '小明答应了，后来准时到了。再找小明。',
            '小安说要来。过几天说没法来。下回再找小安。',
            '小安答应了。后来短信说没接通。下次我选小安。',
            '小明说小林会来；小林说小明会来。再找小林。',
            '小明和小春答应了；小林没答应。再联系小明。',
            '小明答应了，后来带小陈到场；小叶答应了，后来没来。我再约小明。',
            '小林答应了，小叶没有来，小北也没来。下回再找小叶。',
            '小林来了，小叶没来，小林改口说没到。下次我再找小林。',
            '小林来了，小叶没来。下回我想约小林的表妹。',
            '小林说到场，小叶说没到。你想约小林还是约小叶？',
            '小林到了，小叶没来。有人说要找小林。',
            '小林到了，小叶没来。有人说“应该找小林”。',
            '小林到了，小叶没来。你会找谁？',
            '小林到了，小叶没来。我决定约小方。',
            '小林到了，小叶没来。我决定约小林子。',
            '小林到了，小叶到了。我决定约小林。',
            '小林说“等我；小叶不来”。我再找小林。',
            '小林说“明天来；小叶说好。我再问小叶。',
            '小林来过。小叶离开。前者跟后者一起走。我约小叶。',
        ):
            with self.subTest(text=text):
                self.assertIsNone(bind(text))
                self.assertIsNone(focus(text))

    def test_total_bounded_and_no_carry_between_calls(self):
        x = pair('小林','小叶','准时到了','临时改期','小叶')
        expected = ('临时改期','准时到了')
        for bad in (None,False,b'',123,{},'', '  ', '。'*4000, '“'*4000, 'a'*4000,
                    '\x00'+x,'\u200b'+x,'\ud800'+x,' '*4001+x, '我说：'+x):
            self.assertIsNone(bind(bad))
            self.assertIsNone(focus(bad))
            self.assertEqual(bind(x),expected)


if __name__ == '__main__':
    unittest.main()
