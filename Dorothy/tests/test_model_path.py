"""Paired desktop production contracts excluding cloud and any existing profile."""
import os,sys,tempfile,hashlib,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,storage,checkpoint,horizon
from domain_head import attach,read_weights,from_arrays,array_state
from local_cpu import open_model,torch
from affinity import Affinity
from core import Desktop,checksum

class CombinedModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m=open_model()
        torch.set_num_threads(1)
        cls.meta=ipc.model_assets()

    def test_measured_size_and_identity(self):
        a=storage.individual(self.m,active=True)
        b=storage.individual(self.m,active=True)
        self.assertTrue(self.meta['personal'])
        self.assertEqual(a.parameters,40202627)
        self.assertEqual(a.refinement,3100)
        self.assertIs(a.session.shared.model,b.session.shared.model)
        self.assertIs(a.session.shared.mixer.head,b.session.shared.mixer.head)
        self.assertIs(a.session.shared.mixer.parent,a.gate)
        self.assertIsNot(a.adapter,b.adapter)
        self.assertEqual(a.adapter.count,0)
        self.assertFalse(any(v.requires_grad for v in a.session.shared.mixer.parameters()))
        self.assertEqual(storage.individual(self.m,active=False).parameters,40199527)
        with self.assertRaises(ValueError):attach(a,storage.calibration())
        with self.assertRaises(ValueError):attach(Affinity(self.m,active=False),storage.calibration())

    def test_bad_small_calibration_rejected(self):
        with self.assertRaises(ValueError):read_weights(ROOT/'engine'/'residual.npz','0'*64)
        for key,value in [('scale',0.),('center',np.nan),('cal',np.inf),('blend',-1.)]:
            z=array_state(storage.calibration());z[key][0]=value
            with self.assertRaises(ValueError):from_arrays(z)
        z=array_state(storage.calibration());z.pop('center')
        with self.assertRaises(ValueError):from_arrays(z)

    def test_both_reads_pass_same_local_head_but_one_commit(self):
        person=storage.individual(self.m,active=True)
        plain=Affinity(self.m,active=True)
        m=storage.calibration()
        changes=[]
        with patch.object(m,'forward',wraps=m.forward) as seen:
            for j in range(6):
                row=[.55,.78-.01*j,.45,.46,.5,.5,.05,.35,.1,.25,.05,.01]
                post=[row[1]-.01,row[3]+.001]
                k,a=person.begin(j,j%2,row,uniform=.5,allowed=(j%2,))
                u,b=plain.begin(j,j%2,row,uniform=.5,allowed=(j%2,))
                changes.append(np.linalg.norm(np.subtract(a['expected'],b['expected'])))
                self.assertTrue(person.settle(k,post) and plain.settle(u,post))
                self.assertEqual(person.adapter.count,j)
                self.assertEqual(seen.call_count,2*(j+1))
                self.assertTrue(1<=len(a['active'])<=2)
                self.assertTrue(np.isfinite(a['expected']).all())
                self.assertEqual(a['prob'][j%2],1.)
                self.assertEqual(person.adapter.dump(),plain.adapter.dump())
        self.assertGreater(max(changes),.0001)

    def test_optimized_checkpoint_byte_parity_sleep_wake_and_resume(self):
        with tempfile.TemporaryDirectory(prefix='dorothy-binding-',dir=os.environ.get('TEMP')) as tmp:
            d=Desktop(tmp,self.m,active=True,clock=lambda:1781000000.)
            try:
                h=Path(tmp)
                seq=[('绿叶在雨中摇摆',0.),('池塘边有一只青蛙',.99999),('一只青蛙在池塘边',.1),('雨中绿叶在摇摆',.4)]
                for j,(text,r) in enumerate(seq):
                    v=d.begin(text,uniform=r)['draft'];d.confirm(v['token'],checksum(v['reply']))
                    a=d.store.person
                    f=h/f'plain-{j}.npz'
                    plain=a.session.save(f)
                    digest,image=d.db.execute('select digest,brain from state').fetchone()
                    self.assertEqual(plain,digest)
                    self.assertEqual(f.read_bytes(),image)
                    self.assertNotIn('_binding',a.session.life._fast.__dict__)
                self.assertGreater(a.inventory.hits,0)
                self.assertGreater(a.inventory.misses,0)
                d.change_body('sleep')
                x=d.store.person.social.dump()
                d.store.reload()
                self.assertTrue(d.store.person.asleep)
                self.assertFalse(hasattr(d.store.person,'inventory'))
                self.assertEqual(x,d.store.person.social.dump())
                d.change_body('wake')
                self.assertEqual(d.store.person.inventory.misses,1)
                self.assertEqual(d.status()['parameters'],40202627)
            finally:d.close()

    def test_inventory_checks_immutable_frozen_module(self):
        class Small:
            def __init__(self):
                self.net=torch.nn.Linear(2,3).eval().requires_grad_(False)
                self.net.means=self.net.axes=self.net.basis=self.unit=torch.zeros(1)
            def _binding(self,keys):return np.arange(32,dtype=np.uint8)
        m=Small()
        q=checkpoint.TrunkInventory()
        q.resolve(m,['0']);q.resolve(m,['0'])
        self.assertEqual(q.hits,1)
        m.net.weight.add_(.25)
        with self.assertRaises(ValueError):q.resolve(m,['0'])

class EvidenceWindow(unittest.TestCase):
    def test_no_cut_on_constant_evidence(self):
        center,var,n,changed=horizon.estimate([[.5,.5,1.,-.2]]*60)
        np.testing.assert_allclose(center,[.5,.5,1.,-.2])
        self.assertEqual((n,changed),(60.,0.))
        self.assertLess(var,1.e-12)

    def test_reorient_on_actual_reversal_and_counter_swap(self):
        old=[[.95,.1,1.,-.2]]*28
        new=[[.01,.8,1.,.2]]*10
        v,extra,n,w=horizon.estimate(new+old)
        self.assertLess(v[0],.1)
        self.assertGreater(w,.98)
        self.assertLess(n,12.)
        self.assertGreaterEqual(extra,0.)
        self.assertGreater(horizon.estimate(old+new)[0][0],.9)
        with self.assertRaises(ValueError):horizon.estimate([[0.,1.,0.,np.nan]]*10)

if __name__=='__main__':unittest.main()
