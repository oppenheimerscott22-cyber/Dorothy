"""Offline grammatical regression. No model, archived events or test bank."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'engine' if HERE.name == 'tests' else HERE))
try:
    from personal_questions import classify
finally:
    sys.path.pop(0)


class ContextQuestions(unittest.TestCase):
    def group(self, expected, lines):
        for text in lines:
            with self.subTest(text=text):
                self.assertEqual(classify(text), expected)

    def test_shared_history_then_an_explicit_question(self):
        self.group('bond', (
            '我们认识好久了，你还把我算作伙伴吗？',
            '我有点好奇。你怎么看我们的关系？',
            '我最近没怎么联系你，你还会记挂我吗？',
            '咱们一起聊了这么久；你自己认为咱俩像朋友吗？',
            '你一直听我讲家里的事。你把我当成什么人呢？',
            '我们好久没见面了。现在你对我的感觉跟当初一样吗？',
            '我在这里认识你两年了，你觉得我们算什么？',
            '我是不是一直将你看成知己？你觉得我算你的朋友吗？',
            '先不谈角色，你自己觉得我们算朋友还是伙伴？',
            '如果不用友情和亲情这类标签来定义我们，你认为我们算什么？',
            '你对我的喜欢，是想跟我在一起的那种感觉吗？',
            '我想知道，你把我当成朋友吗？不要迁就我。',
            'ＤＯＲＯＴＨＹ，我们这几天聊了很多。\n您现在还信任我吗？',
            '我刚才没等你说完。你会不会讨厌我？',
        ))

    def test_current_experiencer_not_the_relationship(self):
        self.group('moment', (
            '刚刚我来晚了，你还在生我的气吗？',
            '这次我没帮上忙。你对我很失望吗？',
            '我刚才打断你了，对不起。你是不是有点委屈？',
            '你最近很少说话，你的心情怎么样呢？',
            '听完这些话，你心里是怎样的滋味？',
            '昨天我催了你好几次；多萝西，你有没有感到压力？',
            '我们今天聊了好久，你现在是什么心情？我只想听听真话。',
            '刚刚这句话有没有让你觉得难过？',
            '刚才那个举动让你不自在了吗？别顾虑我。',
            '道别这件事对你而言，会不会又失落又轻松？',
            '我没注意到时间。你刚才觉得焦虑吗，还是只是很紧张？',
            '看完这封信，你更像如释重负还是还绷着？两者都不是。',
            '谢谢你一直陪我。\n你现在的感受如何？',
            '跟你聊了一整晚，想问问你还会不安吗？',
        ))

    def test_equal_routes_never_assign_a_value(self):
        for a, b, expected in (
            ('喜欢我', '讨厌我', 'bond'),
            ('把我当朋友', '把我当恋人', 'bond'),
            ('感到平静', '感到恼火', 'moment'),
            ('害怕', '开心', 'moment'),
        ):
            self.group(expected, ('刚才我们聊了一阵。你现在'+part+'吗？' for part in (a,b)))

    def test_nested_speech_is_not_an_address(self):
        for phrase in ('你还信任我吗？', '你现在有点紧张吗？', '我们之间算什么？'):
            self.group(None, (
                '妈妈想知道，'+phrase, '同桌问了我一句。'+phrase,
                '我昨天问过她，'+phrase, '她委托我问你，'+phrase,
                '我想问的是小陈，'+phrase, '我只是在复述。'+phrase,
                '我刚看见一行文字，'+phrase, '我最近收到一张字条，'+phrase,
                '我刚才读到一句话，'+phrase, '我在这部戏里见过你，'+phrase,
                '我刚收到一封信，'+phrase, '我听了首歌，'+phrase, '我刚才听见，'+phrase,
                '我看了你们的对话，'+phrase, '我和你已经是一对情侣。'+phrase,
                '有段原话是这样的：'+phrase, '我刚刚记录了这句，'+phrase,
                '我一直记得你说过，'+phrase, '我昨天听到别人喊，'+phrase,
                '听完我的话，班长，'+phrase, '我刚才没等你说完。她问我：'+phrase,
                '你看这个例子，'+phrase, '你能把下面的话翻译一下吗？'+phrase,
                '假如这不是课堂练习，'+phrase, '你现在是剧里的主持人。'+phrase,
                '我想问一下：“'+phrase+'”', '请读「'+phrase+'」',
                phrase+'这句话里谁是主语？', phrase+'这是个举例。',
            ))

    def test_mixed_requests_and_withdrawals(self):
        for phrase in ('你自己觉得咱俩像伙伴吗？', '你现在开心吗？'):
            self.group(None, (
                '不是在问你，'+phrase, '先别回答我。'+phrase, '我没打算问，'+phrase,
                '我刚才想问但现在不想知道了，'+phrase, '我不需要你告诉我，'+phrase,
                '请你照我的设定来。'+phrase, '我刚刚想和你演戏，'+phrase,
                '我想让你当恋人。'+phrase, '我今天跟别人聊天，'+phrase,
                phrase+'再帮我把明天的计划列一下。', phrase+'这句怎么改得自然一点？',
                phrase+'请别回答。', phrase+'我只是开玩笑，算了。',
                phrase+'你对我是什么印象？', phrase+'你觉得我什么时候去合适？',
            ))

    def test_unknown_subject_claim_and_general_questions(self):
        self.group(None, (
            '听完这些话，开心吗？', '我有点好奇，难过吗？',
            '我今天来晚了，她还在生气吗？', '我今天来晚了，你认为我还在生气吗？',
            '我想知道。你对我写的那本小说感兴趣吗？',
            '我们已经聊了半天，你知道亲密关系的定义吗？',
            '听完我的解释，你知道为什么人们会发怒吗？',
            '你喜欢我。', '你很开心。', '我们是家人。', '我想我很难过。',
            '我没怎么联系你，你肯定不喜欢我了。', '我刚才打断你了，你应该很生气。',
            '我真的有点紧张，你能陪着我吗？', '我想先休息，别问我开心不开心。',
            '我想问问你，她和我还有没有可能？', '我想知道。你和她算是恋人吗？',
            '昨天我刚看到这部电影，主角为什么那么害羞？',
            '我有点好奇：你说说我们应该怎么相处？',
            '你现在感觉如何？我还想知道你怎么看我们的关系。',
            '我们算什么？你心里是什么滋味？',
        ))

    def test_no_tail_search_or_partial_input(self):
        for text in (
            '我和你聊了半天，'+'嗯'*200+'。你开心吗？',
            '我刚来，\x00你开心吗？', '我刚来，\ud800你开心吗？',
            '我刚才来晚了，未知语境。你喜欢我吗？',
            '我有点好奇，'*10+'你喜欢我吗？',
            '我刚才未说完。她原本想问我，Dorothy，您开心吗？',
        ):
            self.assertIsNone(classify(text))


if __name__ == '__main__':
    unittest.main()
