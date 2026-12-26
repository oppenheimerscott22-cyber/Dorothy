"""Role-sensitive read, incremental to the lexical read. All receipts synthetic."""
from pathlib import Path
from collections import Counter
import copy,random,sys,tempfile,unittest
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,motif,binding_read as br
from binding import bind,focus
from core import Desktop,checksum
from local_cpu import open_model,torch

PRIOR=[.5,.5,.5,0.]
def story(flip=False,other=False,names=('小陆','小安')):
    a,b=names
    x,y=('拾到了白纸','拾到了黄纸')[::(-1 if flip else 1)]
    return f'{a}答应陪我，后来{x}；{b}答应陪我，后来{y}；这次我决定再约{b if other else a}。'
def sample(n=80,reverse=False):
    r=random.Random(35162)
    for i in range(n):
        a,b=r.sample('陶陈林徐叶宋曹吕周吴祝史',2)
        flip,other=r.randrange(2),r.randrange(2)
        q=story(flip,other,('小'+a,'小'+b))
        sign=1. if flip^other^reverse else -1.
        yield (i+1,q,PRIOR,[.5,.5,.5,sign*.43])

class Numeric(unittest.TestCase):
    def test_only_swapping_the_assignment_matters(self):
        q,s=story(),story(True)
        self.assertEqual((Counter(q),Counter(zip(q,q[1:]))),(Counter(s),Counter(zip(s,s[1:]))))
        x,y=br._feature(bind(q)),br._feature(bind(s))
        self.assertEqual(x,{k:-v for k,v in y.items()})
        self.assertEqual(y,br._feature(bind(story(False,True,('小方','小季')))))
        self.assertEqual(x,br._feature(bind(story(True,True))))
        self.assertEqual(focus(s),('小陆','拾到了黄纸'))
        self.assertFalse(br._feature(('ＡＢＣ','a b c')))
        self.assertFalse(br._feature(('甲'*281,'乙'*281)))

    def test_explicit_correction_is_not_the_withdrawn_claim(self):
        for x in ['不是白纸，而是黄纸','黄纸而不是白纸','白纸改为黄纸','先是白纸，最终定为黄纸']:
            self.assertEqual(br._assertion(x),'黄纸')
        for x in ['听说白纸改为黄纸','没有改成黄纸','还没打算改为黄纸','并不是白纸','“白纸改成黄纸”',
                  '如果白纸改为黄纸','不想改报黄纸','要不要改成黄纸','未改为黄纸','没有说不是白纸而是黄纸']:
            self.assertEqual(br._assertion(x),x)
        self.assertFalse(br._feature(('不是白纸而是黄纸','黄纸')))
        self.assertTrue(br._feature(('没有带来黄纸','带来黄纸')))

    def test_empty_cold_one_sided_or_unrelated_is_the_original_read(self):
        rows=list(sample())
        sets=[([],story()),(rows[:29],story()),(rows,'他们约好在门口见面。'),
              ([(i,story(),b,y) for i,t,b,y in rows],story()),
              ([(i,t,y,y) for i,t,b,y in rows],story()),
              ([(i,t,b,b) for i,t,b,y in rows],story()),
              (rows,story().replace('拾到了白纸','换了新灯').replace('拾到了黄纸','买了青菜'))]
        for lines,q in sets:
            before=copy.deepcopy(lines)
            out=br.estimate(lines,q,PRIOR)
            reference=motif.estimate(lines,q,PRIOR)
            self.assertEqual(out['lexical'],reference)
            self.assertEqual(out['prediction'],reference['prediction'])
            self.assertEqual(out['weights'],[0.]*4)
            self.assertEqual(before,lines)

    def test_event_reference_alone_is_not_a_first_person_decision(self):
        p='小杨答应陪我，后来没有来；小苏答应陪我，后来准时到了；'
        for q in ['这次我决定再约小杨。','下周我想联系小杨。','明天我再约小杨。','我下次准备联系小杨。']:
            self.assertEqual(br.bind(p+q),('没有来','准时到了'),q)
        for q in ['昨天我决定再约小杨。','我想起小苏。','我没有约小杨。','我打算不再找小苏。',
                  '大姐提议我再找小杨。','我会找小杨过去的照片。','我想找小杨的弟弟。','我希望我会找小杨。',
                  '我想联系小杨，也想找小苏。','我没决定，我会联系小杨。','如果真的下雨，我会约小苏。',
                  '我想约小苏还是小杨？','我不选小杨，想找小苏。','我会替他转告小杨。','小杨后来怎么了？']:
            self.assertIsNone(br.bind(p+q),q)
        rows=list(sample(59))
        denied=story().replace('我决定再约','我不会再约')
        self.assertIsNotNone(bind(denied))
        self.assertEqual(br.estimate(rows,denied,PRIOR)['prediction'],motif.estimate(rows,denied,PRIOR)['prediction'])
        hidden=rows[:23]+[(i+23,t.replace('我决定再约','我不会再约'),b,y) for i,t,b,y in rows]
        out=br.estimate(hidden,story(),PRIOR)
        self.assertEqual(out['count'],23)
        self.assertEqual(out['lexical'],motif.estimate(hidden,story(),PRIOR))
        self.assertEqual(out['weights'],[0.]*4)

    def test_no_direction_is_a_default(self):
        for reverse in [False,True]:
            rows=list(sample(reverse=reverse))
            out=[br.estimate(rows,q,PRIOR) for q in [story(),story(True)]]
            self.assertEqual(out[0]['lexical'],out[1]['lexical'])
            for k,m in enumerate(out):
                self.assertTrue(m['bound'])
                self.assertEqual(m['holdout'],32)
                self.assertGreater((1 if k^reverse else -1)*m['prediction'][3],.23)
                self.assertEqual(m['weights'][:3],[0.]*3)
                self.assertLessEqual(max(m['weights']),.85)
                self.assertGreaterEqual(min(m['support']),3)

    def test_perfect_timetable_does_not_identify_an_actor(self):
        # Both the time and the assignment explain the observations
        # without error. A swap cannot teach a direction in this record.
        for rhythm in ((0,1),(1,0,1),(0,0,1,1),(0,1,1,0,0,1,0)):
            rows=[]
            rng=random.Random(14025)
            for i in range(64):
                k=rhythm[i%len(rhythm)]
                who=rng.randrange(2)
                x,y=rng.sample('叶宋郑高赵唐黄徐夏',2)
                t=story(k^who,who,('小'+x,'小'+y))
                rows.append((i+1,t,PRIOR,[.15+.7*k,.5,.5,-.33+.66*k]))
            for q in (story(),story(True)):
                out=br.estimate(rows,q,PRIOR)
                self.assertEqual(out['count'],64)
                self.assertGreater(min(out['support']),16)
                self.assertEqual(out['prediction'],out['lexical']['prediction'])
                self.assertEqual(out['weights'],[0.]*4)
        self.assertFalse(br._ambiguous_order(np.array([1.,-.84]*32)))
        self.assertFalse(br._ambiguous_order(np.array([1.,-1.]*31+[-1.,1.])))

    def test_short_reversal_suspends_then_the_opposite_history_can_win(self):
        old,new=list(sample(150)),list(sample(150,True))
        q=story()
        self.assertGreater(br.estimate(old[:65],q,PRIOR)['weights'][3],0.)
        at=br.estimate(old[:65]+new[65:70],q,PRIOR)
        self.assertEqual(at['weights'][3],0.)
        later=br.estimate(old[:65]+new[65:],q,PRIOR)
        self.assertGreater(later['prediction'][3],.20)

    def test_no_future_pair_leaks_into_a_prefix(self):
        rows=list(sample(106))
        full=[br._feature(bind(t)) for i,t,b,y in rows]
        tail=[br._feature(('西楼第'+str(i)+'题','东楼第'+str(i)+'题')) for i in range(5)]
        K=br._gram(full+tail)
        for n in (16,47,88,106):
            np.testing.assert_allclose(K[:n,:n],br._gram(full[:n]),rtol=0.,atol=2.e-14)
        original=br.estimate(rows,story(),PRIOR)
        self.assertEqual(br.estimate(rows[-96:],story(),PRIOR),original)
        with self.assertRaises(ValueError):br.estimate(rows[::-1],story(),PRIOR)
        broken=copy.deepcopy(rows);broken[-1][3][-1]=float('nan')
        with self.assertRaises(ValueError):br.estimate(broken,story(),PRIOR)

class OneLedger(unittest.TestCase):
    def test_observed_results_credit_is_local_and_reversible(self):
        torch.set_num_threads(1)
        assets=ipc.model_assets()
        net=open_model()
        folder=self.enterContext(tempfile.TemporaryDirectory(prefix='two-accounts-'))
        now=1712014700.
        d=Desktop(folder,net,active=assets['personal'],clock=lambda:now,
                  transport=lambda *_:self.fail('unexpected external language'))
        self.addCleanup(d.close)
        def finish(raw):
            self.assertTrue(raw['reply'].strip())
            return d.confirm(raw['token'],checksum(raw['reply']))['state']
        def get(q,u=.44):
            draw=d.begin(q,uniform=u)['draft']
            m=copy.deepcopy(d.wait['meta'])
            m.pop('latencyMs',None)
            d.cancel(draw['token'])
            return m,draw['reply']
        def act(op,**kwargs):
            return d.handle(dict(op=op,**kwargs))
        for i,q,_,result in sample(36):
            now+=405
            raw=d.begin(q,uniform=(.000001,.999999)[i%2])['draft']
            m=d.wait['meta']
            self.assertEqual(m['creditKind'],'local')
            if i<=30:self.assertFalse(any(m.get('binding',{}).get('weights',[])))
            self.assertIn(focus(q)[0],raw['reply'])
            finish(raw)
            now+=300
            raw=d.begin('别追问。'+('后来又走了一段路。'*24 if result[3]>0 else '就到这里。'),uniform=.5)['draft']
            self.assertEqual(d.wait['meta']['creditKind'],'fixed')
            s=finish(raw)
            self.assertEqual(s['turns'],2*i)
        now+=205
        m1,first=get(story());m2,second=get(story(True))
        self.assertEqual(m1['binding']['count'],36)
        self.assertEqual(m1['noBindingP0'],m2['noBindingP0'])
        self.assertEqual(m1['motif'],m2['motif'])
        self.assertLess(m1['binding']['prediction'][3],m2['binding']['prediction'][3]-.16)
        self.assertNotEqual(m1['prob'],m2['prob'])
        self.assertEqual(m1['noBindingChoice'],int(.44>=m1['noBindingP0']))
        self.assertIn('小陆',first);self.assertIn('小陆',second)
        self.assertEqual(d.status()['turns'],72)
        act('label',id=11,domain='moment',name='紧张')
        act('label',id=13,domain='bond',name='友情')
        self.assertEqual((m1,first),get(story()))
        # Exclusion of the observation OR of its cause removes exactly that pair.
        for i in [18,17]:
            act('edit',kind='exclude',id=i)
            self.assertEqual(get(story())[0]['binding']['count'],35)
            act('edit',kind='include',id=i)
        self.assertEqual((m1,first),get(story()))
        act('contact',kind='add',name='另一位')
        other,_=get(story())
        self.assertNotIn('binding',other)
        self.assertEqual(other['voluntary'],[0,0])
        act('contact',kind='select',id=1)
        finish(d.begin(story(),uniform=.44)['draft'])
        snap=act('archive',action='save')['saved']['id']
        clone=act('archive',action='restore',id=snap,name='归属检查副本')['added']['id']
        origin=get(story(True))[0]
        state=act('select',id=clone)['state']
        self.assertEqual(state['turns'],73)
        self.assertFalse(state['cloud'])
        copy_meta=get(story(True))[0]
        self.assertEqual(copy_meta['binding'],origin['binding'])
        self.assertEqual(copy_meta['prob'],origin['prob'])
        q='小陆答应陪我，后来拾到了白纸；小安答应陪我，后来拾到了黄纸；小安那次做了什么？'
        m,fact=get(q)
        self.assertIn('拾到了黄纸',fact)
        self.assertNotIn('拾到了白纸',fact)
        self.assertTrue(m['obligation'])
        self.assertNotIn('binding',m)
if __name__=='__main__':unittest.main()
