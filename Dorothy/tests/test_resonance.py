"""Standalone numerical checks, with no learned archive, network or user data."""
from pathlib import Path
import json
import math
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'engine'))
from body import Body
from resonance import CHANNELS, DIM, Resonance


S = [.5] * 12
Q = '风吹过站台。'
P = [.49, .51]
R = '我看见了。'


def receive(r, at, *, peer='a', text=Q, sensors=S, post=P, reply=R):
    return r.observe(peer, text, sensors, at, post, reply)


def restore(r):
    return Resonance.load(json.loads(json.dumps(r.dump(), allow_nan=False)))


class ContactTest(unittest.TestCase):
    def test_blank_never_guesses_a_role(self):
        r = Resonance.load(None)
        self.assertEqual(r.summary('陌生对象'), {})
        self.assertEqual((r.turns, r.at, DIM), (0, 0., 18))
        self.assertEqual(CHANNELS, ('energy', 'load', 'overlap', 'gap', 'continuity', 'volume'))
        for name, words in [('母亲', '爱'), ('朋友', '憎恨'), ('42', '开心'), ('同事', '羞耻')]:
            a = r.preview(name, words, [1.] * 12, 123.)
            self.assertEqual(a['confidence'], 0.)
            self.assertEqual(a['features'], [0.] * DIM)
            self.assertIsNone(a['observed'])
            self.assertEqual(a['sigma'], [1.] * 6)
            self.assertEqual([a['contacts'], a['count']], [1, 0])
        self.assertEqual(r.dump(), restore(r).dump())
        self.assertEqual(r.turns, 0)

    def test_read_only_preview_and_exact_replay(self):
        r = Resonance()
        states = []
        stream = []
        for j in range(27):
            args = (str(j % 3), Q * (1 + j % 4), S, 30. * j)
            post, reply = [.1 + j / 54., .8], R * (1 + j % 2)
            old = r.dump()
            pred = r.preview(*args)
            self.assertEqual(pred, r.preview(*args))
            self.assertEqual(r.dump(), old)
            self.assertEqual(pred, r.observe(*args, post, reply))
            self.assertEqual(pred, r.summary(args[0]))
            self.assertEqual(pred, restore(r).summary(args[0]))
            states.append(pred)
            stream.append((*args, post, reply))
        fresh = Resonance()
        self.assertEqual(states, [fresh.observe(*args) for args in stream])
        self.assertEqual(fresh.dump(), r.dump())
        self.assertEqual((r.turns, r.at), (27, 780.))
        self.assertNotIn(Q, json.dumps(r.dump(), ensure_ascii=False))
        self.assertNotIn(R, json.dumps(r.dump(), ensure_ascii=False))

    def test_no_post_or_action_lookahead(self):
        r = Resonance()
        for i in range(8):
            receive(r, i)
        branch = restore(r)
        prior = r.preview('a', Q, S, 20)
        self.assertEqual(receive(r, 20, post=[0., 1.], reply='短'), prior)
        self.assertEqual(receive(branch, 20, post=[1., 0.], reply='长' * 500), prior)
        a, b = receive(r, 21), receive(branch, 21)
        self.assertEqual(a['observed'][:2], [.5, -.5])
        self.assertEqual(b['observed'][:2], [-.5, .5])
        np.testing.assert_allclose(a['error'], np.subtract(a['observed'], prior['expected']))
        self.assertNotEqual(a['expected'], b['expected'])

    def test_only_next_same_peer_settles(self):
        r = Resonance()
        first = receive(r, 2, text='Ａ', post=[.25, .75])
        for i in range(1, 7):
            receive(r, i * 400, peer='else')
        self.assertEqual(first, r.summary('a'))
        self.assertEqual(r.summary('else')['count'], 5)
        a = receive(r, 3602, text='a')
        self.assertEqual(a['count'], 1)
        np.testing.assert_allclose(a['observed'], [.25, -.25, 1., .5, 0., 0.])
        b = receive(r, 3602, text='a' * 140)
        np.testing.assert_allclose(b['observed'][3:], [0., 1., .5 - 1. / 141.])
        self.assertEqual(r.summary('else')['count'], 5)

    def test_inputs_and_summaries_do_not_alias_state(self):
        r = Resonance()
        sensors, post = np.array(S), np.array(P)
        pred = receive(r, 1, sensors=sensors, post=post)
        image = r.dump()
        child = Resonance.load(image)
        image['peers']['a']['post'][0] = .8
        sensors[1] = post[0] = .01
        pred['expected'][1] = 123.
        r.summary('a')['features'][0] = 123.
        self.assertEqual(r.dump(), child.dump())
        a = receive(r, 5)
        self.assertAlmostEqual(a['observed'][0], .01)
        self.assertEqual(a, receive(child, 5))

    def test_id_permutation_is_exact(self):
        one, two = Resonance(), Resonance()
        names = {'x': '亲人', 'y': '恶意', 'z': '初识'}
        for i in range(60):
            key = 'xzyxxy'[i % 6]
            args = dict(text=Q * (1 + i % 8), post=[(i % 7) / 7., .6])
            self.assertEqual(receive(one, i, peer=key, **args),
                             receive(two, i, peer=names[key], **args))
        for key, renamed in names.items():
            self.assertEqual(one.summary(key), two.summary(renamed))
        self.assertEqual(one.preview('new', Q, S, 80), Resonance().preview('new', Q, S, 80))

    def test_same_inputs_and_same_latest_three_transitions(self):
        # These post values are controlled numerical inputs, not a Body simulation.
        r = Resonance()
        for i in range(28):
            pair = []
            for peer, direction in [('A', 1), ('B', -1)]:
                effect = .3 * direction if i < 24 else 0.
                pair.append(receive(r, i, peer=peer, post=[.5 - effect, .5 + effect]))
            if i >= 25:
                self.assertEqual(pair[0]['observed'], pair[1]['observed'])
        a, b = pair
        self.assertGreater(a['expected'][0], .1)
        self.assertLess(b['expected'][0], -.1)
        self.assertLess(a['features'][1], 0.)
        self.assertGreater(b['features'][1], 0.)

    def test_nonphysical_histories_with_identical_body_and_words(self):
        # Even all pre/post body readings can be identical: change only timing.
        slow, fast = Resonance(), Resonance()
        for j in range(20):
            receive(slow, (j - 19) * 7200 + 150000)
            receive(fast, (j - 19) * 10 + 150000)
        for step in (150025, 150050):
            a = receive(slow, step)
            b = receive(fast, step)
            self.assertEqual(a['observed'], b['observed'])
        self.assertGreater(a['expected'][3] - b['expected'][3], .3)
        self.assertGreater(a['features'][3] - b['features'][3], .1)

    def test_reversal_preserves_disagreement(self):
        r = Resonance()
        for i in range(24):
            receive(r, i, post=[.2, .2])
        first = receive(r, 24, post=[.8, .8])
        self.assertGreater(min(first['expected'][:2]), .2)
        for i in range(25, 33):
            conflict = receive(r, i, post=[.8, .8])
        for j in (0, 1):
            self.assertLess(conflict['recent'][j], 0.)
            self.assertGreater(conflict['long'][j], 0.)
            self.assertLess(conflict['expected'][j], 0.)
            self.assertGreater(conflict['sigma'][j], first['sigma'][j])
            self.assertGreater(conflict['recentWeight'][j], .5)
        for i in range(33, 60):
            late = receive(r, i, post=[.8, .8])
        self.assertLess(max(late['expected'][:2]), -.2)
        self.assertLess(max(late['long'][:2]), 0.)

    def test_content_cues_acquire_opposite_associations_in_two_lives(self):
        outcomes = []
        for sign in (1, -1):
            r = Resonance()
            for i in range(18):
                for j, word in enumerate(('喜欢', '讨厌')):
                    delta = sign * (1 - 2 * j) * .22
                    receive(r, 2 * i + j, text=word, post=[.5 - delta, .5])
            outcomes.append([r.preview('a', word, S, 40)['expected'][0]
                             for word in ('喜欢', '讨厌')])
        self.assertGreater(outcomes[0][0], .15)
        self.assertLess(outcomes[0][1], -.15)
        np.testing.assert_allclose(outcomes[0], -np.asarray(outcomes[1]), atol=1.e-12)

    def test_only_adjacency_depends_on_other_peer(self):
        a, b = Resonance(), Resonance()
        for j in range(8):
            receive(a, 10 * j)
            receive(b, 10 * j)
            receive(a, 10 * j + 1, peer='third', text=Q * 23, post=[0., 1.])
            receive(b, 10 * j + 1, peer='other', text='异', post=[1., 0.])
            receive(b, 10 * j + 2, peer='fourth', text='另', post=[1., 1.])
        self.assertEqual(a.preview('a', Q, S, 100), b.preview('a', Q, S, 100))

    def test_against_independent_weighted_batch_fit(self):
        # Solve raw weighted least squares by SVD, not the online normal equations.
        r = Resonance()
        contexts, targets = [], []
        losses = np.zeros((2, 6))
        for i in range(17):
            incoming = [.2 + (i * 7 + j * 11) % 61 / 100. for j in range(12)]
            item = receive(r, i ** 2 + 1, sensors=incoming, text=Q * (i % 3 + 1))
            contexts.append(r.dump()['peers']['a']['x'])
            if i:
                y = np.array(item['observed'])
                targets.append(y)
                losses = .5 ** .25 * losses + (y - [last['recent'], last['long']]) ** 2
                expected = (losses[1] + 1.e-12) / (losses.sum(0) + 2.e-12)
                np.testing.assert_allclose(item['recentWeight'], expected, atol=1.e-11)
                x = np.asarray(contexts)
                p = x.shape[1]
                prior = np.eye(p)
                prior[0, 0] = .5
                for name, decay in [('recent', .5 ** (1 / 3)), ('long', 1.)]:
                    sw = np.sqrt(decay ** np.arange(i - 1, -1, -1))[:, None]
                    design = np.vstack([x[:-1] * sw, prior])
                    values = np.vstack([targets * sw, np.zeros((p, 6))])
                    w = np.linalg.lstsq(design, values, rcond=None)[0]
                    calc = np.clip(x[-1] @ w, [-1, -1, 0, 0, 0, -1], 1.)
                    np.testing.assert_allclose(item[name], calc, atol=1.e-10)
            last = item

    def test_actual_body_receipts(self):
        r = Resonance()
        body = Body(120.)
        previous = None
        for j in range(12):
            before = body.project(body.at + 300).sense(Q)
            sensors = before.sensors(.5, [j // 2, j - j // 2], 2., j)
            pred = r.preview('k', Q, sensors, before.at)
            body = before.after(R)
            self.assertEqual(pred, r.observe('k', Q, sensors, before.at,
                                             [body.energy, body.load], R))
            if previous is not None:
                self.assertAlmostEqual(pred['observed'][0], before.energy - previous.energy)
                self.assertAlmostEqual(pred['observed'][1], before.load - previous.load)
            previous = body
        self.assertEqual(r.summary('k')['count'], 11)

    def test_query_uncertainty(self):
        r = Resonance()
        once = receive(r, 0)
        for i in range(1, 21):
            a = receive(r, i)
        self.assertLess(max(a['sigma']), min(once['sigma']))
        self.assertGreater(a['confidence'], .5)
        b = r.preview('a', '新线索', [1.] * 12, 30.)
        self.assertLess(b['confidence'], a['confidence'])
        self.assertGreater(b['sigma'][0], a['sigma'][0])

    def test_reject_event_without_mutation(self):
        r = Resonance()
        receive(r, 20)
        snap = r.dump()
        for invalid in (dict(sensors=S[:-1]), dict(sensors=[True] + S[1:]),
                        dict(sensors=[float('inf')] * 12), dict(sensors=[1.1] * 12),
                        dict(post=[-.1, .2]), dict(post=[math.nan, .2]),
                        dict(post=[.5]), dict(reply=' '), dict(peer=''), dict(text=''),
                        dict(peer='a\nb'), dict(text='x' * 4001)):
            with self.assertRaises(ValueError):
                receive(r, 21, **invalid)
            self.assertEqual(r.dump(), snap)
        for t in (19., float('inf'), math.nan, True, '30'):
            with self.assertRaises(ValueError):
                receive(r, t, peer='new')
            self.assertEqual(r.dump(), snap)

    def test_corrupt_archives(self):
        r = Resonance()
        for i in range(10):
            receive(r, i, peer=str(i % 2))
        for field, val in [('turns', 8), ('turns', True), ('at', -1),
                           ('version', 2), ('peers', []), ('at', 8.)]:
            snap = r.dump()
            snap[field] = val
            with self.assertRaises(ValueError):
                Resonance.load(snap)
        for key, val in [('post', [.5, None]), ('observed', None), ('loss', []),
                         ('serial', 10), ('at', 11.), ('contacts', 4), ('error', [2.] * 6)]:
            snap = r.dump()
            snap['peers']['0'][key] = val
            with self.assertRaises(ValueError):
                Resonance.load(snap)
        for index, val in [(0, math.inf), (0, 0.), (2, -.5)]:
            snap = r.dump()
            snap['peers']['0']['moment'][0][index] = val
            with self.assertRaises(ValueError):
                Resonance.load(snap)

    def test_bounded_state_and_values(self):
        rng = np.random.default_rng(450)
        r = Resonance()
        for j in range(150):
            sensors = rng.integers(0, 2, 12) if j % 4 else rng.random(12)
            text = ''.join(rng.choice(list('甲乙丙丁丑'), j % 25 + 1))
            a = receive(r, j, peer=str(j % 3), text=text, sensors=sensors,
                        reply=R * (j % 15 + 1), post=rng.random(2))
            for key in ('expected', 'long', 'recent', 'features'):
                self.assertLessEqual(max(map(abs, a[key])), 1. + 1.e-12)
            self.assertTrue(0. <= a['confidence'] <= 1.)
            self.assertTrue(all(0. <= v <= 1. for v in a['sigma']))
            self.assertTrue(all(0. <= v <= 1. for v in a['recentWeight']))
            if j % 15 == 0:
                self.assertEqual(restore(r).dump(), r.dump())
        self.assertLess(len(json.dumps(r.dump())), 3 * 44000)
        self.assertEqual(restore(r).dump(), r.dump())


if __name__ == '__main__':
    unittest.main()
