"""Isolated information-flow, stream and aggregation tests; no live data."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import experiment as ex
import corpus
import stream_audit
import numpy as np
import torch
from network import Batch,Scale,normalize
from router import (Predictions,Router,context,choose,exponential,
                    predict,diagonal_probe,read_past,Offers)


def sample(seed=17,n=19,b=3):
    rand=torch.Generator().manual_seed(seed)
    code=torch.randn(3,16,generator=rand)
    code=code/code.norm(dim=-1,keepdim=True)
    keys=code[torch.arange(n)%3].unsqueeze(0).expand(b,-1,-1).clone()
    return Batch(torch.randn(b,n,44,generator=rand),keys,torch.randn(b,n,5,generator=rand))


class Information(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        torch.manual_seed(11)
        self.scale=Scale.fit(sample(28))
        self.b=sample()
        self.m=Predictions()

    def test_current_and_future_outcomes_cannot_change_decision(self):
        one=self.b
        other=Batch(*(x.clone() for x in one))
        other.x[:,11:]=12.
        other.key[:,11:]=-.5
        other.y[:,10:]=.9
        for mode in ex.ROUTERS:
            with self.subTest(mode=mode):
                model=Router(mode)
                pr1,gate1=diagonal_probe(self.m,model,one,self.scale)
                pr2,gate2=diagonal_probe(self.m,model,other,self.scale)
                self.assertTrue(torch.equal(pr1[:,:11],pr2[:,:11]))
                self.assertTrue(torch.equal(gate1[:,:11],gate2[:,:11]))

    def test_no_cross_life_or_current_outcome_gradient(self):
        y=self.b.y.requires_grad_()
        offer=self.m(self.b,self.scale)
        mix,alpha=Router()(context(offer,self.b,self.scale))
        out=mix[0,12].sum()
        grad,=torch.autograd.grad(out,y)
        self.assertGreater(float(grad[0,:12].abs().max()),0.)
        self.assertEqual(grad[0,12:].count_nonzero(),0)
        self.assertEqual(grad[1:].count_nonzero(),0)

    def test_cold_and_absent_cues(self):
        output,alpha=diagonal_probe(self.m,Router(),self.b,self.scale)
        self.assertTrue(torch.all(alpha[:,0,:,3]==1))
        self.assertTrue(torch.all(alpha[:,1:4,:,0]==1))
        self.assertTrue(torch.all(alpha[:,:6,:,1:3]==0))
        self.assertTrue(torch.allclose(alpha.sum(-1),torch.ones_like(output)))
        self.assertGreater(float(alpha[:,7:,:,1:3].sum()),0.)
        cold=output[:,0]*self.scale.sy+self.scale.my
        self.assertTrue(torch.allclose(cold,self.b.x[:,0,-5:],atol=1.e-6))

    def test_live_prefix_reproduction_and_shape_guard(self):
        m=Router()
        full,weights=diagonal_probe(self.m,m,self.b,self.scale)
        x,key,y=[a[0] for a in self.b]
        for t in (0,2,7,11,18):
            value,alpha=predict(self.m,m,self.scale,x[:t+1],key[:t+1],y[:t])
            self.assertTrue(torch.allclose(value,full[0,t]*self.scale.sy+self.scale.my,atol=1.e-5))
            self.assertTrue(torch.allclose(alpha,weights[0,t],atol=1.e-5))
        for bad in (y,y[:-2],torch.full_like(y[:-1],float("inf"))):
            with self.assertRaises(ValueError):
                predict(self.m,m,self.scale,x,key,bad)

    def test_no_prior_has_no_shared_path(self):
        unlinked=Batch(*(v.clone() for v in self.b))
        unlinked.x[...,12:38]+=1.
        unlinked.x[...,39:]+=2.
        m=Router("no_prior")
        a,alpha=diagonal_probe(self.m,m,self.b,self.scale)
        b,beta=diagonal_probe(self.m,m,unlinked,self.scale)
        self.assertTrue(torch.equal(a,b) and torch.equal(alpha,beta))
        self.assertEqual(alpha.size(-1),3)

    def test_no_loss_ablation_has_no_loss_input(self):
        offers=self.m(self.b,self.scale)
        d=context(offers,self.b,self.scale)
        change=d._replace(evidence=torch.randn_like(d.evidence))
        ablated=Router("no_loss")
        main=Router()
        self.assertTrue(torch.equal(ablated(d)[0],ablated(change)[0]))
        self.assertFalse(torch.equal(main(d)[0],main(change)[0]))

    def test_gate_training_cannot_modify_frozen_predictor(self):
        m=self.m.requires_grad_(False)
        weights=ex.snapshot(m)
        gate=Router()
        initial=ex.snapshot(gate)
        optim=torch.optim.AdamW(gate.parameters(),lr=.01)
        d=context(m(self.b,self.scale),self.b,self.scale)
        target=normalize(self.b,self.scale)[1]
        loss=(gate(d)[0]-target).square().mean()
        loss.backward()
        optim.step()
        self.assertTrue(all(np.array_equal(weights[k],v) for k,v in ex.snapshot(m).items()))
        self.assertTrue(any(not np.array_equal(initial[k],v) for k,v in ex.snapshot(gate).items()))

    def test_exponential_control_is_causal(self):
        forecast=self.m(self.b,self.scale)
        truth=normalize(self.b,self.scale)[1]
        altered=truth.clone()
        altered[:,9:]=3.
        for half,temp in ex.GRID:
            first=exponential(forecast,truth,half,temp)
            second=exponential(forecast,altered,half,temp)
            self.assertTrue(torch.equal(first[:,:10],second[:,:10]))

    def test_key_relabelling_invariance(self):
        relabel=self.b._replace(key=self.b.key.flip(-1))
        model=Router()
        for a,b in zip(diagonal_probe(self.m,model,self.b,self.scale),
                       diagonal_probe(self.m,model,relabel,self.scale)):
            self.assertTrue(torch.allclose(a,b,atol=2.e-5))

    def test_incremental_numpy_implementation_vs_batched_torch(self):
        model=Router()
        forecast,weights=diagonal_probe(self.m,model,self.b,self.scale)
        truth=normalize(self.b,self.scale)[1]
        scale={k:v.double().numpy() for k,v in self.scale._asdict().items()}
        inputs=[v.double().numpy() for v in self.b]
        err,mix=stream_audit.replay(ex.snapshot(self.m),ex.snapshot(model),scale,*inputs)
        np.testing.assert_allclose(err,(forecast-truth).square().numpy(),atol=2.e-5)
        np.testing.assert_allclose(mix,weights.mean(-2).numpy(),atol=2.e-5)

    def test_retrieval_precision_boundary(self):
        # Exact cosine = 84 / sqrt(70 * 280) = 0.60. The stored sketches
        # are float32. Double reduction must not silently change the decision.
        u=np.array([-3,-3,3,-1,-3,1,0,-3,-1,2,0,-3,0,3,0,0])
        v=np.array([-6,-6,6,0,0,1,0,-6,-1,5,6,-6,0,-6,0,-1])
        p,q=[(z/np.linalg.norm(z)).astype(np.float32).astype(float) for z in (u,v)]
        self.assertEqual(int(u@v),84)
        self.assertLess(float(p@q),.60)
        self.assertTrue(stream_audit.retrieved(p[None],q[None,None],True)[0,0])
        self.assertFalse(stream_audit.retrieved(p[None],q[None,None],False)[0,0])


class Groups(unittest.TestCase):
    def test_disjoint_families_and_branch_boundaries(self):
        ids=[i for key in corpus.SPLIT for i in corpus.SPLIT[key]]
        self.assertEqual(len(ids),len(set(ids)))
        self.assertGreater(min(ids),max(corpus.frozen.GROUPS["blind"]))
        for family in (22031,22032,22033,22034):
            t=corpus.cut(family)
            self.assertTrue(32<=t and t+48<=corpus.T)
            baseline,mirror,change,noise,rename=[
                list(corpus.stream(family,s)) for s in corpus.SCENARIOS]
            self.assertEqual(baseline[:t+1],change[:t+1])
            self.assertNotEqual(baseline[t+1:],change[t+1:])
            self.assertEqual(baseline[:t],rename[:t])
            self.assertNotEqual(baseline[t][0],rename[t][0])
            for xs in zip(baseline,mirror,change,noise,rename):
                self.assertEqual(len({row[2:] for row in xs}),1)

    def test_family_vs_windows(self):
        count=len(corpus.SPLIT["sealed"])
        mask=ex.section("sealed","cpu")
        data=torch.zeros(count,5,corpus.T,5)
        for i,(_,j,w) in enumerate(mask):
            data[i,j,w[i]>0]=4. if j in (3,4) else 8.
        score,_=ex.costs(data.view(-1,corpus.T,5),mask)
        self.assertTrue(torch.allclose(score[:6],torch.ones_like(score[:6])))
        self.assertEqual(score[6:].count_nonzero(),0)
        row=ex.paired(np.ones(count),2.*np.ones(count))
        self.assertEqual(row["ci95Pct"],[50.,50.])

    def test_independent_slices_match_masks(self):
        arrays=np.random.default_rng(13).random((160,112,5))
        ordered=stream_audit.reduce_windows(arrays)
        mask=ex.section("sealed","cpu")
        _,parts=ex.costs(torch.from_numpy(arrays),mask)
        actual=np.stack([v.numpy() for v in parts.values()],axis=1)
        np.testing.assert_allclose(ordered,actual,atol=1.e-7)

    def test_fixed_gate_scores_available_only_after_warmup(self):
        base=torch.randn(2,12,5,4)
        ready=torch.ones(2,12,4,dtype=torch.bool)
        logits=torch.zeros(5,4)
        _,a=choose(base,ready,logits)
        self.assertTrue(torch.all(a[:,0,:,3]==1.))
        self.assertTrue(torch.allclose(a[:,4:],torch.full_like(a[:,4:],.25)))


if __name__=="__main__":
    unittest.main()
