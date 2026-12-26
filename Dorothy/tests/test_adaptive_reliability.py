"""Application-side J/L/L2 contract. Only generated events and in-memory snapshots."""
from pathlib import Path
import json
import math
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
from adaptive_reliability import AdaptiveResonance, EXPERTS
from body import Body
from reliability import ReliableResonance
from resonance import CHANNELS, DIM, Resonance


S = [.5] * 12
Q = '窗外的路。'
R = '看见了。'


def receive(m, t, peer='k', post=(.25, .75), sensors=S, text=Q, reply=R):
    return m.observe(peer, text, sensors, t, post, reply)


def saved(m):
    return json.loads(json.dumps(m.dump(), ensure_ascii=False, allow_nan=False))


def restore(m):
    return AdaptiveResonance.load(saved(m))


class AdaptiveContract(unittest.TestCase):
    def test_separate_individuals_and_unseen_source_are_blank(self):
        a, b = AdaptiveResonance(), AdaptiveResonance.load(None)
        self.assertEqual(a.dump(), b.dump())
        self.assertEqual((DIM, len(CHANNELS), len(EXPERTS)), (18, 6, 6))
        cold = b.preview('k', Q, S, 600)
        self.assertEqual(cold['expected'], [0.] * 6)
        self.assertEqual(cold['features'], [0.] * 18)
        self.assertEqual(cold['confidence'], 0.)
        self.assertIsNone(cold['observed'])
        for i in range(20):
            receive(a, i)
        self.assertEqual(a.preview('never', Q, S, 600), cold)
        self.assertEqual(b.summary('k'), {})
        self.assertEqual(b.turns, 0)
        self.assertEqual(receive(b, 600), cold)
        self.assertEqual(a.turns, 20)
        self.assertGreater(a.summary('k')['confidence'], 0.)

    def test_preview_and_confirmation_never_read_current_action(self):
        m = AdaptiveResonance()
        for i in range(14):
            receive(m, i)
        twin = restore(m)
        ledger = saved(m)
        prior = m.preview('k', Q, S, 14)
        self.assertEqual(prior, m.preview('k', Q, S, 14))
        self.assertEqual(ledger, m.dump())
        self.assertEqual(prior, receive(m, 14, post=(.25, .75), reply='短'))
        self.assertEqual(prior, receive(twin, 14, post=(.85, .75), reply='长' * 300))
        # Only the next return settles the old prediction. Its load, text,
        # elapsed time, adjacency and volume have the same measured value.
        x, y = m.preview('k', Q, S, 24), twin.preview('k', Q, S, 24)
        self.assertNotEqual(x['observed'][0], y['observed'][0])
        self.assertEqual(x['observed'][1:], y['observed'][1:])
        w, v = np.asarray(x['expertWeights']), np.asarray(y['expertWeights'])
        np.testing.assert_array_equal(w[:, 1:], v[:, 1:])
        self.assertGreater(np.max(abs(w[:, 0] - v[:, 0])), 1.e-5)
        for result in (x, y):
            np.testing.assert_array_equal(result['error'], np.subtract(result['observed'], prior['expected']))

    def test_independent_per_channel_prequential_weights_and_cap(self):
        # Recompute every weight from previously observed targets and the
        # forecasts actually issued. No production calibration helpers.
        m, j, l = AdaptiveResonance(), Resonance(), ReliableResonance()
        trace = []
        pending = None
        for i in range(56):
            sensors = [.5 + .07 * math.sin(i + k) for k in range(12)]
            args = ('a', Q * (1 + i % 5), sensors, float(i * i), [.2 + (i % 9) * .06, .7], R)
            a, j0, l0 = (layer.observe(*args) for layer in (m, j, l))
            self.assertEqual(a['originalExpected'], j0['expected'])
            self.assertEqual(a['calibratedExpected'], l0['expected'])
            self.assertEqual(a['observed'], j0['observed'])
            self.assertEqual(a['observed'], l0['observed'])
            lag = np.asarray(a['observed'] or [0.] * 6)
            if pending is not None:
                previous_sensor, previous_lag, alternatives = pending
                trace.append((previous_sensor, previous_lag, lag, (alternatives - lag) ** 2))
            keep = trace[-48:]
            paths = np.zeros((6, 6))
            paths[0], paths[1] = j0['expected'], l0['expected']
            coef = np.zeros_like(paths)
            coef[0] = 1.
            if keep:
                x, last, target, _ = [np.array(z) for z in zip(*keep)]
                age = np.arange(len(keep) - 1, -1, -1)
                paths[2] = target.mean(0)
                paths[3] = np.average(target, axis=0, weights=np.exp2(-age / 3.))
                for slot, known, now in [(4, last, lag), (5, x, sensors)]:
                    kernel = np.exp2(-age / 16.) * np.exp(-np.sum((known - now) ** 2, 1) / (.35**2 * 2))
                    paths[slot] = (np.sum(kernel[:, None] * target, 0) + paths[2]) / (kernel.sum() + 1.)
            # The very first source encounter had no comparable forecasts.
            scored = trace[1:][-48:]
            if scored:
                loss = np.zeros((6, 6))
                total = 0.
                for age, record in enumerate(reversed(scored)):
                    mass = 2. ** (-age / 16.)
                    loss += mass * record[3]
                    total += mass
                # Normalise exponentials without subtracting a constant; this
                # is algebraically equivalent but a separate computation.
                rate = (loss + 1.e-12) / (loss.mean(0) + 1.e-12)
                numerator = np.exp(-2. * math.sqrt(total) * rate)
                coef = numerator / numerator.sum(0)
            np.testing.assert_allclose(a['expertWeights'], coef, atol=1.e-10, rtol=1.e-10)
            np.testing.assert_allclose(a['expected'], np.sum(coef * paths, 0), atol=1.e-11, rtol=1.e-10)
            self.assertTrue(all(abs(f) <= 1. for f in a['features']))
            self.assertTrue(all(0. <= v <= 1. for v in a['sigma']))
            pending = sensors, lag, paths
            if i in (0, 1, 47, 48, 49, 55):
                self.assertEqual(restore(m).summary('a'), a)
        self.assertEqual(len(m.dump()['banks']['a']['history']), 48)
        self.assertEqual(m.dump()['embedded'], l.dump())
        self.assertEqual(l.dump()['base'], j.dump())

    def test_body_projection_and_switch_only_settle_the_matching_person(self):
        m = AdaptiveResonance()
        body = Body(300.)
        last = {}
        for i, key in enumerate('ababbaaab'):
            before = body.project(body.at + 360.).sense(Q)
            sensor = before.sensors(float(i > 0), (i, 0), .2, i * 2 + 1)
            body = before.after(R)
            a = receive(m, before.at, key, (body.energy, body.load), sensor)
            if key not in last:
                self.assertIsNone(a['observed'])
            else:
                previous, old_index, old_read = last[key]
                dt = body.at - previous.at
                y = [sensor[1] - previous.energy, sensor[3] - previous.load,
                     1., dt / (dt + 3600.), float(old_index == i - 1), 0.]
                np.testing.assert_allclose(a['observed'], y, atol=1.e-14)
                np.testing.assert_allclose(a['error'], np.subtract(y, old_read['expected']), atol=1.e-14)
            last[key] = body, i, a
            m = restore(m)
            for peer, (_, _, expected) in last.items():
                self.assertEqual(m.summary(peer), expected)
        self.assertEqual((m.turns, m.at), (9, body.at))
        self.assertEqual(m.summary('a')['count'], 4)
        self.assertEqual(m.summary('b')['count'], 3)

    def test_rename_and_no_cross_peer_text_or_sensor_sketch(self):
        left, right = AdaptiveResonance(), AdaptiveResonance()
        for i in range(24):
            receive(left, 2 * i, 'x', sensors=[.9] + S[1:], text='Ａ')
            receive(right, 2 * i, '另一个', text='a', reply='不同长度的回执。')
            # Other words/sensors differed, but anonymous measured totals did not.
            a = receive(left, 2 * i + 1, '友人')
            b = receive(right, 2 * i + 1, '陌生人')
            self.assertEqual(a, b)
        self.assertEqual(left.dump()['banks']['友人'], right.dump()['banks']['陌生人'])
        self.assertNotIn('不同长度的回执。', json.dumps(right.dump(), ensure_ascii=False))

    def test_matched_words_body_and_recent_measurements_retain_distinct_histories(self):
        m = AdaptiveResonance()
        for i in range(23):
            pair = []
            for peer, sign in [('a', 1), ('b', -1)]:
                d = .24 * sign if i < 19 else 0.
                pair.append(receive(m, i, peer, (.5 - d, .5 + d)))
            if i >= 20:
                self.assertEqual(pair[0]['observed'], pair[1]['observed'])
        a, b = pair
        self.assertGreater(a['expected'][0], 0.)
        self.assertLess(a['expected'][1], 0.)
        self.assertLess(b['expected'][0], 0.)
        self.assertGreater(b['expected'][1], 0.)
        self.assertNotEqual(a['features'], b['features'])

    def test_migration_keeps_both_outstanding_forecasts(self):
        for old_class in (Resonance, ReliableResonance):
            with self.subTest(old=old_class.__name__):
                old = old_class()
                for i in range(20):
                    receive(old, i, str(i % 2))
                original = saved(old)
                m = AdaptiveResonance.load(original)
                self.assertEqual(m.dump()['banks'], {})
                for peer in ('0', '1'):
                    for key, value in old.summary(peer).items():
                        self.assertEqual(m.summary(peer)[key], value)
                for i, peer in enumerate(('1', '0')):
                    snap = m.preview(peer, Q, S, 25 + i)
                    result = receive(m, 25 + i, peer, post=(.75, .25))
                    self.assertEqual(snap, result)
                    prior = old.summary(peer)['expected']
                    np.testing.assert_array_equal(result['error'], np.subtract(result['observed'], prior))
                    self.assertEqual(m.dump()['banks'][peer]['history'], [])
                    m = restore(m)
                self.assertEqual(m.turns, 22)
                self.assertEqual(saved(old), original)
                old_reply = m.summary('1')
                update = receive(m, 30, '1')
                np.testing.assert_array_equal(update['error'], np.subtract(update['observed'], old_reply['expected']))
                self.assertEqual(len(m.dump()['banks']['1']['history']), 1)
                self.assertEqual(restore(m).dump(), m.dump())

    def test_bad_receipt_never_commits_and_results_are_not_live_references(self):
        m = AdaptiveResonance()
        for i in range(8):
            a = receive(m, i)
        same = saved(m)
        a['expected'][0] = 999.
        m.summary('k')['expertWeights'][0][0] = 999.
        m.dump()['banks']['k']['history'][-1][0] = 999.
        for t, opts in [(6, {}), (10, dict(peer='')), (10, dict(reply='')),
                        (10, dict(post=[1., float('nan')])), (10, dict(sensors=[True] * 12))]:
            with self.assertRaises(ValueError):
                receive(m, t, **opts)
            self.assertEqual(m.dump(), same)

    def test_corrupt_inner_and_outer_state(self):
        m = AdaptiveResonance()
        for i in range(16):
            receive(m, i)
        for path, bad in [
            (('version',), 77),
            (('banks', 'k', 'support'), 1.1),
            (('banks', 'k', 'origin'), 30),
            (('banks', 'k', 'sensor'), S[:-1]),
            (('banks', 'k', 'history', -1, -1), .33),
            (('banks', 'k', 'history', -1, 22), .2),
            (('banks', 'k', 'history', -1, 28), -.1),
            (('banks', 'k', 'history', 2, 12), .333),
            (('embedded', 'resolved'), 1),
            (('embedded', 'base', 'peers', 'k', 'moment', 0, 0), float('inf')),
            (('embedded', 'local', 'k', 'history'), []),
        ]:
            with self.subTest(path=path):
                state = saved(m)
                item = state
                for field in path[:-1]:
                    item = item[field]
                item[path[-1]] = bad
                with self.assertRaises(ValueError):
                    AdaptiveResonance.load(state)
        self.assertEqual(restore(m).dump(), m.dump())


if __name__ == '__main__':
    unittest.main()
