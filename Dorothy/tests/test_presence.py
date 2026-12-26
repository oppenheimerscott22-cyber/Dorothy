"""Make sure a requested response is not a preference and disclosure is not an order."""
from pathlib import Path
import sys,tempfile,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,dialogue,presence
from core import Desktop,checksum
from local_cpu import torch,open_model

class Listening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.active=ipc.model_assets()['personal']
        cls.net=open_model()
    def setUp(self):
        self.home=self.enterContext(tempfile.TemporaryDirectory(prefix='wording-only-'))
        self.clock=1780000000.
        self.d=Desktop(self.home,self.net,active=self.active,clock=lambda:self.clock,
                       transport=lambda *_:self.fail('network'))
        self.addCleanup(self.d.close)
    def line(self,text,u=.000001,commit=False):
        draft=self.d.begin(text,uniform=u)['draft']
        meta=self.d.wait['meta']
        if commit:
            self.d.confirm(draft['token'],checksum(draft['reply']))
            self.clock+=45.
        else:self.d.cancel(draft['token'])
        return draft['reply'],meta
    def test_matched_disclosures_keep_the_actual_neural_decision(self):
        # Fresh identity and identical clock, length, motor evidence and
        # sample. A quoted state is not a valence or action assignment.
        for u in (.004,.996):
            observed=[]
            for degree in ('特别','格外'):
                for word in ('愤怒','愉快','害怕','兴奋','疲惫','感动','意外','羞耻','紧张'):
                    quote='我今天'+degree+word
                    line,m=self.line(quote+'。',u)
                    self.assertEqual(line.count('「'+quote+'」'),1)
                    self.assertEqual(line.count(word),1)
                    self.assertFalse(m['obligation'])
                    self.assertEqual(m['creditKind'],'local')
                    observed.append((m['chosen'],m['prob'],m['active'],m['full_expected'],m['variance'],
                                     m['sensors'],m['peerShift'],m['mixture'],line.replace(quote,'原话')))
            self.assertEqual(len(observed),18)
            self.assertTrue(all(row==observed[0] for row in observed))
            self.assertEqual(self.d.store.turns,0)
            self.assertEqual(self.d.store.person.adapter.count,0)
    def test_the_form_does_not_choose_the_action_or_label_the_person(self):
        for text,quotes in [
            ('哥哥结婚了，我很开心，也有点失落。',('我很开心','也有点失落')),
            ('他们又忘了我说的话，我又愤怒又难受。',('我又愤怒又难受',)),
            ('我很喜欢她，但又不太敢靠近。',('我很喜欢她','但又不太敢靠近')),
            ('我今天格外愉快。',('我今天格外愉快',)),('我压力太大了。',('我压力太大了',)),
            ('要上台了，可我现在特别紧张。',('可我现在特别紧张',)),
            ('我现在有点羞耻，今天当众把名字念错了。',('我现在有点羞耻',))]:
            result=[]
            for i,u in enumerate((.000001,.999999)):
                reply,m=self.line(text,u)
                self.assertEqual(m['chosen'],i)
                self.assertFalse(m['obligation'])
                self.assertEqual(m['creditKind'],'local')
                for quote in quotes:self.assertIn('「'+quote+'」',reply)
                self.assertNotRegex(reply,r'你其实|我也是|是爱情|很爱你|你一定|说明你')
                result.append(reply)
            self.assertNotEqual(*result)
        self.assertEqual(self.d.db.execute('select count(*) from events').fetchone()[0],0)
    def test_quiet_is_an_explicit_request(self):
        for q in ('你能陪我一会儿吗？','陪我一会','我只是想让你陪一会儿。','和我一起坐一会儿吧。'):
            self.assertEqual(dialogue.plan(self.d.db,q),(0,True),q)
            reply,m=self.line(q,.999999)
            self.assertTrue(m['obligation'])
            self.assertEqual((m['chosen'],m['creditKind']),(0,'fixed'))
            self.assertNotRegex(reply,'[?？]|应该|建议')
        for q in ('今天同学陪我一会儿。','她说：“陪我一会儿。”','如果她能陪我一会儿就好了。',
                  '你不用陪我一会儿','请你翻译“抱抱我”','我很想抱抱她','他想抱抱我','我想抱抱你家的猫'):
            self.assertFalse(presence.request(dialogue.norm(dialogue._clean(q))),q)
    def test_company_and_space_after_a_personal_preface(self):
        for s in ['今天压力太大了，陪我一会儿。','我现在心里很乱，你可以陪我一会儿吗？',
                  '我又羞耻又愤怒，只想你陪一下','我想一个人待会儿','现在我想自己静一静',
                  '我明天还要赶飞机，今天好累，陪我一会儿。']:
            reply,m=self.line(s,.999999)
            self.assertEqual((m['chosen'],m['creditKind'],m['via']),(0,'fixed','本地'))
            self.assertNotRegex(reply,'[？?]|建议|休眠|饿了')
        for s in ['今天她说，陪我一会儿。','我想知道怎么回复，抱抱我。','我希望你帮我写个故事，陪我一会儿',
                  '我只是不想你陪我','我想约他坐一会儿','我问我姐，可以抱抱我吗？','今天收到她发来的消息，抱抱我']:
            self.assertFalse(presence.request(dialogue.norm(dialogue._clean(s))),s)
        a,m=self.line('我不想听建议，需要一个拥抱。',.999999)
        self.assertEqual((m['chosen'],m['creditKind']),(0,'fixed'))
        self.assertRegex(a,'文字|行字|屏幕')
        a,m=self.line('这会儿我特别想你，可以抱抱我吗？')
        self.assertEqual((m['creditKind'],m['via']),('same','本地'))
        self.assertRegex(a,'文字|行字|屏幕')
    def test_practical_follow_up_anchors_in_the_problem(self):
        reply,m=self.line('弟弟生气了，帮我想想怎么办。')
        self.assertEqual((m['chosen'],m['creditKind']),(1,'fixed'))
        self.assertNotIn('「帮我想想怎么办」',reply)
        self.assertRegex(reply,'弟弟生气了|最急的那一件')
    def test_virtual_hug_is_not_an_action_comparison(self):
        lines=[]
        for i,u in enumerate((.000001,.999999)):
            reply,m=self.line('我想抱抱你。',u)
            self.assertEqual((m['chosen'],m['creditKind'],m['via']),(i,'same','本地'))
            self.assertRegex(reply,'文字|行字|屏幕')
            self.assertNotRegex(reply,'相爱|恋人|喜欢你|朋友|家人|结婚')
            self.assertNotIn('formRead',m)
            lines.append(reply)
        self.assertEqual(lines[0],lines[1])
    def test_boundary_beats_reflection(self):
        self.line('让我先说完，不要追问，也不要重复我的话。',commit=True)
        reply,m=self.line('我很喜欢她，但又不太敢靠近。',.999999)
        self.assertTrue(m['obligation'])
        self.assertNotRegex(reply,r'[？?「]|很喜欢她|不太敢靠近')
    def test_no_quotation_from_reported_speech_or_private_fields(self):
        for s in ('她说我很开心，也有点失落。','如果我很开心，也有点失落。','“我又紧张又期待”',
                  '假如我很愤怒，也很伤心','你说我很开心，怎么回事？','哥哥说，我又高兴又难过'):
            self.assertIsNone(presence.reflect(dialogue._parts(s),None))
        for s in ['我很紧张，我的电话是13800138000。','我很紧张，邮箱是me@example.org。']:
            reply,_=self.line(s)
            self.assertNotRegex(reply,'13800138000|me@example|「我很紧张」')

if __name__=='__main__':unittest.main()
