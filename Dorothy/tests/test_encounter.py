"""The policy sees prior measured transitions, not adjectives or a cloud's opinion."""
import copy,json,math,os,sqlite3,sys,tempfile,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,encounter as en
from core import Desktop,checksum
from providers import Invalid
from local_cpu import open_model,torch
import numpy as np

class Mechanisms(unittest.TestCase):
    def test_inverse_and_one_coupled_sampler(self):
        for amount in np.linspace(-1,1,11):
            points=np.linspace(0,1,41)
            v=[en.tilt(x,amount) for x in points]
            self.assertEqual((v[0],v[-1]),(0.,1.))
            self.assertTrue(np.all(np.diff(v)>0))
            for i,p in enumerate(points):
                self.assertAlmostEqual(en.tilt(v[i],-amount),p,places=14)
                for u in points:
                    if abs(u-v[i])>1.e-13:self.assertEqual(u>=v[i],en.tilt(u,-amount)>=p)

    def test_no_invalid_inputs(self):
        for p,d in [(1.00002,0.),(-.0001,0.),(math.nan,0.),(.5,math.inf),(.5,-1.1)]:
            with self.assertRaises(ValueError):en.tilt(p,d)

    def test_equivariance_and_confidence(self):
        groups=[[[.9,.6,.8,.5]]*3,[[.3,.1,.2,.1]]*3]
        q=dict(expected=[.1,-.3,.83,.59,.85,.50],sigma=[.03]*6,confidence=.9)
        x=en.linkage(groups,q)
        self.assertGreater(x,0)
        self.assertLess(x,.9)
        self.assertEqual(-x,en.linkage(groups[::-1],q))
        self.assertEqual(0.,en.linkage(groups,dict(q,confidence=0.)))
        self.assertEqual(0.,en.linkage([groups[0],groups[1][:1]],q))
        self.assertEqual(0.,en.linkage([groups[0],groups[0]],q))
        self.assertEqual(x,en.linkage(groups,dict(q,expected=[-.97,.94]+q['expected'][2:])))
        self.assertLess(en.linkage(groups,dict(q,sigma=[.4]*6)),x)
        groups[0][0][1]=np.nan
        with self.assertRaises(ValueError):en.linkage(groups,q)

    def test_only_preceding_free_visible_pair_gets_the_outcome(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('create table current_events(id integer,kind text,meta text,excluded int)')
            def step(z):return dict(observed=[-9,-7,z,0.,1.,0.])
            for j in range(7):
                event=dict(obligation=j==3,chosen=j%2,social=step(j),creditKind='fixed' if j==3 else 'local')
                db.execute("insert into current_events values(?,'turn',?,?)",(j,json.dumps(event),int(j==2)))
            banks=en.paired_evidence(db,step(7))
            # turn 1 would be followed by a redaction; 2 is hidden; 3 was prescribed.
            self.assertEqual([[r[0] for r in b] for b in banks],[[7,5,1],[6]])
            self.assertEqual(en.paired_evidence(db,dict(observed=None),window=1),[[],[]])

    @staticmethod
    def rows():
        out=[]
        for i,x in enumerate([.20,.21,.22,.82,.89,.95,.91,.77]):
            data=dict(social=dict(features=[x]*18,error=[x]*6,count=9-i),
                      sensors=[x]*12,expected=[x,x])
            out.append((90-i,data,[]))
        return out

    def test_no_caption_or_current_label_cannot_create_a_category(self):
        a=self.rows()
        a[0][2].append(('moment','愤怒'))
        a[1][2].append(('moment','愤怒'))
        for key in ['moment','bond']:
            self.assertEqual(en.recurrence(a,key)[1],[])
            self.assertEqual(en.recurrence(a[:3],key),([],[]))
        a[0][1]['social']['count']=0
        self.assertEqual(en.recurrence(a,'bond'),([],[]))

    def test_coexisting_names_and_non_distinct_terms(self):
        a=self.rows()
        for i,m,labels in a:labels.append(('moment','每一回'))
        for i in (1,2):
            for word in ['愉快','紧张','羞耻','压力','愤怒']:a[i][2].append(('moment',word))
            for word in ['爱情','友情','亲情','亲密吸引']:a[i][2].append(('bond',word))
        self.assertEqual({x['name'] for x in en.recurrence(a,'moment')[1]},{'愉快','紧张','羞耻','压力','愤怒'})
        self.assertEqual({x['name'] for x in en.recurrence(a,'bond')[1]},{'爱情','友情','亲情','亲密吸引'})
        self.assertTrue(all(set(x['ids'])=={89,88} for x in en.recurrence(a,'bond')[1]))
        for _,row,_ in a:row['social']['features']=[.5]*18
        self.assertEqual(en.recurrence(a,'bond'),([],[]))

class Delivered(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta=ipc.model_assets()
        cls.model=open_model()
        torch.set_num_threads(1)

    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory(prefix='dorothy-meeting-',dir=os.environ.get('TEMP'))))
        self.now=1780000000.
        self.d=Desktop(self.folder,self.model,active=self.meta['personal'],clock=lambda:self.now,
                       transport=lambda _:self.fail('unexpected network'))
        self.addCleanup(self.d.close)

    def send(self,text,u):
        self.now+=71.
        d=self.d.begin(text,uniform=u)['draft']
        m=self.d.wait['meta']
        self.assertTrue(d['reply'].strip() and m['chosen']==int(u>=m['full_p0']))
        self.d.confirm(d['token'],checksum(d['reply']))
        self.assertEqual(self.d.store.person.social.turns,self.d.store.turns)
        return m

    def test_captions_never_change_previews_or_weights(self):
        m=self.send('落日映在窗户上',.3)
        self.assertEqual(m['social']['count'],0)
        with self.assertRaises(Invalid):
            self.d.handle(dict(op='label',id=1,domain='bond',name='友情'))
        self.send('雨后有浅色的晚霞',.8)
        def ask():
            d=self.d.begin('窗户旁的树有风吹过',uniform=.401)['draft']
            value=copy.deepcopy(self.d.wait['meta'])
            value.pop('latencyMs')
            self.d.cancel(d['token'])
            return value
        before=ask()
        for domain,word in [('bond','亲情'),('bond','友情'),('bond','爱情'),('moment','愉快'),('moment','紧张')]:
            self.d.handle(dict(op='label',domain=domain,name=word,id=2))
        self.assertEqual(before,ask())
        self.d.handle(dict(op='contact',kind='rename',name='代号二'))
        self.assertEqual(before,ask())
        self.assertEqual(self.d.store.turns,2)

    def test_cancel_no_commit_forced_no_social_tilt_and_exclusion(self):
        for j in range(12):
            m=self.send(('雨后有浅色的晚霞','落日映在河面上')[j%2],.001 if j%2 else .999)
            self.assertFalse(m['obligation'])
            if min(m['voluntary'])<2:self.assertEqual(m['peerShift'],0.)
        m=self.send('我叫什么名字？',.001)
        self.assertTrue(m['obligation'])
        self.assertEqual(m['peerShift'],0.)
        self.assertEqual(m['prob'][m['chosen']],1.)
        self.d.handle(dict(op='label',id=12,domain='moment',name='变化'))
        self.d.handle(dict(op='edit',kind='exclude',id=12))
        self.assertTrue(all(x['id']!=12 for x in self.d.handle(dict(op='trace'))['trace']['rows']))
        self.d.handle(dict(op='contact',kind='add',name='另一个人'))
        m=self.send('落日映在河面上',.4)
        self.assertEqual(m['voluntary'],[0,0])
        self.assertEqual(m['social']['count'],0)
        self.assertEqual(m['peerShift'],0.)

    def test_response_and_learning_are_both_real_or_neither(self):
        with patch('core.offline',return_value=' '):
            with self.assertRaises(Invalid):self.d.begin('落日映在窗户上',uniform=.35)
        self.assertEqual(self.d.store.turns,0)
        self.assertIsNone(self.d.wait)
        self.assertEqual(self.d.store.person.social.turns,0)
        m=self.send('落日映在窗户上',.35)
        self.assertEqual(m['localUpdates'],0)
        self.assertEqual(self.d.store.person.social.turns,1)

if __name__=='__main__':unittest.main()
