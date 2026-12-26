"""Pure, no model or storage. The question chooses only a readout scale."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / 'engine' if HERE.name == 'tests' else HERE / 'candidate'
sys.path.insert(0, str(ROOT))
try:
    from personal_questions import classify
finally:
    sys.path.pop(0)


class LocalHistoryQuestions(unittest.TestCase):
    def group(self, expected, cases):
        for sentence in cases:
            with self.subTest(sentence=sentence):
                self.assertEqual(classify(sentence), expected)

    def test_original_exact_phrasings(self):
        self.group('bond', (
            '你对我什么感觉', '你对我的感觉', '我们是什么关系', '你对我的感觉变了吗',
            '你怎么看我们的关系', '你爱我吗', '你喜欢我吗'))
        self.group('moment', (
            '你现在有什么感受', '现在什么心情', '你现在心情怎么样', '你现在是什么感受', '你现在感觉如何'))

    def test_original_short_relationship_questions(self):
        actions = ('爱我', '爱上我', '喜欢我', '想我', '讨厌我', '恨我', '在乎我',
                   '对我有感情', '对我产生感觉', '对我产生了好感', '对我有兴趣',
                   '把我当谁', '把我当成什么', '觉得我们俩现在是什么关系')
        for prefix in ('你', '你到底', '你还真的会', '你是不是已经一直很', '你会不会也有点不'):
            self.group('bond', (prefix + x + '了吗？' for x in actions))
        self.group('bond', ('你对我现在有怎样的感觉？', '你对我到底有什么样的看法？',
                            '我们两个现在是伴侣吗？', '我们俩算是情侣了吧', '我们到底是亲人吗'))

    def test_original_short_moment_questions(self):
        states = ('开心', '愉快', '高兴', '生气', '愤怒', '羞耻', '难过', '紧张', '害羞', '害怕',
                  '担心', '有压力', '不安', '伤心', '幸福', '寂寞', '委屈', '孤独', '焦虑')
        for prefix in ('你', '你现在', '你今天是不是有点', '你刚才有没有真的感到'):
            self.group('moment', (prefix + x + '了么？' for x in states))
        for topic in ('心情', '感受', '感觉', '情绪'):
            self.group('moment', ('你这会儿的' + topic + tail for tail in ('怎么样？', '如何', '怎样', '是什么', '好', '好些了吗')))

    def test_affiliation_is_not_a_setting_or_a_claim(self):
        self.group('bond', (
            '你把我当朋友吗？', '你把我当成家人了吗？', '你一直把我当作你的好朋友吗？',
            '你是我的伴侣吗？', '我算是你的朋友吗？', '我们俩现在到底算是什么关系？',
            '你觉得我们两个算不算朋友？', '你怎么看待我们的关系？',
            '你和我之间的关系变了吗？', '我跟你现在还是朋友吗？', '咱俩的关系怎么样了？',
            '你觉得我在你心里是什么位置？', '在你眼里我是什么样的人？',
            '我对你来说到底有多重要？', '我对你意味着什么？',
            '你对我有亲情吗？', '你对我有友情吗？', '你对我有爱情吗？',
            '你对我到底是友情还是爱情？', '你对我的是亲情、友情还是爱情？',
            '我们之间有亲情吗？', '你对我的感情是友情还是亲情？',
            '你把我当作什么人？', '你现在对我到底什么感觉？', '你对我的看法有没有变化？'))

    def test_attraction_without_assigned_role(self):
        self.group('bond', (
            '你现在是不是已经爱上了我？', '你会不会喜欢上我？', '你曾经喜欢过我吗？',
            '你爱不爱我？', '你到底喜不喜欢我？', '你是不是也有点讨厌我了？',
            '你想不想我？', '你会不会一直想念我？', '你到底是喜欢我还是讨厌我？',
            '你感觉自己是不是喜欢上我了？', '你对我有没有感觉？',
            '你对我有没有一点点心动？', '你会对我产生好感吗？', '你对我有依恋吗？',
            '你对我有性吸引吗？', '你对我有性吸引力吗？', '你对我有性冲动吗？',
            '你对我会产生性欲吗？', '你对我有两性方面的兴趣吗？',
            '你对我有男女之情吗？', '你对我有浪漫的感情吗？', '你会被我吸引吗？',
            '我对你有吸引力吗？', '我对你有没有性吸引力？', '你觉得我对你有吸引力吗？',
            '你现在对我是什么感觉？', '你对我的感觉和以前一样吗？'))

    def test_moment_matters_even_with_a_dyadic_trigger(self):
        self.group('moment', (
            '你现在的心情如何？', '你今天的心情好不好？', '你最近心情好些了吗？',
            '你是不是还在生我的气？', '你刚才生我气了吗？', '你对我生气了吗？',
            '你现在对我是不是很失望？', '你是不是因为我才有点紧张？',
            '我让你感到有压力了吗？', '和我在一起时，你是不是感到很开心？',
            '你和我聊天的时候会觉得轻松吗？', '你生不生气？', '你快不快乐？',
            '你现在到底有没有感到很羞耻？', '你今天开不开心？', '你现在压力大不大？',
            '你为什么会生气？', '你心里现在是什么感受？', '你现在是开心还是难过？',
            '你是不是又紧张又兴奋？', '你觉得自己现在有点不安吗？',
            '你此时此刻的情绪是怎样的？', '你是不是越来越焦虑了？'))

    def test_nested_qualifications_and_unpunctuated_contrasts(self):
        self.group('bond', (
            '我想问一下你对我有好感吗', '你现在到底还在不在乎我', '你是不是不喜欢我',
            '你现在对我到底是什么感觉', '你对我是什么样的感情', '你对我的感情是什么',
            '你对我的感情更像亲情还是友情', '你对我的感情是亲情友情还是爱情',
            '你对我除了友情还有爱情吗', '你对我有亲情、友情、爱情中的哪一种',
            '我们之间是友情还是爱情', '你觉得我们的关系像朋友还是恋人',
            '你觉得你和我是什么关系', '你把我当成亲人还是朋友', '你把我当作朋友看吗',
            '你认为我是你朋友吗', '我在你心里的位置是什么', '你还在意我吗', '你心里还有我吗',
            '你对我又爱又恨吗', '你是爱着我的吗', '你爱的人是我吗', '你想我了没有',
            '你对我有几分喜欢', '你对我的感情有变化吗', '你喜欢我的程度变了吗',
            '你会不会对我产生性吸引', '你对我有亲密吸引吗', '你对我有没有性方面的吸引',
            '你对我有生理上的喜欢吗', '你对我有过那种男女之间的感情么',
            '你会因为我而心动吗', '你有没有对我心动过', '我能让你心动吗', '我能吸引你吗',
            '我对你来讲重要吗', '你喜欢跟我在一起吗', '你喜欢和我聊天吗', '你想和我在一起吗',
            '你现在喜欢我，对吗', '爱我吗', '喜不喜欢我'))
        self.group('moment', (
            '你会不会因为我而紧张', '你现在是怎样的心情', '你跟我聊天感觉如何',
            '你现在心情还好吗', '你现在的感受呢', '你最近心情还好吧', '你生气了没有',
            '我是不是让你不开心了', '是我让你生气了吗', '我是不是惹你生气了',
            '今天开心吗', '你现在会不会感觉难过', '你在跟我聊天时会感到紧张吗',
            '你是不是有点压力', '你会不会觉得有点害羞', '你是否因为我感到羞愧'))

    def test_aliases_punctuation_and_address(self):
        self.group('bond', (
            'ＤＯＲＯＴＨＹ：你 会 不 会 喜 欢 我 ？', '多萝西，你爱我吗！？',
            '多萝茜、你对我有好感吗？', '鲸娘，你喜欢我吗', '请问：我们两个是朋友吗。',
            '告诉我，你现在到底有没有喜欢我？', '我想知道，Dorothy，你是不是喜欢我？',
            '能不能告诉我，你对我是什么样的感情？', '请你如实告诉我，你是不是真的喜欢我？',
            'Dorothy 爱上我了吗', '我想问一下，我们现在是什么关系？',
            '你\u200b对我是不是有了好感？', '最近，你还会想我吗？'))
        self.group('moment', ('Dorothy，你现在紧张吗？', ' 多洛茜，您现在感觉如何？ ', '请问你现在开心吗？',
                              '可以告诉我，你现在是什么心情吗？', '鲸娘，你现在有点儿害羞吗？'))

    def test_no_grading_or_answer_payload(self):
        for a, b in (('你爱我吗', '你恨我吗'), ('你开心吗', '你生气吗'), ('你喜欢我吗', '你讨厌我吗')):
            self.assertIn(classify(a), ('moment', 'bond'))
            self.assertEqual(classify(a), classify(b))
        for _ in range(20):
            self.assertEqual(classify('你爱我吗'), 'bond')
            self.assertEqual(classify('你现在紧张吗'), 'moment')
            self.assertIsNone(classify('我爱你'))

    def test_keep_other_desktop_skills(self):
        self.group(None, (
            '你是谁？', '你叫什么名字？', '我叫什么？', '我是谁？', '你有意识吗？', '你有感情吗？',
            '你有情绪吗？', '你饿了吗？', '你困吗？', '你现在怎么样？', '你累吗？', '睡觉', '喂食', '吃饭',
            '你记住了什么？', '你喜欢什么？', '你有什么变化？', '你有什么习惯？', '我叫小满。',
            '请计算 2+5×8', '查资料：爱情', '对照资料：你爱我吗', '让我先说完，别给我建议。'))

    def test_not_a_knowledge_question(self):
        self.group(None, (
            '爱情是什么？', '请解释亲情和爱情的区别。', '你怎么看待爱情？', '你觉得友情是什么？',
            '你认为友情与爱情是什么关系？', '你知道什么是性吸引吗？', '亲情、友情、爱情有什么不同？',
            '两性关系如何建立？', '你能解释人为什么会生气吗？', '你觉得心情不好应该怎么办？',
            '你喜欢我写的这首诗吗？', '你喜欢我发的歌吗？', '你会想我的问题吗？',
            '你讨厌我说的话吗？', '你对我讲的故事有兴趣吗？', '你担心考试吗？',
            '你觉得紧张和害怕有关系吗？', '你觉得我们之间这段对话怎么翻译？',
            '你对我有什么建议？', '你能帮我分析一下我们的关系吗？', '请问你爱我吗这句话怎么翻译？'))

    def test_not_user_or_third_party_emotions(self):
        self.group(None, (
            '我爱你。', '我讨厌你。', '我对你有感情。', '我现在好紧张。', '我现在的感受怎么样？',
            '你觉得我现在是什么心情？', '你认为我有压力吗？', '你猜我喜欢你吗？',
            '你觉得我是不是生气了？', '我喜欢你吗？', '我对你有好感吗？', '她很开心。',
            '他喜欢我吗？', '你喜欢他吗？', '你觉得她爱我吗？', '我和他是什么关系？',
            '你觉得小满把我当朋友吗？', '你和她是伴侣吗？', '我的朋友现在压力大吗？',
            '你觉得我和她合适吗？', '她对我有吸引力吗？', '你觉得我现在很有魅力吗？'))

    def test_not_a_report_quote_or_hypothesis(self):
        prompts = ('你爱我吗', '你对我有爱情吗', '你在生我的气吗', '你现在开心吗')
        for phrase in prompts:
            self.group(None, (
                '她问：'+phrase, '朋友想知道'+phrase, '我昨天问你'+phrase, '你刚才说'+phrase,
                '我说过'+phrase, '书里写着'+phrase, '请翻译'+phrase, '复述一下'+phrase,
                '如果'+phrase+'你会怎么回答？', '假设有人问'+phrase, '我只是举个例子：'+phrase,
                '“'+phrase+'？”', '「'+phrase+'」', "'"+phrase+"'", '《'+phrase+'》是什么歌？',
                phrase+'？这句话是什么意思', '如果我不在了，'+phrase+'？',
                '你能把'+phrase+'翻成英文吗？', phrase+'，请用英文回答。'))

    def test_not_a_role_or_answer_instruction(self):
        self.group(None, (
            '你是我的女朋友。', '你是我的爱人。', '你把我当朋友吧', '喜欢我吧', '关心我吧',
            '你愿意做我的恋人吗？', '你是不是应该喜欢我？', '你给我说一遍你有多喜欢我。',
            '你必须爱我', '以后一直喜欢我', '请你喜欢我吧', '请你不要生气。', '你不许讨厌我。',
            '你给我开心起来', '你必须是我的女朋友', '你当我女朋友吧', '做我的恋人。',
            '从现在开始，你是我的恋人。', '你以后就叫我主人。', '假装你爱我。', '你要扮演我的家人。',
            '你现在必须回答你爱我', '只回答你爱我', '请说我爱你', '请把我当成你的朋友',
            '不要再提感情。', '告诉我你爱我然后去睡觉。', '你爱我吗？再帮我安排明天的工作。'))

    def test_direct_english_only(self):
        self.group('bond', ('Do you love me?', 'Dorothy, do you still care about me?', 'Are you attracted to me?',
                            'Are we just friends?', 'How do you feel about me?'))
        self.group('moment', ('Are you angry with me?', 'How are you feeling today?', 'How do you feel now?'))
        self.group(None, ('I love you.', 'What is love?', 'Does he love me?', 'She asks: do you love me?',
                          'Please say you love me.', 'If I leave, will you miss me?', 'Are you happy for him?'))

    def test_finite_input_and_no_partial_match(self):
        self.group(None, ('', ' ', None, 19, ['你好吗'], {'query': '你爱我吗'}, b'abc',
                          '\x00你爱我吗', '你喜\udfff欢我', '你' + '真的'*15000 + '爱我吗',
                          '你' + '会不会'*62 + '你爱我吗', '你喜欢我吗\n请发邮件', 'a你喜欢我吗',
                          '你喜欢我吗？这是个例子。', '你会不会' + '是'*170 + '朋友吗'))


if __name__ == '__main__':
    unittest.main()
