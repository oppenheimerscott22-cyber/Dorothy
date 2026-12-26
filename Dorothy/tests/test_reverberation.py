import sys,json,unittest,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
import encounter as en,reverberation as rv
import numpy as np

def cases(seed=22111):
    rng=np.random.default_rng(seed)
    rows=[];prev=0
    for j in range(96):
        z=float(rng.choice([-.8,.8])) if j!=95 else .8
        b=[.5]*12;b[1]=.5+z*.5
        e=dict(error=[0.]*6,features=[z]+[0.]*17,observed=[prev,0.,.4,.7,1.,0.],count=j+2,contacts=j+3)
        rows.append((501+2*j,dict(peer=6,sensors=b,expected=[0.,0.],social=e),[('moment','任意')]))
        prev=z
    return rows[::-1]

class RecurrentSignals(unittest.TestCase):
    def read(self,rows,key='moment'):return rv.resolve(rows,key,en.signature)
    def test_two_timescales_without_words_or_designated_direction(self):
        a=cases()
        for domain in ('moment','bond'):
            r=self.read(a,domain)
            self.assertEqual(r['pairs'],95)
            x=r['axes'][0]
            self.assertEqual(x['feature'],0)
            self.assertEqual(x['sign'],1)
            self.assertGreaterEqual(x['gain'],.85)
            self.assertNotIn(a[0][0],x['examples']+x['contrast'])
            self.assertFalse(set(x['examples']).intersection(x['contrast']))
            bare=[(i,m,[]) for i,m,_ in a]
            self.assertEqual(self.read(bare,domain),r)
            for g in x['examples'],x['contrast']:
                self.assertGreaterEqual(len(g),3)
                self.assertTrue(all(abs(i-j)>=6 for i,j in zip(g,g[1:])))

    def test_reversal_and_no_preference_for_positive(self):
        a=cases();b=copy.deepcopy(a)
        for _,m,_ in b:m['social']['observed'][0]*=-1
        self.assertEqual(self.read(b)['axes'][0]['sign'],-1)
        self.assertEqual(self.read(b)['axes'][0]['gain'],self.read(a)['axes'][0]['gain'])
        changed=b[:31]+a[31:]
        self.assertEqual(self.read(changed)['axes'],[])

    def test_hidden_or_other_contact_not_a_continuation(self):
        a=cases();x=self.read(a[:40]+a[41:])
        self.assertEqual(x['pairs'],93)
        a[40][1]['peer']=8
        self.assertEqual(self.read(a),x)
        a[40][1]['social']['observed']=[1.e100]*6
        self.assertEqual(self.read(a),x)
        self.assertTrue(all(a[40][0] not in h['examples']+h['contrast'] for h in x['axes']))

    def test_no_state_with_one_turn_constant_or_no_confirmation(self):
        a=cases()
        for n in (0,1,rv.MINIMUM):self.assertEqual(self.read(a[:n])['axes'],[])
        for i,m,l in a:m['social']['observed']=[0.]*6
        self.assertEqual(self.read(a)['axes'],[])
        for i,m,l in a:m['social']['observed']=None
        self.assertEqual(self.read(a)['pairs'],0)

    def test_status_is_read_only_bounded_and_independent_of_unknown_outcomes(self):
        a=cases()
        raw=json.dumps(a)
        expected=self.read(a)
        self.assertEqual(json.dumps(a),raw)
        self.assertEqual(self.read(a+[(-1,{},None)]),expected)
        a[10][1]['social']['observed'][0]=float('nan')
        with self.assertRaises(ValueError):self.read(a)

if __name__=='__main__':unittest.main()
