"""Synthetic tests and an optional prospective experiment; no profile or account."""
from collections import deque
from copy import deepcopy
import json
import math
from pathlib import Path
import random
import sqlite3
import sys
from types import SimpleNamespace
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from consolidation import Consolidation, LIMIT, MIX, SLOW, TEST, WINDOW
from plasticity import Output


ZERO = np.zeros(2)
TARGET = np.array([.06, -.03])
REF = Output(ZERO, -.07, 0., .57)


def put(s, day, target=TARGET, awake=ZERO):
    i = s.cursor+1
    if not s.observe(i, i+1, day, target, awake):
        raise AssertionError("fresh observation missing")
    return i+1


def days(s, start, n, *, k=3, target=TARGET, awake=ZERO, seal=True):
    for j in range(start, start+n):
        for _ in range(k):
            put(s, j, target, awake)
        if seal and not s.wake(s.cursor+1):
            raise AssertionError("wake did not consolidate pending observations")
    return s


def roundtrip(s):
    return Consolidation.restore(json.loads(json.dumps(s.dump(), allow_nan=False)), s.cursor)


class SleepTests(unittest.TestCase):
    def test_unobserved_silence_and_repeated_wake_are_not_evidence(self):
        s = Consolidation()
        blank = s.report()
        for w in (1, 2, 2, 5, 6):
            self.assertFalse(s.wake(w))
        self.assertEqual(blank, s.report())
        self.assertIs(s.read(REF), REF)
        last = put(s, 2)
        self.assertFalse(s.observe(last-1, last, 2, TARGET, ZERO))
        self.assertEqual(s.count, 1)
        self.assertTrue(s.wake(12))
        before = s.report()
        self.assertEqual((before['days'], before['cycles'], before['lastWake']), (1, 1, 12))
        self.assertFalse(s.wake(12))
        self.assertFalse(s.wake(14))
        self.assertEqual(before, s.report())
        self.assertEqual(roundtrip(s).report(), before)

    def test_no_trial_without_distinct_dates_and_real_sleep(self):
        s = days(Consolidation(), 2, 30, seal=False)
        self.assertEqual(s.report()['consolidated'], 0)
        self.assertEqual(s.report()['pending'], 90)
        self.assertFalse(s.report()['born'])
        s.wake(s.cursor+1)
        self.assertEqual(s.report()['cycles'], 1)
        self.assertIs(s.read(REF), REF)
        self.assertFalse(s.report()['born'])
        other = Consolidation()
        for _ in range(12):
            days(other, 2, 1, k=2)
        self.assertEqual((other.days, other.cycles), (1, 12))
        self.assertFalse(other.report()['born'])
        self.assertEqual(roundtrip(other).report(), other.report())

    def test_frozen_after_wake_holdout_and_delayed_entry(self):
        s = days(Consolidation(), 0, 4)
        frozen = s.report()
        self.assertEqual((frozen["pending"], frozen["tested"], frozen["born"]), (0, 0, s.cursor))
        self.assertEqual(frozen["sources"], [1, s.cursor-1])
        self.assertIs(s.read(REF), REF)
        put(s, 3)  # same date as discovery, even though it is later in the journal
        self.assertEqual(s.report()["tested"], 0)
        days(s, 4, 3)
        for _ in range(2):
            put(s, 7)
        self.assertEqual(s.report()["tested"], TEST-1)
        self.assertIs(s.read(REF), REF)
        put(s, 7)
        rpt = s.report()
        self.assertEqual(rpt["born"], frozen["born"])
        self.assertEqual(rpt["sources"], frozen["sources"])
        self.assertEqual(rpt["tested"], TEST)
        self.assertEqual(rpt["testDays"], 4)
        self.assertAlmostEqual(rpt["baselineMse"], float(np.square(TARGET).mean()))
        self.assertAlmostEqual(rpt["candidateMse"], rpt["baselineMse"]*(1.-MIX)**2)
        self.assertTrue(rpt["active"])
        self.assertEqual(rpt["strength"], .18)
        self.assertEqual(roundtrip(s).report(), rpt)

    def test_one_busy_day_cannot_validate_a_candidate(self):
        s = days(Consolidation(), 0, 4)
        days(s, 4, 1, k=20)
        days(s, 5, 3, k=1)
        self.assertEqual(s.report()['tested'], 23)
        self.assertEqual(s.report()['effective'], 7)
        self.assertIs(s.read(REF), REF)
        np.testing.assert_allclose(s.report()['slow'], TARGET)

    def test_equal_day_weight_fast_slow_and_same_day_resealing(self):
        s = days(Consolidation(), 0, 56, k=1)
        days(s, 56, 7, k=10, target=-TARGET)
        summary = s.report()
        np.testing.assert_allclose(summary["fast"], -TARGET)
        np.testing.assert_allclose(summary["slow"], TARGET*.75)
        self.assertEqual(summary["consolidated"], 126)
        put(s, 62, -TARGET)
        self.assertEqual(s.report()["pending"], 1)
        self.assertEqual(s.report()["fast"], summary["fast"])
        s.wake(s.cursor+1)
        self.assertEqual(s.days, 63)
        np.testing.assert_allclose(s.report()["fast"], -TARGET)
        self.assertEqual(roundtrip(s).dump(), s.dump())

    def test_equal_histories_do_not_leak_and_mirrored_histories_reverse(self):
        a = days(Consolidation(), 0, 8)
        b = days(Consolidation(), 0, 8, target=-TARGET)
        c = Consolidation()
        before = a.dump()
        self.assertIs(c.read(REF), REF)
        np.testing.assert_array_equal(a.read(REF).delta, -b.read(REF).delta)
        np.testing.assert_allclose(a.read(REF).delta, TARGET*MIX)
        other = Output(np.array([.19, -.199]), .33, .81, .32)
        old = other.delta.copy()
        for _ in range(6):
            out = a.read(other)
            self.assertEqual((out.shift, out.recent, out.strength), (.33, .32, .81))
            np.testing.assert_array_equal(out.delta, [LIMIT, -LIMIT])
            np.testing.assert_array_equal(other.delta, old)
        self.assertEqual(before, a.dump())

    def test_both_simple_comparators_have_veto_power(self):
        for target, awake in ((ZERO, -TARGET), (TARGET, TARGET)):
            s = days(Consolidation(), 0, 4)
            for day in range(4, 18):
                days(s, day, 1, target=target, awake=awake)
                self.assertIs(s.read(REF), REF)
        # A local residual is not a second copy of the previous adjustment.
        s = days(Consolidation(), 0, 8, target=TARGET, awake=TARGET*.5)
        self.assertTrue(s.strength())
        raw = Output(TARGET*.5, .05, .4, .4)
        np.testing.assert_allclose(s.read(raw).delta, TARGET*(1.+MIX)/2.)

    def test_surprise_veto_is_immediate_before_next_sleep_and_reversible(self):
        s = days(Consolidation(), 0, 16)
        self.assertTrue(s.strength())
        put(s, 16, -TARGET)
        self.assertFalse(s.strength())
        self.assertTrue(s.report()["veto"])
        self.assertEqual(roundtrip(s).dump(), s.dump())
        self.assertIs(s.read(REF), REF)
        days(s, 17, 15, target=-TARGET)
        self.assertTrue(s.strength())
        self.assertLess(float(s.read(REF).delta @ TARGET), 0.)
        self.assertGreater(s.report()['born'], 16*7)
        self.assertEqual(roundtrip(s).report(), s.report())

    def test_nonstationary_tail_blocks_old_advantage(self):
        s = days(Consolidation(), 0, 4)
        days(s, 4, 2)
        # A much smaller same-direction signal loses in the last two dates.
        # This is not a sign reversal or a catastrophic single miss.
        days(s, 6, 2, target=TARGET*.085, seal=False)
        self.assertTrue(s.report()["veto"])
        self.assertIs(s.read(REF), REF)

    def test_snapshot_during_partial_validation_and_rolling_eviction(self):
        s = Consolidation()
        for j in range(85):
            put(s, j)
            t = roundtrip(s)
            self.assertEqual(t.dump(), s.dump())
            days(s, j, 1, k=2)
            days(t, j, 1, k=2)
            self.assertEqual(t.report(), s.report())
            self.assertEqual(t.dump(), s.dump())
        self.assertEqual(len(s.dump()["sealed"]), SLOW)
        self.assertEqual(s.report()["testDays"], WINDOW)
        days(s, 85, 300, k=1, seal=False)
        self.assertEqual(roundtrip(s).report(), s.report())
        s.wake(s.cursor+1)
        self.assertEqual(s.report()["days"], 385)
        self.assertEqual(s.count, 555)
        self.assertEqual(s.dump(), roundtrip(s).dump())
        self.assertLess(len(json.dumps(s.dump())), 30000)

    def test_replay_without_source_and_reinstatement(self):
        # Retraction is replay over the same IDs, not a new fabricated pair.
        def replay(excluded):
            s = Consolidation()
            for d in range(8):
                for j in range(3):
                    left = d*7+2*j+1
                    if left not in excluded and left+1 not in excluded:
                        s.observe(left, left+1, d, TARGET, ZERO)
                s.wake(7*(d+1))
            return s
        before, reduced = replay(set()), replay({30})
        self.assertTrue(before.strength())
        self.assertFalse(reduced.strength())
        self.assertEqual(reduced.count, before.count-1)
        self.assertEqual(replay(set()).dump(), before.dump())

    def test_snapshot_invalid_fields_or_order_are_not_silently_adopted(self):
        s = days(Consolidation(), 0, 8)
        data = s.dump()
        for key, value in (("approved", True), ("cursor", s.cursor+1), ("count", -1),
                           ("cycles", True), ("days", 200), ("format", "unknown"),
                           ("born", 0), ("lastWake", 1), ("sealed", []), ("pending", [[1]]),
                           ("train", [[]]*57), ("scores", [None])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                Consolidation.restore({**data, key:value}, s.cursor)
        for key, row, col, bad in (("scores", 1, 0, 0), ("train", 0, 4, float("inf")),
                                   ("sealed", 0, 3, -1), ("scores", 0, 4, float("nan")),
                                   ("scores", 0, 8, 1), ("scores", 0, 1, data["born"]),
                                   ("scores", 0, 6, "activate")):
            altered = deepcopy(data)
            altered[key][row][col] = bad
            with self.subTest(key=key, col=col), self.assertRaises(ValueError):
                Consolidation.restore(altered, s.cursor)
        self.assertEqual(s.dump(), data)

    def test_reject_invalid_measurements_without_state_change(self):
        s = days(Consolidation(), 0, 2)
        before = s.dump()
        i = s.cursor+1
        for args in ((i,i+2,4,TARGET,ZERO), (i,i+1,0,TARGET,ZERO),
                     (i-1,i,3,TARGET,ZERO), (i,i+1,4,["0","0"],ZERO),
                     (i,i+1,4,[math.nan,0.],ZERO), (i,i+1,4,[18.,0.],ZERO),
                     (i,i+1,4,ZERO,[.3,.3]), (i,i+1,4,ZERO,[0.])):
            with self.assertRaises(ValueError):
                s.observe(*args)
        with self.assertRaises(ValueError):
            s.wake(i-2)
        self.assertEqual(before, s.dump())

    def test_independent_noise_is_not_a_reason_to_enable(self):
        rng = random.Random(24010)
        s = Consolidation()
        for j in range(120):
            for _ in range(4):
                put(s, j, [rng.uniform(-.08,.08),rng.uniform(-.08,.08)])
                self.assertIs(s.read(REF), REF)
            s.wake(s.cursor+1)


class JournalSleepTests(unittest.TestCase):
    """Exercise the real projection and checkpoint SQL on a two-contact in-memory fixture."""
    def setUp(self):
        from test_atlas import fixture, BASE
        import atlas
        import personal_growth
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        fixture(self.db)
        self.db.executescript("create table contacts(id integer primary key);"
                              "insert into contacts values(1),(2);")
        self.memory, self.growth = atlas.Atlas(), personal_growth.Growth()
        self.store = SimpleNamespace(db=self.db, uid="synthetic", active=True, version=0,
                                     person=SimpleNamespace(adapter=SimpleNamespace(controls={})))
        self.now = BASE

    def add(self, peer, kind="turn", *, applied=False, off=False, queued=False):
        from benchmark_lifetime import source
        self.store.version += 1
        self.now += 60
        text, raw = source(self.store.version, 0)
        m = json.loads(raw)
        m["peer"] = peer
        target = TARGET if peer == 1 else -TARGET
        m["sensors"][1] = .5 + target[0]
        m["sensors"][3] = .5 + target[1]
        if applied:
            m["expected"] = (MIX*target).tolist()
            m["v2"]["gain"] = MIX
            m["v22"] = dict(shift=0.,net=0.,change=0.,before=.5,other=1,goal=0,move="")
            m["sleep24"] = dict(weight=MIX,reference=[0.,0.])
        if off:
            m["v2"] = {"off": True}
        if queued:
            m.update(channel="qq", channelProof="%064x"%self.store.version,
                     receivedAt=self.now-120.)
        # cycles is intentionally true even before a recorded wake.
        row = self.db.execute("insert into events(peer,kind,ts,utterance,meta,cycles) "
                              "values(?,?,?,?,?,1)", (peer,kind,self.now,text,json.dumps(m)))
        return row.lastrowid

    def history(self, n=8):
        for _ in range(n):
            for k in range(4):
                self.add(1)
                if k == 1:
                    self.add(2)
                    self.add(2)
            # Extra pairs, never across a peer change.
            self.add(1)
            self.add(2, "sleep")
            self.add(2, "wake")
            self.now += 86400 - 9*60
        self.db.commit()

    def show(self, peer=1):
        self.db.execute("update active set peer=?", (peer,))
        self.store.version += 1
        return self.growth.summary(self.memory, self.store, peer)["consolidation"]

    def test_shared_wake_separate_forecasts_and_true_pre_sleep_control(self):
        self.history()
        a = self.show()
        self.assertEqual((a["cycles"],a["pairs"],a["days"]), (8,24,8))
        self.assertTrue(a["active"])
        b = self.show(2)
        self.assertFalse(b["active"])
        self.assertEqual((b["cycles"],b["pairs"]), (8,8))
        np.testing.assert_allclose(b["fast"], -TARGET)
        self.assertEqual(self.show(), a)
        self.add(1, applied=True)
        self.add(1)
        self.add(1, "sleep")
        self.add(1, "wake")
        r = self.show()
        np.testing.assert_allclose(r["fast"],TARGET)
        self.assertAlmostEqual(r["baselineMse"],float(np.square(TARGET).mean()))
        self.assertEqual(r["pairs"],25)

    def test_restore_with_wake_at_cutoff_and_event_retraction(self):
        import growth_state
        self.history()
        original = self.show()
        self.assertGreater(self.growth.view.cursor, self.memory.index.last_id)
        with self.db:
            self.assertTrue(growth_state.write(self.db, self.growth.view, self.growth.key))
        def reload():
            self.growth.clear()
            self.memory.clear()
            return self.show()
        self.assertEqual(reload(),original)
        self.assertEqual(self.growth.view.saved,24)
        self.db.execute("update events set kind='feed' where id=?", (original["lastWake"],))
        self.assertEqual(reload()["pending"],3)
        self.assertEqual(self.growth.view.saved,0)
        self.db.execute("update events set kind='wake' where id=?", (original["lastWake"],))
        self.assertEqual(reload(),original)
        self.db.execute("update events set excluded=1 where id=?", (original["lastWake"]-3,))
        self.assertFalse(reload()["active"])
        self.assertEqual(self.growth.view.saved,0)
        self.db.execute("update events set excluded=0")
        self.assertEqual(reload(),original)
        self.assertEqual(self.growth.view.saved,24)
        self.store.person.adapter.controls={"1":[False,original["lastWake"]]}
        self.assertEqual(reload(),Consolidation().report())

    def test_pause_marker_queued_message_and_no_invented_wake(self):
        self.add(1)
        self.add(1,queued=True)
        self.add(1,off=True)
        self.add(1)
        self.add(1)
        first = self.show()
        self.assertEqual((first["pairs"],first["pending"],first["cycles"]),(1,1,0))
        self.assertEqual(self.growth.view.out_of_order,1)
        self.add(1,"sleep")
        self.assertEqual(self.show(),first)
        self.add(1,"wake")
        second = self.show()
        self.assertEqual((second["pairs"],second["pending"],second["cycles"]),(1,0,1))
        self.assertEqual(self.show(),second)


def _sequence(seed, task):
    """An observation-only simulation; never force a real desktop action."""
    from experience_net import ExperienceNet
    from plasticity import Heads, design

    rng = np.random.default_rng(seed)
    h, n, s = Heads(), ExperienceNet(), Consolidation()
    direction = rng.uniform(.02, .065, 2)*rng.choice([-1,1], 2)
    recent = deque(maxlen=24)
    rows = []
    for day in range(80):
        for j in range(3):
            # Same features, base, jitter and outcomes for the paired comparisons.
            base = rng.uniform(-.025, .025, 2)
            x = design(rng.random(12), base, rng.uniform(-.25, .25, 16),
                       rng.integers(-20000, 20001, 24))
            old = h.read(x)
            awake = n.read(x, old)
            trial = s.read(awake)
            if (trial.shift,trial.recent) != (awake.shift,awake.recent):
                raise AssertionError("non-predictive route changed")
            mean = np.mean(recent,axis=0) if recent else ZERO
            error = rng.standard_normal(2)
            if task == "noise":
                target = .045*error
            else:
                polarity = -1 if "reverse" in task and day >= 40 else 1
                factor = .2 + 1.6*day/79 if task == "balanced-drift" else 1.
                target = polarity*factor*direction + .006*error
            losses = [float(np.square(target-pred).mean())
                      for pred in (ZERO,mean,awake.delta,trial.delta)]
            rows.append([*losses,float(trial is not awake)])
            # Zero/one are relabelable motor slots; the sleep layer sees neither.
            k = 0 if task.startswith("single") else (day+j)%2
            put(s, day, target, awake.delta)
            n.learn(x, base, base+target, k, day, old)
            h.learn(x, base, base+target, k, day)
            recent.append(target)
        s.wake(s.cursor+1)
        if day == 39:
            resumed = roundtrip(s)
            if s.dump() != resumed.dump():
                raise AssertionError("failed to restore before branch")
            s = resumed
    return np.array(rows)


def experiment(split):
    """2401: same streams for all comparisons, score every prediction before learning."""
    seeds = range(240101, 240105) if split == "dev" else range(240201, 240225)
    report = dict(split=split, seeds=list(seeds), synthetic=True, mix=MIX, windows={})
    resample = np.random.default_rng(240100).integers(len(seeds),size=(10000,len(seeds)))
    for task in ("single", "balanced", "balanced-drift", "single-reverse", "balanced-reverse", "noise"):
        outputs = np.stack([_sequence(seed, task) for seed in seeds])
        stages = {"all":slice(None)}
        if "reverse" in task:
            stages.update(first=slice(120,121), first24=slice(120,144),
                          last60=slice(180,240))
        for label, span in stages.items():
            m = outputs[:,span,:]
            total = m.shape[0]*m.shape[1]
            baseline, moving, awake, candidate, rate = m.mean(axis=(0,1))
            gains = m[:,:,2].mean(axis=1)-m[:,:,3].mean(axis=1)
            runs = m[:,:,2:4].mean(axis=1)[resample].mean(axis=1)
            interval = np.percentile(100.*(1.-runs[:,1]/runs[:,0]),[2.5,97.5])
            report["windows"][task+"."+label] = dict(
                points=total, used=round(float(rate)*total), wins=int(sum(gains>0.)),
                losses=int(sum(gains<0.)), base=round(float(baseline),10),
                recent24=round(float(moving),10), reference=round(float(awake),10),
                candidate=round(float(candidate),10),
                pairedSeedCI95Pct=interval.round(4).tolist(),
                improvementPct=round(float(1.-candidate/awake)*100.,4))
    w = report["windows"]
    report["checks"] = dict(
        stationary=w["single.all"]["improvementPct"] >= 15.,
        drift=(w["balanced-drift.all"]["improvementPct"] >= 5. and
               w["balanced-drift.all"]["pairedSeedCI95Pct"][0] > 0.),
        noMajorRegression=all(v["improvementPct"] >= -2.
                              for k,v in w.items() if not k.endswith(".first")),
        recovered=w["single-reverse.last60"]["improvementPct"] > 5.,
        noise=w["noise.all"]["used"] < .01*w["noise.all"]["points"])
    return report


if __name__ == "__main__":
    if sys.argv[1:] in (["--experiment","dev"],["--experiment","holdout"]):
        print(json.dumps(experiment(sys.argv[2]), allow_nan=False))
    else:
        unittest.main()
