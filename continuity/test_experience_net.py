"""Offline, synthetic tests for the per-contact nonlinear challenger."""
import base64
import json
from unittest import TestCase

import numpy as np

from experience_net import ExperienceNet, PARAMETERS, WINDOW
from plasticity import Heads, Output, LIMIT, MAX_LOGIT, design, with_lag

NONE = Output(np.zeros(2), 0., 0., .5)
ZERO = [0., 0.]


def event(i):
    # Both signs are needed. A linear predictor cannot separate the four
    # combinations; neither a motor ID nor a contact ID appears in x.
    a = 1 if i % 2 else -1
    b = 1 if i % 4 < 2 else -1
    x = design([.5]*12, ZERO, [a] + [0.]*15, [b*20000]*24)
    return x, np.array([.065, -.045]) * a*b, int(a*b > 0)


def fit(n=96, *, flip=False, reverse=False, arm=None, same=False, start=0, model=None):
    model = model or ExperienceNet()
    for i in range(start, start+n):
        x, y, k = event(i)
        if arm is not None:
            k = arm(i)
        model.learn(x, ZERO, -y if reverse else y, k ^ int(flip),
                    0 if same else i//4, NONE)
    return model


class ExperienceTests(TestCase):
    def test_no_cold_personality_or_empty_correction(self):
        model = ExperienceNet()
        x = event(0)[0]
        ref = Output(np.array([-.18, .07]), .4, .5, .6)
        self.assertIs(model.read(x, ref), ref)
        np.testing.assert_array_equal(model.predict(x), ZERO)
        stats = model.report()
        self.assertEqual(stats["norm"], 0.)
        self.assertEqual(stats["pairs"], 0)
        self.assertFalse(stats["active"])
        self.assertEqual(PARAMETERS, 1826)
        self.assertEqual(PARAMETERS, model.hidden.size + model.readout.size)
        self.assertEqual(PARAMETERS, stats["parameters"])

    def test_two_layers_actually_fit_and_do_not_share(self):
        frozen = ExperienceNet()
        before = frozen.dump()
        model = fit(1)
        self.assertEqual(model.report()["hiddenNorm"], 0.)
        self.assertGreater(model.report()["readoutNorm"], 0.)
        fit(15, model=model, start=1)
        self.assertGreater(model.report()["hiddenNorm"], 0.)
        changed = model.predict(event(0)[0])
        readout_only = ExperienceNet()
        readout_only.readout[:] = model.readout
        self.assertFalse(np.array_equal(changed, readout_only.predict(event(0)[0])))
        self.assertEqual(frozen.dump(), before)

    def test_actual_errors_measured_before_learning_not_clipped_for_display(self):
        model = ExperienceNet()
        x = event(0)[0]
        model.learn(x, [0., .5], [.8, -.5], 1, 0, NONE)
        r = model.report()
        self.assertAlmostEqual(r["candidateMse"], (.8**2+1.)/2)
        self.assertEqual(r["candidateMse"], r["baselineMse"])
        self.assertEqual(r["referenceMse"], r["baselineMse"])
        self.assertGreater(np.linalg.norm(model.predict(x)), 0.)
        record = []
        for i in range(1, 71):
            x, y, k = event(i)
            ref = Output(np.ones(2)*.02, 0., .1, .5)
            record.append([float(np.square(y-d).mean()) for d in
                           (np.zeros(2), ref.delta, model.predict(x))])
            model.learn(x, ZERO, y, k, i//4, ref)
        r = model.report()
        np.testing.assert_allclose([r["baselineMse"], r["referenceMse"], r["candidateMse"]],
                                   np.mean(record[-WINDOW:], axis=0), rtol=1.e-12)

    def test_no_observed_change_no_new_effect(self):
        model = ExperienceNet()
        for i in range(144):
            x, y, k = event(i)
            model.learn(x, y, y, k, i//4, NONE)
        self.assertEqual(model.report()["norm"], 0.)
        self.assertIs(model.read(x, NONE), NONE)

    def test_support_is_recent_not_lifetime(self):
        x = event(0)[0]
        for model in (fit(WINDOW-1), fit(arm=lambda i: 0), fit(same=True)):
            self.assertIs(model.read(x, NONE), NONE)
        model = fit()
        self.assertGreater(model.strength(), 0.)
        fit(48, model=model, start=96, arm=lambda i: 0)
        self.assertIs(model.read(x, NONE), NONE)
        self.assertEqual(model.report()["samples"], [48, 0])
        fit(48, model=model, start=144)
        self.assertGreater(model.strength(), 0.)

    def test_must_outperform_both_controls_in_both_blocks_and_tail(self):
        for block in (range(48, 72), range(72, 96), range(88, 96), range(96)):
            model = ExperienceNet()
            for i in range(96):
                x, y, k = event(i)
                perfect = Output(y, .1, .8, .5)
                model.learn(x, ZERO, y, k, i//4, perfect if i in block else NONE)
            self.assertIs(model.read(x, perfect), perfect)
        # Beating a *bad* reference cannot replace a perfect shared forecast.
        model = ExperienceNet()
        ref = Output(np.array([.1, .1]), 0., .7, .5)
        for i in range(120):
            x, y, k = event(i)
            model.learn(x, y, y, k, i//4, ref)
        self.assertIs(model.read(x, ref), ref)

    def test_nonlinear_interaction_survives_real_reference(self):
        net, heads = ExperienceNet(), Heads()
        for i in range(160):
            x, y, k = event(i)
            ref = heads.read(x)
            net.learn(x, ZERO, y, k, i//4, ref)
            heads.learn(x, ZERO, y, k, i//4)
        for j in range(4):
            x, y, _ = event(j)
            ref = heads.read(x)
            learned = net.read(x, ref)
            self.assertLess(np.linalg.norm(learned.delta-y), np.linalg.norm(ref.delta-y))
            self.assertGreater(learned.strength, 0.)
            self.assertLessEqual(learned.strength, 1.)

    def test_reversal_veto_then_relearn(self):
        model = fit()
        x, y, _ = event(0)
        a = model.read(x, NONE)
        self.assertGreater(a.delta @ y, 0.)
        fit(1, reverse=True, flip=True, model=model, start=96)
        self.assertIs(model.read(x, NONE), NONE)
        self.assertGreater(model.report()["norm"], 0.)
        fit(127, reverse=True, flip=True, model=model, start=97)
        b = model.read(x, NONE)
        self.assertLess(b.delta @ y, 0.)
        self.assertLess(a.shift*b.shift, 0.)

    def test_slot_names_and_axis_signs_are_symmetric(self):
        first, swapped, mirrored = fit(), fit(flip=True), fit(reverse=True)
        self.assertEqual(first.dump()["hidden"], swapped.dump()["hidden"])
        self.assertEqual(first.dump()["readout"], swapped.dump()["readout"])
        for j in range(4):
            x = event(j)[0]
            a, b, c = (n.read(x, NONE) for n in (first, swapped, mirrored))
            self.assertNotEqual(a.shift, 0.)
            np.testing.assert_array_equal(a.delta, b.delta)
            np.testing.assert_array_equal(a.delta, -c.delta)
            self.assertAlmostEqual(a.shift, -b.shift, places=13)
            self.assertAlmostEqual(a.shift, c.shift, places=13)
            self.assertAlmostEqual(with_lag(.18, a.shift)+with_lag(.82, b.shift), 1.)

    def test_prediction_quality_does_not_create_action_link(self):
        # Both arms have identical outcome distributions but unequal counts.
        net = fit(arm=lambda i: int((i//4) % 3 == 0))
        self.assertTrue(net.report()["active"])
        for j in range(4):
            x = event(j)[0]
            self.assertEqual(net.read(x, NONE).shift, 0.)
            old = Output(np.array([.002, -.008]), .17, .42, .5)
            self.assertEqual(net.read(x, old).shift, old.shift)

    def test_reads_are_pure_and_bounded_with_extreme_prior(self):
        model = fit()
        before = model.dump()
        stats = model.report()
        for sign in (-1., 1.):
            ref = Output(np.array([LIMIT, -LIMIT]), MAX_LOGIT*sign, 1., .5)
            for x in (np.ones(55)*sign, np.zeros(55), event(0)[0]):
                r = model.read(x, ref)
                self.assertTrue((np.abs(r.delta) <= LIMIT).all())
                self.assertTrue((np.abs(model.predict(x)) <= LIMIT).all())
                self.assertLessEqual(abs(r.shift), MAX_LOGIT)
                self.assertLessEqual(r.strength, 1.)
                self.assertIs(type(r.shift), float)
                self.assertIs(type(r.strength), float)
        self.assertEqual(before, model.dump())
        self.assertEqual(stats, model.report())
        json.dumps(stats, allow_nan=False)
        for i in range(96, 152):
            model.learn(event(i)[0], [16., -16.], [-1., 1.], i % 2, i//4, NONE)
        self.assertEqual(model.dump(), ExperienceNet.restore(model.dump()).dump())

    def test_invalid_inputs_cannot_partially_update(self):
        model = fit()
        before = model.dump()
        sample = list((event(0)[0], ZERO, ZERO, 1, 27, NONE))
        for col, bad in ((0, [0.]*54), (0, np.full(55, np.inf)), (0, ["0"]*55),
                         (1, [17., 0.]), (2, [0., np.nan]), (2, [False, .03]),
                         (2, [0., 1.01]), (3, 2), (3, True), (4, False), (4, 11),
                         (5, None), (5, Output(np.zeros(2), 1., 0., .4)),
                         (5, Output(np.zeros(2), 0., 0., float("nan")))):
            copy = sample[:]
            copy[col] = bad
            with self.assertRaises(ValueError):
                model.learn(*copy)
            self.assertEqual(before, model.dump())

    def test_checkpoint_and_replay_are_exact_through_window_boundaries(self):
        for n in (0, 1, 17, 47, 48, 49, 127):
            model = fit(n)
            raw = json.dumps(model.dump(), allow_nan=False)
            self.assertLess(len(raw), 25000)
            other = ExperienceNet.restore(json.loads(raw))
            self.assertEqual(model.dump(), other.dump())
            self.assertEqual(model.report(), other.report())
            fit(16, start=n, model=model)
            fit(16, start=n, model=other)
            self.assertEqual(model.dump(), other.dump())
            self.assertEqual(model.report(), other.report())
            self.assertEqual(model.dump(), fit(n+16).dump())

    def test_rejects_inconsistent_or_uncanonical_snapshots(self):
        d = fit().dump()
        for key, bad in (("extra", None), ("pairs", True), ("pairs", -1),
                         ("days", 0), ("days", 96), ("format", "other"),
                         ("hidden", "x"), ("window", d["window"]+"="),
                         ("readout", "!"*len(d["readout"]))):
            with self.assertRaises(ValueError):
                ExperienceNet.restore({**d, key: bad})
        for key, k, val in (("window", 0, 200.), ("window", 1, .7), ("window", 4, .201),
                            ("window", 2, 18.), ("hidden", 8, np.inf),
                            ("readout", 0, np.nan), ("readout", 0, 10.)):
            arr = np.frombuffer(base64.b64decode(d[key]), dtype="<f8").copy()
            arr[k] = val
            encoded = base64.b64encode(arr.tobytes()).decode("ascii")
            with self.assertRaises(ValueError):
                ExperienceNet.restore({**d, key: encoded})


class ProjectedNetworkTests(TestCase):
    def test_activated_projection_retraction_reinclusion_and_warm_continuation(self):
        # This is an in-memory, synthetic journal, not the shared 40M engine.
        # Reuse the chronological receipt fixture and real index/snapshot path.
        from test_growth import PairSelection
        import growth_state

        journal = PairSelection()
        journal.setUp()
        self.addCleanup(journal.doCleanups)
        db, growth = journal.db, journal.g
        rng = np.random.default_rng(2201)
        residual = np.zeros(2)
        for sign, size in ((1, 320), (-1, 192)):
            for i in range(size):
                a, b = rng.choice((-1, 1), size=2).tolist()
                move = int(a*b*sign > 0)
                sensors = [.5]*12
                sensors[1], sensors[3] = (.5+residual).tolist()
                # Old receipts: true hidden inputs, no new network assertion.
                audit = dict(h=[31000*a]*12+[31000*b]*12, base=[0., 0.], n=i,
                             gain=0., recent=.5, shift=0., without=.5, other=move,
                             beforeLag=.5, preChoice=move)
                journal.add(sensors=sensors, chosen=move, v2=audit)
                residual = sign*a*b*np.array([.06, -.055])
            before = journal.report()
            self.assertEqual(before["network"]["pairs"], before["pairs"])
            self.assertTrue(before["network"]["active"])
            weights = growth.view.net.dump()
            with db:
                self.assertTrue(growth_state.write(db, growth.view, growth.key))
            growth.clear()
            journal.memory.clear()
            self.assertEqual(before, journal.report())
            self.assertEqual(growth.view.saved, before["pairs"])
            self.assertEqual(weights, growth.view.net.dump())
            with db:
                db.execute("update events set excluded=1 where id=12")
            revised = journal.report()
            self.assertEqual(revised["network"]["pairs"], before["pairs"]-2)
            self.assertEqual(growth.view.saved, 0)
            self.assertNotEqual(weights, growth.view.net.dump())
            with db:
                db.execute("update events set excluded=0 where id=12")
            self.assertEqual(before, journal.report())
            self.assertEqual(weights, growth.view.net.dump())
        self.assertEqual(before["network"]["pairs"], 511)
