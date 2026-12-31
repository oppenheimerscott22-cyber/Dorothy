"""Causal, invariance, rollback and protocol tests on synthetic tensor fixtures."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study
import worlds
import numpy as np
import torch
from network import Batch, Scale, normalize
from router import Predictions, Offers, Router, context, exponential
from correction import Correction, MODES, prepare, predict
from online2403 import sequential


def fixture(n=17, seed=2413, b=2):
    g = torch.Generator().manual_seed(seed)
    keys = torch.randn(3, 16, generator=g)
    keys = keys / keys.norm(dim=-1, keepdim=True)
    keys = keys[torch.arange(n) % 3].expand(b, -1, -1).clone()
    return Batch(torch.randn(b, n, 44, generator=g), keys, torch.randn(b, n, 5, generator=g))


class Information(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1)
        torch.manual_seed(123)
        self.batch = fixture()
        self.predictor = Predictions().requires_grad_(False)
        self.scale = Scale.fit(fixture(26, seed=322))
        self.offers = self.predictor(self.batch, self.scale)

    def data(self, mode="residual"):
        return prepare(self.offers, self.batch, self.scale, mode)

    def test_baseline_and_rollback_are_exact(self):
        y = normalize(self.batch, self.scale)[1]
        for mode in MODES:
            m = Correction(mode)
            d = self.data(mode)
            oracle = exponential(Offers(d.proposals, d.ready), y, 18., 8.)
            reverted = m(d, enabled=False)
            self.assertTrue(torch.equal(reverted.forecast, oracle))
            self.assertEqual(reverted.strength.count_nonzero(), 0)
            self.assertTrue(torch.equal(m(d).forecast[:, :4], oracle[:, :4]))

    def test_clipped_strength_and_ineligible_paths(self):
        for mode in MODES:
            d = self.data(mode)
            huge = d._replace(proposals=d.proposals * 1000., direction=d.direction * 1000.)
            out = Correction(mode)(huge)
            self.assertLessEqual(float((out.forecast - d.baseline).detach().abs().max()), 2.00001)
            self.assertTrue(torch.all((out.strength >= 0.) & (out.strength <= 1.)))
            self.assertEqual(out.alternative_mix.masked_select(~d.ready.unsqueeze(-2)).count_nonzero(), 0)
            self.assertTrue(torch.allclose(out.alternative_mix.sum(-1), torch.ones_like(d.baseline)))

    def test_no_outcome_or_future_visible_before_prediction(self):
        other = Batch(*(z.clone() for z in self.batch))
        other.y[:, 8:] = -3.
        other.key[:, 9:] = 0.
        other.x[:, 9:] = 5.
        p = self.predictor(other, self.scale)
        for mode in MODES:
            m = Correction(mode)
            d = prepare(p, other, self.scale, mode)
            for a, b in zip(m(self.data(mode)), m(d)):
                self.assertTrue(torch.equal(a[:, :9], b[:, :9]), mode)

    def test_no_cross_stream_or_future_gradients(self):
        batch = self.batch._replace(y=self.batch.y.clone().requires_grad_())
        p = self.predictor(batch, self.scale)
        model = Correction()
        out = model(prepare(p, batch, self.scale, "residual"))
        grad, = torch.autograd.grad(out.forecast[0, 10].sum(), batch.y)
        self.assertTrue(torch.isfinite(grad).all())
        self.assertGreater(int(grad[0, :10].count_nonzero()), 0)
        self.assertEqual(int(grad[0, 10:].count_nonzero()), 0)
        self.assertEqual(int(grad[1].count_nonzero()), 0)

    def test_mirror_errors_mirror_correction_not_confidence(self):
        # Isolate the correction from the predictor: jointly negate all
        # normalized proposals and normalized outcomes.
        batch = self.batch._replace(y=2. * self.scale.my - self.batch.y)
        rev = Offers(-self.offers.prediction, self.offers.ready)
        for mode in MODES:
            m = Correction(mode)
            a = m(self.data(mode))
            b = m(prepare(rev, batch, self.scale, mode))
            self.assertTrue(torch.allclose(a.forecast, -b.forecast, atol=1.e-5), mode)
            self.assertTrue(torch.allclose(a.strength, b.strength, atol=1.e-5), mode)

    def test_symbol_dimension_renaming_does_not_assign_a_value(self):
        other = self.batch._replace(key=self.batch.key.roll(4, dims=-1))
        a = self.data()
        b = prepare(self.predictor(other, self.scale), other, self.scale, "residual")
        m = Correction()
        self.assertTrue(torch.allclose(m(a).forecast, m(b).forecast, atol=1.e-5))

    def test_no_prior_has_no_direct_personal_input(self):
        p = self.offers.prediction.clone()
        p[..., 3] += 10.
        d = prepare(Offers(p, self.offers.ready), self.batch, self.scale, "no_prior")
        self.assertEqual(d.proposals.size(-1), 3)
        for a, b in zip(d, self.data("no_prior")):
            self.assertTrue(torch.equal(a, b))

    def test_no_sign_or_no_extra_error_is_isolated(self):
        for mode in ("no_loss", "no_sign"):
            data = self.data(mode)
            m = Correction(mode)
            self.assertEqual(data.direction.count_nonzero(), 0)
            other = data._replace(direction=torch.randn_like(data.direction))
            self.assertTrue(torch.equal(m(data).forecast, m(other).forecast))
        self.assertTrue(torch.all(self.data("no_loss").features == 1.))
        self.assertGreater(int(self.data().direction.count_nonzero()), 0)

    def test_readout_only_from_completed_history(self):
        model = Correction()
        x, k, y = [z[0] for z in self.batch]
        full = model(self.data())
        for t in (0, 2, 5, 9, 16):
            val, alpha = predict(self.predictor, model, self.scale, x[:t+1], k[:t+1], y[:t])
            expected = full.forecast[0, t] * self.scale.sy + self.scale.my
            self.assertTrue(torch.allclose(val, expected, atol=2.e-5))
            self.assertTrue(torch.allclose(alpha, full.strength[0, t], atol=2.e-5))
        for invalid in (y, y[:-2], torch.full_like(y[:-1], float("nan"))):
            with self.assertRaises(ValueError):
                predict(self.predictor, model, self.scale, x, k, invalid)

    def test_pretrained_proposals_frozen_when_learning(self):
        for mode in MODES:
            m = Correction(mode)
            d = self.data(mode)
            self.assertFalse(any(row.requires_grad for row in d))
            loss = (m(d).forecast - normalize(self.batch, self.scale)[1]).square().mean()
            loss.backward()
            self.assertTrue(all(p.grad is None for p in self.predictor.parameters()))
            self.assertTrue(all(p.grad is not None and torch.isfinite(p.grad).all() for p in m.parameters()))
            self.assertGreater(float(m.scorer[-1].weight.grad.abs().sum()), 0.)

    @torch.no_grad()
    def test_independent_online_three_way_check(self):
        def export(module):
            return {name: tensor.double().numpy() for name, tensor in module.state_dict().items()}

        model, gate = Correction(), Router()
        s = {k: v.double().numpy() for k, v in self.scale._asdict().items()}
        scores, strength = sequential([v.double().numpy() for v in self.batch], s,
                                      export(self.predictor), export(gate), export(model),
                                      {"decay": 5., "temperature": 2.})
        result = model(self.data())
        target = normalize(self.batch, self.scale)[1]
        expected = {"adaptive": exponential(self.offers, target, 5., 2.),
                    "gate2402": gate(context(self.offers, self.batch, self.scale))[0],
                    "residual": result.forecast}
        for name, prediction in expected.items():
            np.testing.assert_allclose(scores[name], (prediction - target).square(), atol=2.e-5)
        np.testing.assert_allclose(strength, result.strength, atol=2.e-5)


class Protocol(unittest.TestCase):
    def test_new_families_and_no_overlapping_seeds(self):
        prior = {f for ids in worlds.previous.SPLIT.values() for f in ids}
        new = [i for group in worlds.SPLIT.values() for i in group]
        self.assertEqual(len(new), len(set(new)))
        self.assertFalse(prior.intersection(new))
        self.assertFalse(set(study.SEEDS).intersection(study.previous.SEEDS))
        self.assertEqual(len(new), 224)
        for name in ("experts", "routing"):
            types = [worlds.previous.scenarios(name, w)[0] for w in worlds.SPLIT[name]]
            self.assertEqual(types.count("noise"), len(types) // 3)

    def test_group_window_slicing(self):
        for group in ("select", "sealed"):
            mask = study.section(group, "cpu")
            for w, family in enumerate(worlds.SPLIT[group]):
                pivot = worlds.previous.cut(family)
                for label, idx, rows in mask:
                    start = pivot + (24 if label == "later24" else 0)
                    length = 24 if idx == 2 else 48
                    self.assertEqual(rows[w].nonzero().flatten().tolist(), list(range(start, start + length)))
                    self.assertAlmostEqual(float(rows[w].sum()), 1., places=5)

    def test_close_misses_do_not_pass_and_heldout_requires_interval(self):
        main = {"gainPct": 4.999999, "ci95Pct": [1., 6.]}
        pairs = {name: main for name in ("adaptive", "no_loss", "no_prior", "gate2402")}
        gain = dict(change24=0., noise=.1)
        self.assertFalse(study.checks(pairs, "adaptive", gain, [0.], True)["benefit"])
        pairs["adaptive"] = {"gainPct": 5., "ci95Pct": [-.01, 8.]}
        self.assertTrue(all(study.checks(pairs, "adaptive", gain, [0.], True).values()))
        self.assertFalse(study.checks(pairs, "adaptive", gain, [0.], False)["benefit"])
        gain["noise"] = -1.e-10
        self.assertFalse(study.checks(pairs, "adaptive", gain, [0.], True)["earlyAndNoise"])

    def test_paired_world_bootstrap(self):
        for n in (24, 32):
            pair = study.paired(dict(byFamily=np.ones(n)), dict(byFamily=2. * np.ones(n)))
            self.assertEqual(pair["gainPct"], 50.)
            self.assertEqual(pair["ci95Pct"], [50., 50.])

    def test_unlocked_data_cannot_be_created_without_a_validation_lock(self):
        with self.assertRaises(FileNotFoundError):
            worlds.authorize(Path(__file__).resolve().parent)


if __name__ == "__main__":
    unittest.main()
