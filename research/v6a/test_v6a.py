"""Offline invariants, no real accounts, applications, learning profiles or corpora."""
from pathlib import Path
import json
import sys
import unittest

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from capture import BRANCHES,CUT,GROUPS,LENGTH,script,validate

import numpy as np
import torch
from network import Batch,Scale,Latent,normalize,representation,fixed
from run import costs,interval,MODES


class CausalTest(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        torch.manual_seed(2191)
        self.a=Batch(*(torch.randn(5,20,q) for q in (44,16,5)))
        self.a.key.div_(self.a.key.norm(dim=-1,keepdim=True))
        # Fit preprocessing on an independent stream. Never recompute
        # mean/variance using a test prefix or its subsequent target.
        self.scale=Scale.fit(Batch(*(torch.randn(7,19,q) for q in (44,16,5))))

    def model(self,mode="full"):
        model=Latent(mode).eval()
        # Zero initialization alone would trivially hide a target leak.
        torch.nn.init.normal_(model.head.weight,std=.1)
        return model

    def test_no_current_or_future_targets(self):
        t=9
        for mode in MODES:
            with self.subTest(mode=mode):
                model=self.model(mode)
                change=Batch(*(p.clone() for p in self.a))
                change.y[:,t:]=17.
                change.key[:,t+1:]=-.25
                change.x[:,t+1:]=25.
                one,h1=model(self.a,self.scale)
                two,h2=model(change,self.scale)
                self.assertTrue(torch.equal(one[:,:t+1],two[:,:t+1]))
                self.assertTrue(torch.equal(h1[:,:t+1],h2[:,:t+1]))

    def test_history_gradient_not_future_or_other_life(self):
        target=self.a.y.requires_grad_()
        prediction=self.model()(self.a,self.scale)[0]
        grad,=torch.autograd.grad(prediction[0,9].sum(),target)
        self.assertGreater(float(grad[0,:9].abs().max()),0.)
        self.assertEqual(int(grad[0,9:].count_nonzero()),0)
        self.assertEqual(int(grad[1:].count_nonzero()),0)

    def test_cold_start_and_one_step_replay(self):
        model=self.model()
        pred,h=model(self.a,self.scale)
        reference=(self.a.x[:,0,-5:]-self.scale.my)/self.scale.sy
        self.assertTrue(torch.allclose(reference,pred[:,0]))
        for t in (0,1,8,19):
            current,latent=model.forecast(self.a.x[0,:t+1],self.a.key[0,:t+1],self.a.y[0,:t],self.scale)
            self.assertTrue(torch.allclose(current,self.scale.my+self.scale.sy*pred[0,t],atol=1.e-5))
            self.assertTrue(torch.allclose(latent,h[0,t],atol=1.e-5))

    def test_update_must_be_measured_and_finite(self):
        model=self.model()
        for wrong in (self.a.y[0],self.a.y[0,:-2],torch.full((19,5),float("nan"))):
            with self.assertRaises(ValueError):
                model.forecast(self.a.x[0],self.a.key[0],wrong,self.scale)

    def test_ablation_removes_exact_inputs(self):
        b=Batch(*(a.clone() for a in self.a))
        b.x[...,12:36]+=3.
        for mode in ("without_shared","without_hidden"):
            m=self.model(mode)
            self.assertTrue(torch.equal(m(self.a,self.scale)[0],m(b,self.scale)[0]))
        active=self.model()
        self.assertFalse(torch.equal(active(self.a,self.scale)[0],active(b,self.scale)[0]))
        b.x[...,36:38]-=1.
        b.x[...,39:]+=1.
        m=self.model("without_shared")
        self.assertTrue(torch.equal(m(self.a,self.scale)[0],m(b,self.scale)[0]))

    def test_state_only_has_no_extra_history(self):
        m=self.model("state_only")
        b=Batch(self.a.x, -self.a.key, self.a.y*7.)
        self.assertTrue(torch.equal(m(self.a,self.scale)[0],m(b,self.scale)[0]))

    def test_key_permutation_geometry(self):
        # A global anonymous-coordinate relabelling preserves every dot
        # product; a key index must not mean "better" or "worse".
        m=self.model()
        b=Batch(self.a.x,self.a.key.flip(-1),self.a.y)
        self.assertTrue(torch.allclose(m(self.a,self.scale)[0],m(b,self.scale)[0],atol=1.e-5))

    def test_hidden_was_not_fixed(self):
        m=Latent()
        o=torch.optim.Adam(m.parameters(),lr=.01)
        first=m.encoder[0].weight.detach().clone()
        self.assertEqual(int(torch.count_nonzero(m.head.weight)),0)
        for _ in range(3):
            loss=(m(self.a,self.scale)[0]-normalize(self.a,self.scale)[1]).square().mean()
            o.zero_grad()
            loss.backward()
            o.step()
        self.assertGreater(float((m.encoder[0].weight.detach()-first).abs().max()),0.)

    def test_fixed_ridge_control_causality(self):
        b=Batch(self.a.x,self.a.key,self.a.y.clone())
        b.y[:,8:]=-1.
        def view(x):
            return representation(x,self.scale,"full",*fixed("cpu"))[0]
        self.assertTrue(torch.equal(view(b)[:,:9],view(self.a)[:,:9]))


class WorldTest(unittest.TestCase):
    def test_splits_and_paired_prefix(self):
        all_ids=[i for ids in GROUPS.values() for i in ids]
        self.assertEqual(sorted(all_ids),list(range(120)))
        branches=[list(script(222,b)) for b in BRANCHES]
        self.assertEqual(len(branches[0]),LENGTH+1)
        self.assertEqual(len({rows[0] for rows in branches}),1)
        self.assertEqual(branches[0][:CUT+1],branches[2][:CUT+1])
        self.assertNotEqual(branches[0][CUT+1:],branches[2][CUT+1:])
        self.assertTrue(all(a[2:]==b[2:] for a,b in zip(branches[0],branches[1])))

    def test_no_changed_prefix_or_unknown_fields(self):
        fixture={k:np.zeros((4,LENGTH,n),dtype="f") for k,n in (("x",44),("key",16),("y",5))}
        fixture["key"][:,:,0]=1.
        validate(fixture,"blind")
        with self.assertRaises(AssertionError):
            validate(dict(fixture,tag=1),"blind")
        fixture["x"][2,CUT,0]=.1
        with self.assertRaises(AssertionError):
            validate(fixture,"blind")

    def test_family_weighting_not_independent_steps(self):
        e=torch.zeros(24,4,LENGTH,5)
        e[0,0,CUT:]=6.
        e[1,1,CUT:]=6.
        e[2,2,CUT:CUT+24]=6.
        e[3,2,CUT+24:]=6.
        e[4,3,CUT:]=3.
        e[:,:,:CUT]=999.
        family,_=costs(e.view(-1,LENGTH,5))
        self.assertEqual(family.tolist(),[1.]*5+[0.]*19)
        row=interval(np.ones(24),2.*np.ones(24))
        self.assertEqual(row["familyCI95Pct"],[50.,50.])


if __name__=="__main__":
    unittest.main()
