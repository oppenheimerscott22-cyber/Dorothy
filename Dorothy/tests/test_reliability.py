"""V4L calibration checks. Only synthetic, chronologically confirmed inputs."""
import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
from resonance import Resonance
from reliability import ReliableResonance


S = [.5] * 12
Q = '窗边的松树。'
R = '看到了。'
CENTER = np.array([0., 0., .5, .5, .5, 0.])


def deliver(model, at, peer='a', post=(.25, .75), sensors=S, text=Q, reply=R):
    return model.observe(peer, text, sensors, at, post, reply)


def restore(model):
    return ReliableResonance.load(json.loads(json.dumps(model.dump(), allow_nan=False)))


class ReliabilityTest(unittest.TestCase):
    def test_cold_gate_and_measured_warmup(self):
        m = ReliableResonance.load(None)
        self.assertEqual(m.summary('a'), {})
        self.assertEqual(restore(m).dump(), m.dump())
        a = deliver(m, 0)
        self.assertIsNone(a['observed'])
        self.assertEqual(a['expected'], [0.] * 6)
        self.assertEqual(a['coldWeight'], [1.] * 6)
        b = deliver(m, 2)
        self.assertEqual(b['expected'], CENTER.tolist())
        self.assertEqual(b['personalWeight'], [0.] * 6)
        self.assertEqual(b['features'], [0.] * 18)
        self.assertEqual(b['error'], b['observed'])
        self.assertEqual(b['confidence'], 0.)
        c = deliver(m, 3)
        self.assertGreater(c['personalWeight'][0], 0.)
        np.testing.assert_allclose(c['error'], c['observed'] - CENTER)

    def test_legacy_keeps_outstanding_prediction_and_does_not_fabricate_errors(self):
        old = Resonance()
        for j in range(16):
            deliver(old, j, peer=str(j % 2))
        m = ReliableResonance.load(old.dump())
        self.assertEqual((m.turns, m.at), (16, 15.))
        self.assertEqual(m.dump()['resolved'], 0)
        self.assertEqual(m.dump()['local'], {})
        for key in ('0', '1'):
            for field, value in old.summary(key).items():
                self.assertEqual(m.summary(key)[field], value)
        actual = deliver(m, 21, peer='0')
        previous = old.summary('0')
        np.testing.assert_allclose(actual['error'], np.subtract(actual['observed'], previous['expected']))
        self.assertEqual(m.dump()['resolved'], 1)
        self.assertEqual(m.dump()['local']['0']['history'], [])
        self.assertEqual(m.summary('1')['expected'], old.summary('1')['expected'])
        self.assertEqual(restore(m).dump(), m.dump())
        for j in range(22, 37):
            deliver(m, j, peer=str(j % 2))
        self.assertEqual(restore(m).dump(), m.dump())

    def test_no_post_lookahead_and_no_preview_mutation(self):
        first = ReliableResonance()
        for j in range(16):
            deliver(first, j)
        branch = restore(first)
        snapshot = first.dump()
        expected = first.preview('a', Q, S, 20)
        self.assertEqual(first.preview('a', Q, S, 20), expected)
        self.assertEqual(first.dump(), snapshot)
        self.assertEqual(deliver(first, 20, post=(.75, .25)), expected)
        self.assertEqual(deliver(branch, 20, post=(.25, .75), reply='长' * 1000), expected)
        a = deliver(first, 21)
        b = deliver(branch, 21)
        self.assertNotEqual(a['error'], b['error'])
        np.testing.assert_allclose(a['error'], np.subtract(a['observed'], expected['expected']))
        self.assertLess(a['personalWeight'][0], b['personalWeight'][0])

    def test_retreat_then_recover(self):
        m = ReliableResonance()
        rows = []
        for j in range(40):
            rows.append(deliver(m, 30 * j, post=(.25, .75) if j < 18 else (.75, .25)))
        first, shock, late = rows[18], rows[19], rows[-1]
        for k in (0, 1):
            self.assertGreater(first['personalWeight'][k], .8)
            self.assertLess(shock['personalWeight'][k], .5)
            self.assertGreater(shock['sigma'][k], first['sigma'][k])
            self.assertGreater(late['personalWeight'][k], .8)
            self.assertLess(late['expected'][k] * first['expected'][k], -.03)
        self.assertGreater(rows[24]['specialistWeight'][0], .6)

    def test_new_source_never_inherits_the_pool(self):
        m = ReliableResonance()
        for j in range(20):
            deliver(m, 30 * j)
        self.assertEqual(m.dump()['resolved'], 19)
        self.assertEqual(m.preview('b', Q, S, 601.), ReliableResonance().preview('b', Q, S, 601.))
        a = m.summary('a')
        for j in range(30):
            deliver(m, 610 + j, peer='b', post=(.8, .2))
        self.assertEqual(a, m.summary('a'))
        self.assertEqual(a, restore(m).summary('a'))

    def test_no_names_words_or_sketches_cross_contacts(self):
        one, two = ReliableResonance(), ReliableResonance()
        for i in range(15):
            # Alter only the OTHER contact's name, unrelated sensors, response and
            # fullwidth presentation. All six measured values stay identical.
            deliver(one, 3 * i, peer='z', text='a', reply=R * 4)
            deliver(two, 3 * i, peer='another', text='Ａ', reply=R,
                    sensors=[.1] + S[1:])
            a = deliver(one, 3 * i + 1)
            b = deliver(two, 3 * i + 1)
            self.assertEqual(a, b)
        self.assertEqual(one.dump()['local']['a'], two.dump()['local']['a'])
        self.assertNotIn(Q, json.dumps(one.dump(), ensure_ascii=False))
        self.assertNotIn(R, json.dumps(one.dump(), ensure_ascii=False))

    def test_context_is_local_even_within_one_peer(self):
        m = ReliableResonance()
        for j in range(25):
            a = deliver(m, j)
        self.assertGreater(a['confidence'], .4)
        b = m.preview('a', Q, [.95] * 12, 25)
        self.assertLess(b['confidence'], 1.e-12)
        self.assertGreater(b['sigma'][0], a['sigma'][0])

    def test_exact_underlying_v4j_and_permutation(self):
        old, one, two = Resonance(), ReliableResonance(), ReliableResonance()
        labels = {'a': '朋友', 'b': '母亲', 'x': '陌生人'}
        rng = np.random.default_rng(444)
        for i in range(75):
            peer = 'aabxb'[i % 5]
            post = rng.random(2)
            text = Q * (i % 5 + 1)
            inputs = (post, S, text)
            a = deliver(one, i, peer, *inputs)
            b = deliver(two, i, labels[peer], *inputs)
            ref = deliver(old, i, peer, *inputs)
            self.assertEqual(a, b)
            self.assertEqual(a, one.summary(peer))
            self.assertEqual(a['originalExpected'], ref['expected'])
            for field in ('observed', 'recent', 'long', 'count', 'contacts', 'recentWeight'):
                self.assertEqual(a[field], ref[field])
        self.assertEqual(old.dump(), one.dump()['base'])

    def test_weights_reconstruct_mixture_and_snapshots(self):
        m = ReliableResonance()
        rng = np.random.default_rng(4321)
        for j in range(62):
            s = np.clip(np.array(S) + rng.normal(0., .02, 12), 0., 1.)
            a = deliver(m, j, sensors=s, post=rng.random(2), text=Q * (j % 7 + 1))
            w = np.array([a[k + 'Weight'] for k in ('personal', 'shared', 'neutral', 'cold')])
            self.assertTrue(np.all((w >= 0.) & (w <= 1. + 1.e-14)))
            np.testing.assert_allclose(w.sum(0), 1., atol=1.e-13)
            shared = m.dump()['local']['a']['shared'] or CENTER
            implied = w[0] * a['personalExpected'] + w[1] * shared + w[2] * CENTER
            np.testing.assert_allclose(implied, a['expected'], atol=1.e-13)
            self.assertTrue(all(0. <= v <= 1. for v in a['sigma']))
            self.assertTrue(all(abs(x) <= 1. for x in a['features']))
            if j % 8 == 0:
                copy = restore(m)
                self.assertEqual(copy.summary('a'), a)
                self.assertEqual(copy.dump(), m.dump())
        self.assertEqual(len(m.dump()['local']['a']['history']), 48)
        self.assertEqual(restore(m).summary('a'), a)

    def test_bad_receipts_atomic_no_alias(self):
        m = ReliableResonance()
        x = list(S)
        for j in range(15):
            a = deliver(m, j, sensors=x)
        before = m.dump()
        a['personalWeight'][0] = 9.
        x[0] = .8
        exported = m.dump()
        exported['local']['a']['history'][0][0] = .3
        self.assertEqual(m.dump(), before)
        for kw in (dict(reply=''), dict(post=[1., -1.]), dict(post=[1., True]),
                   dict(sensors=[1.]), dict(text=''), dict(peer='')):
            with self.assertRaises(ValueError):
                deliver(m, 20, **kw)
            self.assertEqual(m.dump(), before)
        with self.assertRaises(ValueError):
            deliver(m, 6)
        self.assertEqual(m.dump(), before)

    def test_corrupt_calibration(self):
        m = ReliableResonance()
        for j in range(12):
            deliver(m, j)
        for key, value in [('version', 9), ('resolved', True), ('resolved', 5),
                           ('local', {}), ('base', None), ('total', [float('inf')] * 6)]:
            d = m.dump()
            d[key] = value
            with self.assertRaises(ValueError):
                ReliableResonance.load(d)
        for key, value in [('origin', 7), ('sensor', S[:-1]), ('error', [.123] * 6),
                           ('shared', None), ('history', [])]:
            d = m.dump()
            d['local']['a'][key] = value
            with self.assertRaises(ValueError):
                ReliableResonance.load(d)
        for pos, wrong in [(-2, .2), (-1, .5), (0, -1.), (2, float('nan'))]:
            d = m.dump()
            d['local']['a']['history'][-1][pos] = wrong
            with self.assertRaises(ValueError):
                ReliableResonance.load(d)


if __name__ == '__main__':
    unittest.main()
