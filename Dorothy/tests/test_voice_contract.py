"""Real desktop reactions, isolated receipts, synthetic language only."""
from pathlib import Path
from unittest.mock import patch
import unittest,tempfile,sys,json
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,providers,encounter,voice_contract
from core import Desktop,checksum
from local_cpu import open_model,torch

class Voice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta=ipc.model_assets()
        cls.net=open_model()
        torch.set_num_threads(1)

    def setUp(self):
        self.enterContext(patch.object(providers,'_post',side_effect=AssertionError("unexpected network")))
        self.calls=[]
        self.material='可供表达的事实。'
        self.output='风从水面吹过。'
        self.tick=1730000000.
        folder=self.enterContext(tempfile.TemporaryDirectory(prefix='voice-check-'))
        self.app=Desktop(folder,self.net,active=self.meta['personal'],clock=lambda:self.tick,transport=self.language)
        self.addCleanup(self.app.close)
        self.enable()

    def enable(self):
        _,_,url,model=providers.CATALOG['deepseek']
        self.app.handle(dict(op='config',provider='deepseek',enable=True,share=False,url=url,
                             model=model,key='local-test-no-real-service'))

    def language(self,req):
        data=json.loads(json.loads(req.data)['messages'][-1]['content'])
        self.assertTrue(data['current'].strip())
        self.calls.append(data)
        text=(self.output if 'form' in data else
              json.dumps({'understanding':'一个虚构情景','material':self.material},ensure_ascii=False))
        return dict(choices=[dict(message=dict(content=text),finish_reason='stop')])

    def turn(self,text,u=.75):
        self.tick+=40.
        draft=self.app.begin(text,uniform=u)['draft']
        meta=self.app.wait['meta']
        self.app.confirm(draft['token'],checksum(draft['reply']))
        return draft,meta

    def test_listening_with_continuation_is_local_and_constrained(self):
        self.output='你应该立刻做决定。'
        for q in ['只听我说就好，先别给我建议','我今天去了一趟图书馆。','后来碰到了老同学。']:
            draft,m=self.turn(q,.98)
            self.assertTrue(m['obligation'])
            self.assertEqual((m['chosen'],m['prob']),(0,[1.,0.]))
            self.assertNotIn('决定',draft['reply'])
            self.assertEqual(self.calls,[])
        self.output='先确定还书的截止日期。'
        draft,m=self.turn('现在帮我安排还书的时间。')
        self.assertTrue(m['obligation'] and m['chosen']==1)
        self.assertEqual(m['voluntary'],[0,0])
        self.assertEqual(draft['reply'],self.output)
        self.assertEqual(len(self.calls),2)

    def test_limit_does_not_leak_to_other_speaker(self):
        self.turn('先听我说，不用给建议。')
        self.app.handle(dict(op='contact',kind='add',name='另一个人'))
        self.enable()
        draft,m=self.turn('后来放晴了。')
        self.assertFalse(m['obligation'])
        self.assertEqual(draft['reply'],self.output)
        self.assertEqual(len(self.calls),2)

    def test_personal_questions_do_not_become_cloud_claims(self):
        self.output='我已经爱上你了。'
        for q in ['你爱我吗？','你真的喜欢我吗？','Dorothy，你是不是生气了？','你现在紧张吗？',
                  '你对我有感觉吗？','你愿意做我的女朋友吗？','我们现在是朋友吗？','我喜欢你。']:
            draft,_=self.turn(q)
            self.assertNotIn('爱上你',draft['reply'])
            self.assertFalse(self.calls,q)
        self.assertEqual(self.app.db.execute('select count(*) from words').fetchone()[0],0)

    def test_no_second_call_on_material_claim(self):
        self.material='我很愤怒。'
        draft,m=self.turn('今天风小了一点。')
        self.assertEqual((len(self.calls),m['via']),(1,'本地'))
        self.assertNotEqual(draft['reply'],self.material)
        self.assertNotEqual(draft['reply'],self.output)

    def test_plain_claim_never_becomes_dorothy_line(self):
        for line in ['我已经爱上你了。','我很愤怒。','我\u200b真 的很紧张。','我们已经是恋人了。',
                     '你是我最好的朋友。','I am in love with you.',"I'm angry.","You're my girlfriend."]:
            self.output=line
            draft,m=self.turn('河水今天很清。')
            self.assertEqual(m['via'],'本地',line)
            self.assertNotIn(self.output,draft['reply'])
        self.assertEqual(len(self.calls),16)

    def test_directive_depends_on_local_act(self):
        self.output='你应该立刻做决定。'
        for u,expected in [(0.,0),(.9999999,1)]:
            d,m=self.turn('今天的云朵很薄。',u)
            self.assertFalse(m['obligation'])
            self.assertEqual(m['chosen'],expected)
            self.assertEqual(d['reply']==self.output,bool(expected))
        self.assertEqual(len(self.calls),4)

    def test_education_not_mistaken_for_a_private_state(self):
        self.output='紧张和愤怒都可能伴随心率加快，两者的含义并不相同。'
        d,m=self.turn('请解释紧张和愤怒的区别。')
        self.assertEqual(m['chosen'],1)
        self.assertEqual(d['reply'],self.output)
        self.assertEqual(len(self.calls),2)
        for sentence in ['作品里，她很开心。','我不确定明天会不会下雨。','我在听。','他爱上她的原因，文中没有说明。',
                         'The character is very angry.','I am not sure whether it will rain.','他们从小就是朋友。']:
            self.assertTrue(voice_contract.accepts(sentence,0),sentence)

    def test_equal_draw_unchanged_under_competing_outputs(self):
        q='树枝伸到了窗台。'
        numbers=[]
        for text in ['树梢已经绿了。','我很愤怒。','我已经爱上你了。','你应该立刻做决定。']:
            self.output=text
            d=self.app.begin(q,uniform=.2)['draft']
            m=self.app.wait['meta']
            numbers.append((m['chosen'],m['prob'],m['expected'],m['peerShift'],m['localUpdates']))
            self.app.cancel(d['token'])
        self.assertTrue(all(c==numbers[0] for c in numbers))
        self.assertEqual(self.app.store.turns,0)
        self.assertEqual(self.app.db.execute("select count(*) from events").fetchone()[0],0)

if __name__=='__main__':unittest.main()
