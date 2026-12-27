"""Personal plasticity invariants: no credential, real profile or service."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest import TestCase

import numpy as np
sys.path.append(str(Path(__file__).resolve().parents[1]/"Dorothy"/"engine"))
import atlas
from test_atlas import fixture
import personal_growth as g
import growth_state
import plasticity as p


def stimuli(sign=1.):
    code = p.encode_hidden([sign]*24)
    return p.design([.5]*12, [0., 0.], [0.]*16, code)


def teach(heads, n=64, *, swap=False, reverse=False, start=0, one=False, same_day=False, mode=0):
    for j in range(start, start+n):
        left = 1. if j % 2 == 0 else -1.
        x = stimuli(left)
        # Only the observation changes, never the individual's name or instructions.
        outcome = np.array([.08, -.045]) * left * (-1 if reverse else 1)
        k = (j//2 if mode == 1 else j) % 2
        heads.learn(x, [0., 0.], outcome, 0 if one else k ^ int(swap), 1 if same_day else j//4)
    return heads


class PredictiveHeads(TestCase):
    def test_cold_is_a_bitwise_noop(self):
        h = p.Heads()
        for x in (stimuli(1.), stimuli(-1.)):
            r = h.read(x)
            self.assertEqual(r.strength, 0.)
            self.assertFalse(r.delta.any())
            self.assertEqual(r.shift, 0.)
            self.assertEqual(p.with_lag(.12345, r.shift), .12345)
        self.assertEqual(h.weights.size+h.skip.size+h.hidden.size, p.COEFFICIENTS)
        self.assertEqual(h.means.size, p.CENTROIDS)
        self.assertEqual(h.count, 0)

    def test_neural_channel_alone_can_learn(self):
        h = teach(p.Heads())
        a, b = h.read(stimuli(1.)), h.read(stimuli(-1.))
        self.assertGreater(a.delta[0], .04)
        self.assertLess(b.delta[0], -.04)
        self.assertGreater(np.linalg.norm(h.weights[:, -24:]), .01)
        np.testing.assert_array_equal(h.weights[:, 1:-24], 0.)
        self.assertGreater(a.shift*b.shift*-1., .01)

    def test_same_signals_replay_exact(self):
        a, b = teach(p.Heads()), teach(p.Heads())
        np.testing.assert_array_equal(a.weights, b.weights)
        self.assertEqual(a.report(), b.report())
        self.assertEqual(a.read(stimuli()).shift, b.read(stimuli()).shift)

    def test_support_and_time_gates(self):
        for h in (teach(p.Heads(), 10), teach(p.Heads(), one=True),
                  teach(p.Heads(), same_day=True)):
            self.assertGreater(np.linalg.norm(h.weights), 0.)
            self.assertEqual(h.read(stimuli()).strength, 0.)
            self.assertEqual(h.read(stimuli()).shift, 0.)

    def test_no_outcome_no_personality(self):
        h = p.Heads()
        for i in range(260):
            h.learn(stimuli(), [.03, -.02], [.03, -.02], int(i%7 == 0), i//4)
        self.assertEqual(h.report()["norm"], 0.)
        self.assertEqual(h.read(stimuli()).shift, 0.)
        self.assertFalse(h.read(stimuli()).delta.any())

    def test_no_preferred_motor_when_slot_names_swapped(self):
        a, b = teach(p.Heads()), teach(p.Heads(), swap=True)
        for x in (stimuli(), stimuli(-1.)):
            ra, rb = a.read(x), b.read(x)
            np.testing.assert_array_equal(ra.delta, rb.delta)
            self.assertNotEqual(ra.shift, 0.)
            self.assertAlmostEqual(ra.shift, -rb.shift, places=14)
            self.assertAlmostEqual(p.with_lag(.23, ra.shift)+p.with_lag(.77, rb.shift), 1., places=14)

    def test_no_preferred_body_axis(self):
        a = teach(p.Heads()).read(stimuli())
        b = teach(p.Heads(), reverse=True).read(stimuli())
        np.testing.assert_allclose(a.delta, -b.delta, rtol=0, atol=1e-15)
        self.assertAlmostEqual(a.shift, b.shift, places=14)

    def test_reverses_without_forgetting_stationary_control(self):
        h = teach(p.Heads(), 128)
        old = h.read(stimuli())
        twin = teach(p.Heads(), 128)
        teach(h, 112, start=128, reverse=True, swap=True)
        teach(twin, 112, start=128)
        self.assertLess(h.read(stimuli()).delta[0], 0.)
        self.assertGreater(twin.read(stimuli()).delta[0], 0.)
        self.assertLess(h.read(stimuli()).shift*old.shift, 0.)
        self.assertGreater(twin.read(stimuli()).shift*old.shift, 0.)

    def test_zero_advantage_stays_shadow(self):
        h = p.Heads()
        for i in range(200):
            h.learn(stimuli(), [0., 0.], np.array([.04, -.05])*(-1)**i, i%2, i//4)
        self.assertEqual(h.read(stimuli()).strength, 0.)
        self.assertTrue(np.isfinite(h.weights).all())

    def test_error_scored_before_training(self):
        h = p.Heads()
        h.learn(stimuli(), [0., 0.], [.1, 0.], 0, 0)
        np.testing.assert_allclose(h.loss, [.005]*7, rtol=0, atol=1e-15)
        self.assertGreater(h.report()["norm"], 0.)
        h.learn(stimuli(), [0., 0.], [.1, 0.], 1, 1)
        self.assertTrue((h.loss[1:]<h.loss[0]).all())

    def test_invalid_measurements_rejected_before_fit(self):
        h = p.Heads()
        for m in ([None, 0.], [float('nan'), 0.], [0.], [0., 1.001]):
            with self.assertRaises(ValueError):
                h.learn(stimuli(), [0., 0.], m, 0, 0)
        with self.assertRaises(ValueError):
            h.learn(stimuli(), [0., 0.], [0., 0.], True, 0)
        self.assertEqual(h.count, 0)
        self.assertFalse(h.gram.any())
        with self.assertRaises(ValueError):
            p.encode_hidden([np.inf]*24)
        for a in (0., 1.):
            self.assertEqual(p.with_lag(a, .7), a)
        with self.assertRaises(ValueError):
            p.with_lag(.42, 1.1)

    def test_pure_inspection(self):
        h = teach(p.Heads())
        old = h.report()
        for _ in range(30):
            h.read(stimuli())
        self.assertEqual(old, h.report())

    def test_fractional_gate_has_plain_json_scalars(self):
        h = teach(p.Heads())
        h.loss.fill(.65)
        h.loss[0] = 1.
        out = h.read(stimuli())
        self.assertTrue(0. < out.strength < 1.)
        for value in (out.strength, out.recent, out.shift):
            self.assertIs(type(value), float)
        json.dumps(h.report(),allow_nan=False)

    def test_surprise_resets_only_short_bank(self):
        h = teach(p.Heads(), n=64)
        long = h.gram[1].copy()
        teach(h, 3, reverse=True, start=64)
        self.assertEqual(h.breaks, 1)
        self.assertEqual(h.segment, 1)
        self.assertEqual(h.count, 67)
        self.assertLess(h.gram[0,0,0], 2.)
        self.assertEqual(h.gram[1,0,0],long[0,0]+3)
        self.assertEqual(h.read(stimuli()).strength, 0.)

    def test_unrelated_motor_does_not_inherit_forward_skill(self):
        h = teach(p.Heads(), n=288, mode=1)
        self.assertGreater(h.read(stimuli()).strength, .5)
        self.assertEqual(h.read(stimuli()).shift, 0.)


class PairSelection(TestCase):
    def setUp(self):
        db = self.db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        fixture(db)
        db.execute("create table contacts (id integer primary key)")
        db.execute("insert into contacts values(1)")
        self.memory = atlas.Atlas()
        self.store = SimpleNamespace(db=db, version=0, active=True, uid="a",
                       person=SimpleNamespace(adapter=SimpleNamespace(controls={})))
        self.g = g.Growth()
        self.now = 1712361600.

    def add(self, text=None, *, days=.25, peer=1, kind="turn", **fields):
        i = self.store.version+1
        if text is None:
            text = "在"+chr(0x5c71+i)+"园看见了柳树和水杉。"
        sensor = [.5]*12
        sensor[1] += .03*(-1)**i
        meta = dict(peer=peer, creditKind="local", obligation=False, sensors=sensor,
                    chosen=i%2, prob=[.5, .5], post=[.5, .5], expected=[0., 0.])
        meta.update(fields)
        self.now += days*86400
        self.db.execute("insert into events(id,ts,utterance,meta,peer,kind) values(?,?,?,?,?,?)",
                        (i,self.now,text,json.dumps(meta),peer,kind))
        self.store.version += 1
        self.db.execute("update active set peer=peer")
        return i

    def report(self):
        return self.g.summary(self.memory,self.store,1)

    def test_legacy_admission_and_repeat_reads(self):
        for _ in range(20):
            self.add()
            self.report()
        a = self.report()
        self.assertEqual((a["pairs"],a["legacy"],a["compared"]),(19,19,0))
        self.assertEqual(a,self.report())
        self.assertFalse(self.g.view.heads.weights[:,-24:].any())
        self.memory.clear()
        self.assertEqual(a,self.report())

    def test_no_training_from_forced_or_unconfirmed_alternatives(self):
        for meta in (dict(creditKind="single"),dict(creditKind="same"),dict(creditKind="fixed",obligation=True),
                     dict(creditKind="pair",verifiedPair=False),dict(v2={"off":True}),dict(v2={"skip":True})):
            self.add()
            self.add(**meta)
        self.assertEqual(self.report()["pairs"],0)
        self.add(creditKind="pair",verifiedPair=True)
        self.add()
        self.assertEqual(self.report()["pairs"],1)

    def test_care_peer_and_long_gap_break_the_chain(self):
        self.add()
        for kind in ("wake","sleep","feed"):
            self.add(kind=kind)
            self.add()
        self.add(peer=2)
        self.add()
        self.add(days=8)
        self.assertEqual(self.report()["pairs"],0)
        self.add()
        self.assertEqual(self.report()["pairs"],1)

    def test_no_cross_channel_replay_or_unproved_dm(self):
        proof=hashlib.sha256(b"stub").hexdigest()
        self.add()
        self.add(channel="qq",channelProof=proof)
        self.add(channel="dy",channelProof="1"*64)
        self.add(channel="dy",channelProof=proof)
        self.add()
        self.add(channel="qq")
        self.add()
        self.add(channel="public",channelProof="b"*64)
        self.add()
        self.assertEqual(self.report()["pairs"],2)

    def test_retraction_rebuild_no_bridge(self):
        self.add(); self.add(); self.add()
        before=self.report()
        self.assertEqual(before["pairs"],2)
        self.db.execute("update events set excluded=1 where id=2")
        self.assertEqual(self.report()["pairs"],0)
        self.assertEqual(self.report()["norm"],0.)
        self.db.execute("update events set excluded=0 where id=2")
        self.assertEqual(before,self.report())

    def test_revision_breaks_already_assimilated_pair(self):
        self.add("我刚在湖畔看到了一只纸鸢。")
        self.add("窗台上的花开了。")
        self.assertEqual(self.report()["pairs"],1)
        self.add("更正 #1：当时看见的是灰雁。",atlasRevises=1)
        self.assertEqual(self.report()["pairs"],0)

    def test_conflict_and_midstream_template_rebuild(self):
        self.add("我的代号是蓝鲸")
        self.add("在河堤旁听见了风。")
        self.assertEqual(self.report()["pairs"],1)
        self.add("我的代号是云雀")
        self.assertEqual(self.report()["pairs"],0)
        self.add("今日观测落叶，天气状况阴天，河畔出现白鹭。")
        self.add("今日观测柳条，天气状况晴天，河畔出现山鹰。")
        self.assertEqual(self.report()["pairs"],1)
        self.add("今日观测流星，天气状况多云，河畔出现水鸟。")
        self.assertEqual(self.report()["pairs"],0)

    def test_quality_holds_do_not_become_samples(self):
        for bad in ("嗯","快点开头像看主页领取福利","我的密码是 abc123","回忆：云朵",
                    "你替我自动发布作品","听说河滩边的白鹭飞走了","哈哈哈哈哈哈哈哈哈哈哈哈哈哈"):
            self.add()
            self.add(bad)
        self.assertEqual(self.report()["pairs"],0)

    def test_no_derived_history_write_and_no_pin_reward(self):
        self.add()
        self.add()
        changes=self.db.total_changes
        a=self.report()
        self.assertEqual(self.db.total_changes,changes)
        self.db.execute("update events set pinned=1 where id=1")
        self.assertEqual(a,self.report())

    def test_repeated_numbers_cannot_manufacture_growth(self):
        for i in range(80):
            self.add(f"今天来过老地方第{i}次。")
        self.assertEqual(self.report()["pairs"],0)

    def test_daily_limit_and_restart_boundary(self):
        for _ in range(50):
            self.add(days=0.)
        self.assertEqual(self.report()["pairs"],g.MAX_PER_DAY)
        self.store.person.adapter.controls["1"]=[False,50]
        self.assertEqual(self.report()["pairs"],0)
        self.add();self.add()
        self.assertEqual(self.report()["pairs"],1)

    def test_bad_replay_and_option_records_rejected(self):
        for v in ({"skip":1},{"off":False},{"h":[]},None,{},{"off":True,"n":0}):
            self.assertFalse(g.valid_audit(v))
        for v in ({"0":[False,0]},{"1":[0,1]},{"1":[True,-1]},[]):
            with self.assertRaises(ValueError):
                g.controls(v)

    def test_no_future_feedback_on_latest_event(self):
        self.add()
        self.assertEqual(self.report()["pairs"],0)
        self.add()
        self.assertEqual(self.report()["pairs"],1)
        self.assertEqual(self.report()["latest"],[1,2])

    def checkpoint(self):
        for _ in range(28):
            self.add()
        r=self.report()
        with self.db:
            self.assertTrue(growth_state.write(self.db,self.g.view,self.g.key))
        self.g.clear()
        return r

    def test_numeric_checkpoint_cold_resume_and_next_updates(self):
        base=self.checkpoint()
        self.assertEqual(self.report(),base)
        self.assertEqual(self.g.view.saved,27)
        self.add()
        a=self.report()
        self.assertEqual(a["pairs"],28)
        self.assertEqual(self.g.view.saved,27)
        self.db.execute("delete from v2_weights")
        self.g.clear()
        self.assertEqual(self.report(),a)
        self.assertEqual(self.g.view.saved,0)

    def test_snapshot_mismatch_never_accepted(self):
        base=self.checkpoint()
        self.db.execute("update v2_weights set body=x'00010203'")
        writes=self.db.total_changes
        self.assertEqual(self.report(),base)
        self.assertEqual(self.g.view.saved,0)
        self.assertEqual(self.db.total_changes,writes)

    def test_external_exclusion_invalidates_prefix(self):
        self.checkpoint()
        self.db.execute("update events set excluded=1 where id=14")
        self.assertEqual(self.report()["pairs"],25)
        self.assertEqual(self.g.view.saved,0)

    def test_archive_identity_not_transferable(self):
        before=self.checkpoint()
        self.store.uid="another"
        self.assertEqual(self.report(),before)
        self.assertEqual(self.g.view.saved,0)

    def test_correction_after_checkpoint_breaks_older_weights(self):
        self.checkpoint()
        self.add("更正 #5：我那天在图书馆。",atlasRevises=5)
        self.assertEqual(self.report()["pairs"],25)
        self.assertEqual(self.g.view.saved,0)

    def test_rollback_leaves_no_checkpoint(self):
        for _ in range(30):
            self.add()
        self.db.commit()
        self.report()
        with self.assertRaises(ValueError):
            growth_state.write(self.db,self.g.view,self.g.key)
        self.db.execute("begin")
        self.assertTrue(growth_state.write(self.db,self.g.view,self.g.key))
        self.db.rollback()
        self.assertFalse(growth_state.exists(self.db))

    def test_checkpoint_ends_at_skipped_turn(self):
        for _ in range(20):
            self.add()
        self.add(creditKind="same")
        self.report()
        with self.db:
            self.assertTrue(growth_state.write(self.db,self.g.view,self.g.key))
        self.g.clear()
        self.add()
        self.assertEqual(self.report()["pairs"],19)
        self.assertEqual(self.g.view.saved,19)

    def test_hidden_checkpoints_preserve_summation_order(self):
        for i in range(46):
            self.add(v2=dict(h=[(i*1371+k*701)%30000-15000 for k in range(24)],
                         base=[.002,.003],n=i,gain=.3,recent=.5,shift=0.,
                         without=.5,other=1,beforeLag=.5,preChoice=1))
        before=self.report()
        initial=self.g.view.heads
        with self.db:
            self.assertTrue(growth_state.write(self.db,self.g.view,self.g.key))
        self.g.clear()
        self.assertEqual(before,self.report())
        after=self.g.view.heads
        for k in growth_state.ARRAYS:
            np.testing.assert_array_equal(getattr(initial,k),getattr(after,k))
            self.assertEqual(getattr(initial,k).strides,getattr(after,k).strides)
        np.testing.assert_array_equal(initial.read(stimuli()).delta,after.read(stimuli()).delta)
