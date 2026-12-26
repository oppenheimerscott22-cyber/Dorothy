"""Two clocks per encounter; neither waiting nor a quote conveys a preference."""
from pathlib import Path
import json,sys,unittest,tempfile
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,action_evidence as acts,binding_read as br
from core import Desktop,checksum
from local_cpu import torch,open_model
from adaptive_reliability import AdaptiveResonance

class Boundaries(unittest.TestCase):
    def test_two_passages_must_be_direct_and_functionally_different(self):
        for a,b in [
            ('我在听你讲。','你可以先接着讲，我这边听着。'),
            ('我在听你讲。','你可以先慢慢说。'),
            ('听我说。','你可以先想想。'),
            ('我听着。','先检查。'),
            ('我听着。','\x60先检查记录。\x60'),
            ('不要说我听着。','先检查记录。'),
            ('你说的‘我听着’这三个字，是一句简短的回应。','你说的这句话是：先检查记录。'),
            ('我听着。','你说的是，先检查记录。'),
            ('她说：“我听着。”','先检查记录。'),
            ('我听着。','举例，先检查记录。'),
            ('我听着。','先检查记录，我在听。'),
            ('我听着。','不要先检查记录。'),
            ('I am listening.', 'First, check it. I am listening.'),
            ('Tell me more.', 'For example, first, check the order.'),
        ]:
            self.assertFalse(acts.functional(a,b),(a,b))
        for a,b in [('先听你说。','先确认地点。'),('嗯，我听着。','先看看河面的波纹，再确认风向。'),
                    ('接着讲，我这边听着。','我们先检查记录。'),("I'm listening.",'First, check the time.')]:
            self.assertTrue(acts.functional(a,b),(a,b))
    def test_proposed_or_refused_replacement_is_not_a_fact(self):
        for a in ['拒绝改成周二','准备改成周二','正在讨论是否改为周二','谁让你改为周二','不允许改成周二',
                  '试图改为周二','计划改成周二','有可能改成周二','不要改成周二','是不是改成周二','可以改成周二吗',
                  '原想改为周二','本来打算改成周二','没有说要换成周二','取消了改成周二','没改成周二']:
            self.assertEqual(br._assertion(a),a)
            for events in [(a,'改成周五'),('改成周五',a)]:self.assertEqual(br._feature(events),{})
        self.assertTrue(br._feature(('改成周二','改成周五')))
        self.assertEqual(br._assertion('由周五改成周二'),'周二')
    def test_observation_clock_is_validated_before_mutating(self):
        state=AdaptiveResonance()
        self.assertEqual(state.turns,0)
        x=[.5]*12
        with self.assertRaises(ValueError):
            state.observe('1','甲',x,130.,[.4,.5],'乙',delivered_at=120.)
        self.assertEqual((state.at,state.turns),(0.,0))
        before=state.preview('1','甲',x,130.)
        after=state.observe('1','甲',x,130.,[.4,.5],'乙',delivered_at=180.)
        self.assertEqual(after,before)
        self.assertEqual((state.at,state.turns),(180.,1))
        self.assertAlmostEqual(state.preview('1','丙',x,185.)['observed'][3],5/3605.)

class Clocks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.active=ipc.model_assets()['personal']
        cls.net=open_model()
    def setUp(self):
        self.clock=1700000000.
        self.home=self.enterContext(tempfile.TemporaryDirectory(prefix='display-wait-'))
        self.open()
        self.addCleanup(lambda:self.d.close())
    def open(self):
        self.d=Desktop(self.home,self.net,active=self.active,clock=lambda:self.clock,
                       transport=lambda *_:self.fail('network'))
    def act(self,op,**body):return self.d.handle(dict(op=op,**body))
    def delivered(self,delay,text='今天在河边看见了几棵松树。',u=.04):
        q=self.d.begin(text,uniform=u)['draft']
        m=self.d.wait['meta']
        original=self.d.wait['body']
        t=self.clock
        self.clock+=delay
        before=original.project(self.clock)
        expected=before.after(q['reply'])
        state=self.d.confirm(q['token'],checksum(q['reply']))['state']
        self.assertEqual(self.d.store.person.social.at,expected.at)
        self.assertEqual(self.d.store.body,expected)
        recorded,at=self.d.db.execute('select meta,ts from events order by id desc limit 1').fetchone()
        self.assertEqual(json.loads(recorded),m)
        self.assertEqual(at,expected.at)
        if delay>0:
            self.assertEqual((m['inputAt'],m['beforeDisplay']),(t,[before.energy,before.load]))
        self.assertEqual(state['turns'],self.d.store.person.social.turns)
        return m,before,expected
    def test_latency_is_not_a_language_preference(self):
        for i,delay in enumerate([0.,30.,120.,1800.,2.]):
            m,b,a=self.delivered(delay)
            if i:self.assertAlmostEqual(m['social']['observed'][3],5/3605.)
            self.assertTrue(acts.eligible(m))
            n,bank=acts.read(self.d.db)[str(m['chosen'])]
            expected=np.asarray([a.energy,a.load],'f')-np.asarray([b.energy,b.load],'f')
            np.testing.assert_array_equal(bank[n-1],expected)
            self.clock+=5
            self.d.close();self.open()
        snap=self.act('archive',action='save')['saved']['id']
        clone=self.act('archive',action='restore',id=snap,name='双时钟副本')['added']['id']
        self.act('select',id=clone)
        m,b,a=self.delivered(10.)
        self.assertAlmostEqual(m['social']['observed'][3],5/3605.)
    def test_delay_interleaved_contacts_and_cancel(self):
        self.delivered(60.)
        self.clock+=3
        self.act('contact',kind='add',name='乙')
        m,*_=self.delivered(40.)
        self.assertIsNone(m['social']['observed'])
        self.act('contact',kind='select',id=1)
        self.clock+=2
        q=self.d.begin('我回来了。',uniform=.7)['draft']
        self.clock+=20
        self.d.cancel(q['token'])
        m,*_=self.delivered(45.)
        self.assertAlmostEqual(m['social']['observed'][3],65/3665.)
        prior=self.d.store.body.at
        m,*_=self.delivered(-10.)
        self.assertEqual(self.d.store.body.at,prior)
        self.assertEqual(self.d.status()['turns'],4)
if __name__=='__main__':unittest.main()
