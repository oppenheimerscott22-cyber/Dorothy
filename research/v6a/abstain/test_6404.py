"""Numerical and flow tests. Generator examples use only non-study family ids."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np

import world
import learn
import score


def fixture():
    r = np.random.default_rng(15377)
    shape = 5, 42
    data = {"x": r.standard_normal((*shape, 23)).astype("f4"),
            "y": r.standard_normal((*shape, 5)).astype("f4"),
            "valid": np.ones(shape), "hour": r.uniform(0., 24., shape),
            "token": r.integers(0, 4, size=shape), "channel": r.integers(0, 2, size=shape)}
    data["valid"][2, 24:] = 0
    def mlp(widths):
        weights = {}
        for j, (a, b) in enumerate(zip(widths, widths[1:])):
            weights[f"{2*j}.weight"] = .08 * r.standard_normal((b, a))
            weights[f"{2*j}.bias"] = .08 * r.standard_normal(b)
        return weights
    return data, learn.fit_constants(data), mlp((23, 48, 24, 5)), mlp((111, 64, 32, 5))


class Streams(unittest.TestCase):
    def test_family_ids_never_overlap(self):
        ids = [f for group in world.GROUPS.values() for f in group]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 188)
        for group in ("state", "head"):
            names = [world.modes(group, i)[0] for i in world.GROUPS[group]]
            self.assertEqual({names.count(name) for name in world.ENV}, {len(names) // 6})

    def test_new_alphabets_and_uneven_calendar(self):
        names = []
        for i in (428, 429):
            seq = list(world.events(i, "clock"))
            names.append({row[0][:3] for row in seq})
            clocks = np.asarray([row[1] for row in seq])
            self.assertTrue((np.diff(clocks) > 0.).all())
            self.assertTrue((np.abs(clocks[6:] - clocks[:-6] - 86400.) < 600.).all())
        self.assertFalse(names[0] & names[1])

    def test_common_prefix_rev_and_channel(self):
        for family in (430, 431, 432):
            cut = world.boundary(family)
            a, b, c = [list(world.events(family, m)) for m in ("steady", "break", "channel")]
            self.assertEqual(a[:cut+1], b[:cut+1])
            self.assertNotEqual(a[cut+1][1], b[cut+1][1])
            self.assertEqual(a[:cut], c[:cut])
            self.assertEqual(c[cut][3], 1)
            self.assertEqual(a[cut][0][:3], c[cut][0][:3])

    def test_sparse_is_exact_subsequence_without_extra_inputs(self):
        a = list(world.events(433, "steady"))
        b = list(world.events(433, "sparse"))
        self.assertEqual((len(a), len(b)), (85, 29))
        self.assertTrue(all(e in a for e in b))
        self.assertEqual((b[0], b[-1]), (a[0], a[-1]))
        self.assertTrue(all(p[1] < q[1] for p, q in zip(b, b[1:])))

    def test_protocol_digest(self):
        from hashlib import sha256
        self.assertEqual(sha256((world.HERE / "PROTOCOL.md").read_text("utf8").encode()).hexdigest(),
                         world.PROTOCOL)

    def test_cannot_unlock_by_changing_one_flag(self):
        with patch.object(world, "read", side_effect=[{"allowSealed": True}, {"allowSealed": False}]):
            with self.assertRaises(ValueError):
                world.authorize(Path("no-write"))


class Causality(unittest.TestCase):
    def setUp(self):
        self.data, *self.weights = fixture()
        self.p, self.y = learn.proposals(self.data, *self.weights)

    def test_target_is_not_known_until_next_step(self):
        changed = {k: v.copy() for k, v in self.data.items()}
        changed["x"][:, 19:] *= -2.
        changed["y"][:, 18:] += 3.
        changed["token"][:, 19:] = 0
        changed["channel"][:, 19:] = 0
        changed["hour"][:, 19:] = 5.
        after, y = learn.proposals(changed, *self.weights)
        for k in self.p:
            np.testing.assert_allclose(self.p[k][:, :19], after[k][:, :19], atol=1.e-9)
        before = learn.choose(self.p["state"], self.p["raw"], self.y, self.data["valid"])
        later = learn.choose(after["state"], after["raw"], y, changed["valid"])
        for a, b in zip(before[:3], later[:3]):
            np.testing.assert_allclose(a[:, :19], b[:, :19], atol=1.e-9)

    def test_cross_person_isolation(self):
        changed = {k: v.copy() for k, v in self.data.items()}
        changed["x"][1] = 0.
        changed["y"][1] *= 3.
        after = learn.proposals(changed, *self.weights)[0]
        for k, values in self.p.items():
            np.testing.assert_array_equal(after[k][[0, 2, 3, 4]], values[[0, 2, 3, 4]])

    def test_numeric_relabelling(self):
        swapped = dict(self.data)
        swapped["token"] = np.take([3, 2, 0, 1], self.data["token"])
        swapped["channel"] = 1 - self.data["channel"]
        after = learn.proposals(swapped, *self.weights)[0]
        for k, expected in self.p.items():
            np.testing.assert_allclose(after[k], expected, rtol=0., atol=1.e-9)

    def test_prior_four_movements_and_cold_start(self):
        self.assertFalse(self.p["sma4"][:, 0].any())
        for t in range(1, 18):
            np.testing.assert_allclose(self.p["sma4"][:, t], self.y[:, max(0, t-4):t].mean(1))

    def test_missing_past_receipt_is_not_a_false_target(self):
        first = {k: v.copy() for k, v in self.data.items()}
        first["valid"][:, 11] = 0.
        second = {k: v.copy() for k, v in first.items()}
        second["y"][:, 11] *= -500.
        a = learn.proposals(first, *self.weights)[0]
        b = learn.proposals(second, *self.weights)[0]
        for key in a:
            np.testing.assert_allclose(a[key], b[key], atol=1.e-9)

    def test_innovation_bound_and_independent_candidate(self):
        change = self.p["raw"] - self.p["state"]
        self.assertTrue((np.abs(change) <= 2.000001).all())
        self.assertGreater(np.abs(change).max(), 0.)
        self.assertEqual(set(self.p) - set(learn.CONTROLS), {"raw"})

    def test_rollback_default_is_bit_exact(self):
        for name in learn.CONTROLS:
            out = learn.choose(self.p[name], self.p["raw"], self.y, self.data["valid"], enabled=False)
            self.assertFalse(out[1].any())
            self.assertTrue(np.array_equal(self.p[name], out[0]))

    def test_whole_prefix_replay(self):
        for t in (0, 6, 16, 27):
            partial = {k: v[:, :t+1].copy() for k, v in self.data.items()}
            partial["y"][:, -1] = 0.
            p, y = learn.proposals(partial, *self.weights)
            for key in self.p:
                np.testing.assert_allclose(p[key][:, -1], self.p[key][:, t], rtol=0., atol=1.e-9)
            for args in ((self.p, self.y, self.data), (p, y, partial)):
                proposals, truth, data = args
                out, active, _, _ = learn.choose(proposals["rls16"], proposals["raw"], truth, data["valid"])
                if proposals is self.p:
                    expected, opened = out[:, t], active[:, t]
                else:
                    np.testing.assert_allclose(out[:, -1], expected, atol=1.e-9)
                    self.assertTrue(np.array_equal(active[:, -1], opened))


class Evidence(unittest.TestCase):
    def test_prequential_veto(self):
        signal = np.full((2, 20), .4)
        signal[0, 9] = -.40
        signal[1, 8:10] = -.04
        active, veto = learn.decide(signal, np.ones_like(signal))
        self.assertFalse(active[:, :6].any())
        self.assertTrue(active[:, 8].all())
        self.assertTrue(veto[:, 10].all())
        self.assertFalse(active[:, 10].any())
        self.assertTrue(active[:, -1].all())

    def test_no_effect_when_the_observable_past_is_uninformative(self):
        z = np.zeros((3, 60))
        self.assertFalse(learn.decide(z, np.ones_like(z))[0].any())
        self.assertFalse(learn.decide(z + .8, z)[0].any())

    def test_evidence_withdrawal_and_rebuild(self):
        gain = np.full((1, 24), .15)
        present = np.ones_like(gain)
        original = learn.decide(gain, present)[0]
        present[0, 2] = 0.
        revised = learn.decide(gain, present)[0]
        self.assertTrue(np.array_equal(revised[:, :3], original[:, :3]))
        self.assertFalse(np.array_equal(revised, original))
        present[0, 2] = 1.
        self.assertTrue(np.array_equal(learn.decide(gain, present)[0], original))


class Metrics(unittest.TestCase):
    def make(self):
        valid = np.ones((144, 84))
        valid[1::6, 28:] = 0.
        return valid, np.ones((3, 144, 84, 5))

    def test_equal_trajectory_weight_and_padding(self):
        valid, errors = self.make()
        errors[:, 1::6, :28] = 7.
        errors[:, 1::6, 28:] = 1.e8
        report = score.summaries(errors, valid, "validation")
        self.assertEqual(report["loss"], 2.)
        self.assertEqual(report["byEnv"]["sparse"], 7.)
        self.assertEqual(report["delayMean"], 7.)

    def test_recovery_censoring_is_not_dropped(self):
        valid, errors = self.make()
        for i, family in enumerate(world.GROUPS["validation"]):
            errors[:, 6*i+4, world.boundary(family):] = 4.
        report = score.summaries(errors, valid, "validation")
        self.assertEqual(report["delayMean"], 31.)
        self.assertEqual(report["unresolved"], 72)
        self.assertEqual(report["windows"]["break1"], 4.)

    def test_family_bootstrap(self):
        ids = np.random.default_rng(12).integers(24, size=(10000, 24))
        result = score.paired({"byFamily": [1.] * 24}, {"byFamily": [2.] * 24}, ids)
        self.assertEqual(result["ci95Pct"], [50., 50.])


if __name__ == "__main__":
    unittest.main()
