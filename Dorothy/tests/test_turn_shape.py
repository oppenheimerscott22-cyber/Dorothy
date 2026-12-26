"""Within-action selection, eligibility and opt-in boundaries. No live profiles."""
from pathlib import Path
import unittest,sqlite3,json,random,tempfile,sys
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,providers,turn_shape as ts
from core import Desktop,checksum
from local_cpu import open_model,torch

def vector(ask):
    return [.15,-.1,.1,.90 if ask else .04,1.,.02]
def history(n=40,seed=1011):
    r=random.Random(seed)
    bits=[False,True]*(n//2)
    r.shuffle(bits)
    return [(b,vector(b)) for b in bits]

class Estimator(unittest.TestCase):
    def test_no_target_in_fit_and_symmetric(self):
        pairs=history()
        initial=json.dumps(pairs)
        for probe in (True,False):
            normal=ts.estimate(pairs,vector(probe))
            flip=ts.estimate([(not q,y) for q,y in pairs],vector(probe))
            self.assertIs(normal['prefer'],probe)
            self.assertIs(flip['prefer'],not probe)
            self.assertEqual((normal['count'],normal['held']),(40,16))
        self.assertEqual(initial,json.dumps(pairs))
    def test_no_information_or_invalid(self):
        for pairs in ([],history(16),[(False,x) for b,x in history()],[(b,vector(1)) for b,x in history()]):
            self.assertIsNone(ts.estimate(pairs,vector(True))['prefer'])
        self.assertIsNone(ts.estimate(history(),None)['prefer'])
        for bad in ([0]*7,[0]*5,[0,0,-.1,0,0,0],[0,0,0,0,1,float('nan')]):
            with self.assertRaises(ValueError):ts.estimate(history(),bad)
        with self.assertRaises(ValueError):ts.estimate([(1,vector(1))]*30,vector(1))
    def test_abstain_on_synchronized_blocks(self):
        for block in (1,2,3,8):
            z=[bool(i//block%2) for i in range(64)]
            self.assertIsNone(ts.estimate([(a,vector(a)) for a in z],vector(True))['prefer'])
    def test_old_samples_outside_limit_cannot_vote(self):
        pairs=history(64)
        self.assertEqual(ts.estimate(pairs,vector(False)),ts.estimate(history(24)+pairs,vector(False)))

class Ledger(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""create table current_events(id integer primary key,meta text,excluded integer,kind text default 'turn');
                              create table contacts(id integer primary key,active integer);
                              insert into contacts values(1,1);""")
    def add(self,seq,bit,*,kind='local',mode=0,used=False,rest=False,excluded=0):
        m=dict(creditKind=kind,chosen=mode,obligation=kind=='fixed',social=dict(contacts=seq,observed=vector(bit)),
               formRead=dict(asked=bit,initial=bit,prefer=bit if used else None,rest=rest,changed=False))
        self.db.execute('insert into current_events(id,meta,excluded) values(?,?,?)',(seq,json.dumps(m),excluded))
    def test_only_completed_same_action_and_local(self):
        self.add(1,False)
        self.assertEqual(ts.history(self.db,0)[0],[])
        self.add(2,True,mode=1)
        self.add(3,True,kind='fixed')
        self.add(4,False,kind='pair')
        self.add(5,True,kind='same')
        self.add(6,True,kind='single')
        self.add(7,True)
        self.assertEqual(ts.history(self.db,0)[0],[(False,vector(True))])
        self.assertEqual(ts.history(self.db,1)[0],[(True,vector(True))])
    def test_exclusions_and_broken_sequence(self):
        self.add(1,False);self.add(3,True)
        self.add(4,False,excluded=1)
        self.assertEqual(ts.history(self.db,0),([],False))
        self.add(5,True);self.add(6,False)
        self.assertEqual(ts.history(self.db,0)[0],[(True,vector(False))])
    def test_no_reuse_of_preferred_forms_even_if_unchanged(self):
        self.add(1,False,used=True)
        self.add(2,True,used=True,rest=True)
        self.assertEqual(ts.history(self.db,0),([],True))
        self.add(3,False,used=True,rest=True)
        self.assertEqual(ts.history(self.db,0),([(True,vector(False))],False))
    def test_off_no_fit_and_no_contrast_no_read(self):
        with patch.object(ts,'estimate',side_effect=AssertionError):
            c=ts.Choice(self.db,0,vector(True))
            self.assertEqual(c.choose('好。',['好。','继续？']),'好。')
            self.assertIsNone(c.committed('别的。'))
            self.assertFalse(c.committed('好。')['changed'])
            ts.set_enabled(self.db,True)
            self.assertEqual(c.choose('好。',['好。','好啊。']),'好。')
    def test_tie_does_not_lock_to_alternating_question_guard(self):
        def trace():
            seq=[]
            for i in range(96):
                choices=['哪里？','讲讲吧。','然后呢？','听着呢。']
                if seq and seq[-1]:choices=choices[1::2]
                c=ts.Choice(self.db,0,vector(False),i)
                order=choices[i%len(choices):]+choices[:i%len(choices)]
                word=c.choose(order[0],order)
                seq.append(ts.asked(word))
                if len(order)==4:yield seq[-1]
        self.assertEqual(set(trace()),{False,True})
        self.assertEqual(list(trace()),list(trace()))
    def test_agreement_cannot_substitute_another_variant_of_the_same_shape(self):
        ts.set_enabled(self.db,True)
        pool=['今天去哪里？','说说吧。','然后呢？','我在听。']
        seen=set()
        for i in range(24):
            plain=ts.Choice(self.db,0,vector(False),i)
            with patch.object(ts,'estimate',return_value=dict(prefer=None,count=0,held=0,ready=False)):
                baseline=plain.choose(pool[0],pool)
            seen.add(baseline)
            for k in (0,1):
                choice=ts.Choice(self.db,k,vector(False),i)
                vote=dict(prefer=ts.asked(baseline),count=40,held=16,ready=True)
                with patch.object(ts,'estimate',return_value=vote):
                    result=choice.choose(pool[0],pool)
                self.assertEqual(result,baseline)
                self.assertFalse(choice.committed(result)['changed'])
        self.assertEqual(seen,set(pool))

class App(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets=ipc.model_assets();cls.model=open_model();torch.set_num_threads(1)
    def setUp(self):
        self.path=self.enterContext(tempfile.TemporaryDirectory(prefix='cadence-test-'))
        self.clock=1720000000.
        self.open()
        self.addCleanup(lambda:self.d.close())
    def open(self):
        self.d=Desktop(self.path,self.model,clock=lambda:self.clock,active=True,transport=lambda *_: self.fail('cloud'))
    def setting(self,value,**edits):
        s=self.d.status()
        return self.d.handle(dict(op='rhythm',uid=s['id'],peer=s['peer'],enabled=value)|edits)['state']
    def test_not_an_action_and_local_to_one_contact(self):
        self.assertFalse(self.d.status()['rhythm'])
        for q in ({'uid':'other'},{'peer':True},{'peer':2},{'enabled':1}):
            with self.assertRaises(providers.Invalid):self.setting(True,**q)
        self.assertTrue(self.setting(True)['rhythm'])
        self.assertFalse(self.d.handle(dict(op='contact',kind='add',name='乙'))['state']['rhythm'])
        self.d.handle(dict(op='contact',kind='select',id=1))
        self.d.close();self.open()
        self.assertTrue(self.d.status()['rhythm'])
        self.d.change_body('sleep')
        with self.assertRaises(providers.Invalid):self.setting(False)
        self.d.change_body('wake')
        self.assertEqual(self.setting(False)['turns'],0)
    def test_withdrawal_no_history_and_backup_resets_setting(self):
        self.setting(True)
        d=self.d
        draft=d.begin('刚刚去了金华书店。',uniform=0.)['draft']
        self.assertIn('formRead',d.wait['meta'])
        with self.assertRaises(providers.Invalid):self.setting(False)
        d.cancel(draft['token'])
        self.assertEqual(d.status()['turns'],0)
        retry=d.begin('刚刚去了金华书店。',uniform=0.)['draft']
        self.assertEqual(draft['reply'],retry['reply'])
        s=d.confirm(retry['token'],checksum(retry['reply']))['state']
        self.assertEqual(s['trend']['forms']['eligible'],1)
        saved=d.handle(dict(op='archive',action='save'))['saved']
        added=d.handle(dict(op='archive',action='restore',name='恢复节奏',id=saved['id']))['added']
        restored=d.handle(dict(op='select',id=added['id']))['state']
        self.assertFalse(restored['rhythm'])
        self.assertEqual(restored['trend']['forms'],s['trend']['forms'])

if __name__=='__main__':unittest.main()
