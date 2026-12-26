"""Personal word/outcome associations; all data synthetic. No historical profiles."""
from pathlib import Path
from contextlib import closing
import copy,json,sys,sqlite3,tempfile,unittest
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,encounter,motif
from core import Desktop,checksum
from local_cpu import open_model,torch

def traces(n=80):
    data=[]
    for j,k in enumerate(np.random.default_rng(5042).integers(0,2,size=n)):
        gap=(.92 if k else .08)
        text=('柳叶飘过河面' if k else '燕子排成一行')+'，第'+str(j)+'回。'
        data.append((j+1,text,[.5,.5,1.,0.],[.5,gap,1.,0.]))
    return data

class Forecast(unittest.TestCase):
    def test_unknown_or_insufficient_evidence(self):
        for rows,text in [(traces(29),'柳叶飘过河面'),(traces(),'墙边盛开了一朵栀子花')]:
            b=[.1,.3,.6,-.2]
            original=copy.deepcopy(rows)
            got=motif.estimate(rows,text,b)
            self.assertEqual(got['prediction'],b)
            self.assertFalse(any(got['weights']))
            self.assertEqual(rows,original)

    def test_sign_is_not_attached_to_a_phrase(self):
        rows=traces()
        a=motif.estimate(rows,'柳叶飘过河面',[.5,.5,1.,0.])
        reverse=[(i,t,b,[y[0],1.-y[1],y[2],y[3]]) for i,t,b,y in rows]
        c=motif.estimate(reverse,'柳叶飘过河面',[.5,.5,1.,0.])
        self.assertGreater(a['prediction'][1],.7)
        self.assertLess(c['prediction'][1],.3)
        for j in [0,2,3]:
            self.assertEqual(a['weights'][j],0.)
            self.assertEqual(c['weights'][j],0.)
        self.assertEqual(a['holdout'],32)

    def test_no_future_in_prefixes(self):
        rows=traces()
        words=[t for _,t,_,_ in rows]
        y=np.array([v for *_,v in rows])
        K=motif._kernel(words)
        scores=motif._forecast(.7+K,y[:-1])
        for t in (5,17,39,64):
            past=motif._kernel(words[:t+1])
            np.testing.assert_allclose(past,K[:t+1,:t+1],atol=1.e-12)
            np.testing.assert_allclose(motif._forecast(.7+past,y[:t])[-1],scores[t],rtol=0.,atol=1.e-12)
            changed=y.copy()
            changed[t:]=0.
            np.testing.assert_allclose(motif._forecast(.7+K,changed[:-1])[:t+1],scores[:t+1],rtol=0.,atol=1.e-12)

    def test_crop_and_order(self):
        rows=traces(130)
        self.assertEqual(motif.estimate(rows,'燕子排成一行',rows[0][2]),
                         motif.estimate(rows[-96:],'燕子排成一行',rows[0][2]))
        with self.assertRaises(ValueError):motif.estimate(rows[::-1],'燕子排成一行',rows[0][2])
        with self.assertRaises(ValueError):motif.estimate(rows,'燕子排成一行',[.5,np.nan,1.,.2])
        bad=copy.deepcopy(rows);bad[-1][-1][1]=5.
        with self.assertRaises(ValueError):motif.estimate(bad,'燕子排成一行',rows[0][2])

    def test_cannot_improve_on_matching_forecast(self):
        rows=traces()
        same=[(i,t,v,v) for i,t,b,v in rows]
        self.assertFalse(any(motif.estimate(same,'柳叶飘过河面',[.5,.5,1.,0.])['weights']))

    def test_never_reuse_a_gap_or_forced_choice(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute("create table entries(id,utterance,meta,excluded,peer,kind)")
            db.execute("create view current_events as select * from entries where peer=1")
            for i in range(1,9):
                q=dict(social=dict(observed=[0.,0.,0.,i/10,1.,0.],expected=[0.,0.,.1,.5,1.,0.]),
                       chosen=i%2,obligation=i==6,creditKind='fixed' if i==6 else 'local')
                db.execute("insert into entries values(?,?,?,?,?,'turn')",
                           (i,'原话'+str(i),json.dumps(q),int(i==4),2 if i==2 else 1))
            examples=[]
            banks=encounter.paired_evidence(db,{'observed':[0.,0.,.1,.95,1.,0.]},examples=examples)
            self.assertEqual([(r[0],r[1],r[3][1]) for r in examples],
                             [(1,'原话1',.3),(5,'原话5',.6),(7,'原话7',.8),(8,'原话8',.95)])
            self.assertEqual(sum(map(len,banks)),len(examples))

class Ledger(unittest.TestCase):
    def test_same_draw_and_receipt_controls(self):
        torch.set_num_threads(1)
        info=ipc.model_assets();net=open_model()
        folder=self.enterContext(tempfile.TemporaryDirectory(prefix='dorothy-motif-'))
        clock=1760000000.
        def fresh():
            return Desktop(folder,net,clock=lambda:clock,active=info['personal'],
                           transport=lambda _:self.fail('network call'))
        d=fresh()
        all_seen=[]
        counts=0;changes=0
        try:
            prior_gap=60.
            rng=np.random.default_rng(723435)
            for j in range(71):
                i=int(rng.integers(2))
                clock+=prior_gap
                prior_gap=11000. if i else 48.
                t=''.join(chr(int(c)) for c in rng.integers(0x6000,0x7fff,7))+('蓝鲸远航' if i else '海鸥飞翔')
                u=(.03,.97)[j%2]
                draft=d.begin(t,uniform=u)['draft']
                m=d.wait['meta']
                self.assertFalse(m['obligation'])
                self.assertEqual(m['chosen'],int(u>=m['prob'][0]))
                self.assertEqual(m['noMotifChoice'],int(u>=m['noMotifP0']))
                if j:
                    all_seen.append((j,prev,old,m['social']['observed'][2:]))
                old=m['social']['expected'][2:];prev=t
                if m['motif']:
                    self.assertEqual(m['motif'],motif.estimate(all_seen,t,old))
                active=any(m['motif'].get('weights',[]))
                if j<30:self.assertFalse(active)
                if active:
                    self.assertEqual(m['motif']['count'],j)
                    counts+=int(j>=7)
                changes+=int(j>=7 and m['chosen']!=m['noMotifChoice'])
                if j==61:
                    before=copy.deepcopy(m);before.pop('latencyMs')
                    d.cancel(draft['token'])
                    d.close();d=fresh()
                    self.assertEqual(d.store.turns,j)
                    d.handle(dict(op='label',domain='bond',name='亲情',id=10))
                    d.handle(dict(op='label',domain='moment',name='压力',id=10))
                    draft=d.begin(t,uniform=u)['draft']
                    latter=copy.deepcopy(d.wait['meta']);latter.pop('latencyMs')
                    self.assertEqual(before,latter)
                state=d.confirm(draft['token'],checksum(draft['reply']))['state']
                self.assertEqual(state['turns'],j+1)
            self.assertGreater(counts,0)
            self.assertEqual(state['trend']['motifReads'],counts)
            self.assertEqual(state['trend']['motifChanges'],changes)
            d.handle(dict(op='contact',kind='add',name='另一个对象'))
            draft=d.begin(t,uniform=.87)['draft']
            self.assertEqual(d.wait['meta']['motif'],{})
            self.assertEqual(d.wait['meta']['noMotifP0'],d.wait['meta']['prob'][0])
            d.cancel(draft['token'])
        finally:d.close()

if __name__=='__main__':unittest.main()
