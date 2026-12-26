"""Offline probes with fictional actions; never instantiate a service."""
from collections import Counter
import random
import unittest

from public_choice import choose, features, support


KEY = b"synthetic-key-for-tests-only"
TOPIC = features("玻璃温室的花草", KEY)
OTHER = features("暮色中的河面", KEY)
NOW = 2_000_000_000
NAMES = ("x", "y", "skip")


def draws(actions=NAMES, history=(), context=TOPIC, n=1000, now=NOW):
    source = random.Random(5303)
    return [choose(actions, context, history, now, rng=source) for _ in range(n)]


class ExperienceTests(unittest.TestCase):
    def test_sketch_keying_normalization_and_limits(self):
        self.assertEqual(features("ＡＢＣ 玻璃，温室", KEY), features("abc玻璃温室", KEY))
        self.assertFalse(set(TOPIC) & set(features("玻璃温室的花草", b"Z" * 32)))
        long = features("".join(chr(0x4e00 + i) for i in range(500)), KEY)
        self.assertEqual(len(set(long)), 64)
        for item in long:
            self.assertRegex(item, r"^[0-9a-f]{64}$")
        self.assertEqual(features("!…", KEY), [])
        self.assertEqual(features("abc" * 2000, KEY), [])
        with self.assertRaises(ValueError):
            features("synthetic", b"")

    def test_equal_cold_prior_even_for_skip(self):
        counts = Counter(draws(("x", "y"), n=12000))
        for name in NAMES:
            self.assertTrue(3700 < counts[name] < 4300, counts)
        self.assertEqual(choose([], TOPIC, [], NOW), "skip")
        self.assertFalse(support(TOPIC, [], NOW))

    def test_repeated_candidates_and_repeated_features_have_no_advantage(self):
        history = [("x", TOPIC, -.8, NOW)]
        expected = draws(history=history)
        self.assertEqual(expected, draws(("x", "x", "y", "skip", "skip"), history))
        self.assertEqual(expected, draws(history=history, context=TOPIC * 2))

    def test_exact_equivariance_with_same_random_stream_including_skip(self):
        rename = dict(x="skip", y="x", skip="y")
        history = [("x", TOPIC, .7, NOW - 3), ("y", TOPIC, -.6, NOW), ("skip", TOPIC, .2, NOW)]
        transposed = [(rename[a], f, reward, ts) for a, f, reward, ts in history]
        self.assertEqual([rename[a] for a in draws(history=history)],
                         draws([rename[a] for a in NAMES], transposed))
        self.assertEqual(draws(history=history), draws(history=list(reversed(history))))

    def test_context_and_time_specific_support(self):
        for history in ([("x", OTHER, 1, NOW)], [("x", TOPIC, 1, NOW + 1)],
                        [("y", TOPIC, False, NOW)], [("x", TOPIC, float("nan"), NOW)],
                        [("x", TOPIC, 2, NOW)], [("y", TOPIC, 0, NOW)],
                        [("y", TOPIC, 1, NOW), ("y", TOPIC, -1, NOW)]):
            self.assertFalse(support(TOPIC, history, NOW))
            self.assertEqual(draws(history=history, n=80), draws(n=80))
        self.assertFalse(support(TOPIC, [("x", TOPIC, 1, NOW - 90*86400)], NOW))
        self.assertTrue(support(TOPIC, [("x", TOPIC, -.6, NOW)], NOW))
        self.assertTrue(support(features("玻璃温室的花草和树木", KEY), [("x", TOPIC, 1, NOW)], NOW))

    def test_differentiation_and_recent_reversal(self):
        before, after = [], []
        for i in range(16):
            for name, sign in (("x", 1), ("y", -1)):
                before.append((name, TOPIC, sign, NOW-32+i))
                after.append((name, TOPIC, -sign, NOW-16+i))
        old = Counter(draws(history=before, n=400))
        new = Counter(draws(history=before+after, n=400))
        self.assertGreater(old["x"], 325)
        self.assertGreater(new["y"], 325)
        self.assertTrue(all(old[a] and new[a] for a in NAMES))
        self.assertEqual(draws(history=before, context=OTHER, n=50), draws(n=50))
