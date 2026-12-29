"""2101: paired prequential experiment, synthetic arrays only, no real archive.

The evaluation target is the NEXT observed body residual. We deliberately
construct nonlinear interactions, *not* situations or labels for Dorothy.
No hyperparameter search, saving learned states, or interaction with services.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import sys

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import experience_net as net
import plasticity as p


EXPERIMENT = 2101
SEEDS = (17, 43, 89)
GROUPS = {"development": range(4), "holdout": range(24, 48)}
KINDS = ("mixed", "hidden", "sketch", "cross")
PREFIX, CONTINUE, PROBES = 288, 192, 24
ALL = PREFIX + CONTINUE
KEYS = ("original", "v2", "candidate", "combined", "use")


def environment(wid, seed):
    rng = np.random.default_rng([EXPERIMENT, wid, seed])
    n = ALL + PROBES
    def axes(k):
        return np.linalg.qr(rng.normal(size=(k, 2)))[0]
    def unit(a):
        return a / np.maximum(1.e-9, np.linalg.norm(a, axis=1, keepdims=True))

    z = rng.choice([-1., 1.], size=(n, 2)) * rng.uniform(.65, 1.25, size=(n, 2))
    a, b = z.T
    # One unobserved interaction and one magnitude contrast, not a
    # personality or an input channel leaking the desired answer.
    basis = axes(2)
    pair = np.column_stack((.064*a*b, .032*(a*a-b*b))) @ basis
    linear = .048*z @ basis
    err = rng.normal(0., .007, (n, 2))
    null = rng.normal(0., .04, (n, 2))
    # Arm is a noisy correlate of a latent, *not* the cause of the target.
    action = (a*b > 0.) ^ (rng.random(n) < .12) ^ bool(rng.integers(2))

    h, c = z.copy(), z.copy()
    kind = KINDS[wid % len(KINDS)]
    if kind == "hidden":
        c = rng.normal(size=(n, 2))
    elif kind == "sketch":
        h = rng.normal(size=(n, 2))
    elif kind == "cross":
        h[:, 1], c[:, 0] = 0., 0.
    h = 4.*h @ axes(24).T + rng.normal(0., .1, size=(n, 24))
    c = unit(c @ axes(16).T + rng.normal(0., .06, size=(n, 16)))
    body = np.clip(.5 + rng.normal(0., .1, size=(n, 12)), 0., 1.)
    body[:, 6:8].sort(axis=1)
    base = rng.normal(0., .01, size=(n, 2))
    x = np.array([p.design(s, f, j, p.encode_hidden(k))
                  for s, f, j, k in zip(body, base, c, h)])
    return x, base, pair, linear, err, null, action


class Trial:
    def __init__(self):
        self.old = p.Heads()
        self.new = net.ExperienceNet()

    def read(self, x):
        old = self.old.read(x)
        return self.new.read(x, old)

    def step(self, x, base, residual, arm, day):
        ref = self.old.read(x)
        result = self.new.read(x, ref)
        mse = np.square((np.vstack(([0., 0.], ref.delta, self.new.predict(x),
                                    result.delta))-residual)/.05).mean(axis=1)
        metrics = [*mse.tolist(), float(result is not ref)]
        # No result, including the true action, reaches either predictor
        # until every competing forecast has been scored for this pair.
        self.new.learn(x, base, base+residual, int(arm), day, ref)
        self.old.learn(x, base, base+residual, int(arm), day)
        return metrics


def family(wid, seed):
    x, base, pair, linear, err, null, action = environment(wid, seed)
    live, mirror, simple, noise = (Trial() for _ in range(4))
    after, switched, control, negative = [], [], [], []
    for i in range(ALL):
        row = (x[i], base[i])
        signal = pair[i] + err[i]
        arm = bool(action[i])
        day = i//4
        if i == PREFIX:
            reverse = copy.deepcopy(live)
            probes = x[-PROBES:]
            left, right = ([t.read(v) for v in probes] for t in (live, mirror))
            for a, b in zip(left, right):
                assert np.array_equal(a.delta, b.delta)
                assert abs(a.shift+b.shift) < 1.e-12
                assert abs(a.strength-b.strength) < 1.e-12
            assert np.array_equal(live.new.hidden, mirror.new.hidden)
            assert np.array_equal(live.new.readout, mirror.new.readout)
            prior = np.array([p.with_lag(.5, v.shift)-.5 for v in left])
        if i < PREFIX:
            mirror.step(*row, signal, not arm, day)
        else:
            switched.append(reverse.step(*row, -pair[i]+err[i], not arm, day))
        scores = live.step(*row, signal, arm, day)
        if i >= PREFIX:
            after.append(scores)
        scores = simple.step(*row, linear[i]+err[i], arm, day)
        if i >= PREFIX:
            control.append(scores)
        negative.append(noise.step(*row, null[i], arm, day))

    def bias(trial):
        return np.array([p.with_lag(.5, trial.read(v).shift)-.5 for v in probes])
    keep, change = bias(live), bias(reverse)
    supported = np.abs(prior) >= .005
    hold = supported & (np.abs(keep) >= .005) & (prior*keep > 0.)
    flip = supported & (np.abs(change) >= .005) & (prior*change < 0.)
    assert np.linalg.norm(live.new.hidden) > 0. and np.linalg.norm(live.new.readout) > 0.
    return dict(family=wid, seed=seed, kind=KINDS[wid % len(KINDS)],
                stable=np.mean(after, axis=0), change24=np.mean(switched[:24], axis=0),
                changeEnd=np.mean(switched[-64:], axis=0), linear=np.mean(control, axis=0),
                noise=np.mean(negative, axis=0), supports=int(supported.sum()),
                holds=int(hold.sum()), reversals=int(flip.sum()))


def summarize(rows):
    result = {"trajectories": len(rows)}
    for key in ("stable", "change24", "changeEnd", "linear", "noise"):
        avg = np.mean([r[key] for r in rows], axis=0)
        result[key] = dict(zip(KEYS, avg.round(8).tolist()))
        result[key]["improvementPct"] = round(float(100.*(1.-avg[3]/avg[1])), 3)
    for key in ("supports", "holds", "reversals"):
        result[key] = sum(r[key] for r in rows)
    return result


def run(group):
    ids = GROUPS[group]
    rows = [family(w, seed) for w in ids for seed in SEEDS]
    strata = {k: summarize([r for r in rows if r["kind"] == k]) for k in KINDS}
    by_family = np.stack([np.mean([r["stable"] for r in rows if r["family"] == w], axis=0)
                          for w in ids])
    draw = np.random.default_rng([EXPERIMENT, 10000]).integers(0, len(ids), (10000, len(ids)))
    means = by_family[draw].mean(axis=1)
    ci = np.percentile(100.*(1.-means[:, 3]/means[:, 1]), [2.5, 97.5])
    hashes = {name: hashlib.sha256((HERE/name).read_text("utf8").encode()).hexdigest()
              for name in ("experience_net.py", "plasticity.py", "verify_experience_net.py")}
    report = dict(experiment=EXPERIMENT, split=group, ids=[ids.start, ids.stop-1], seeds=SEEDS,
                  stableCI95Pct=ci.round(3).tolist(), strata=strata, total=summarize(rows),
                  mirrorPairs=PROBES*len(rows), hashes=hashes)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2), flush=True)
    if group == "holdout":
        total = report["total"]
        assert total["stable"]["improvementPct"] >= 5. and ci[0] > 0.
        assert total["changeEnd"]["improvementPct"] > 0.
        assert total["noise"]["use"] < .01
        assert total["linear"]["improvementPct"] >= -2.
        assert all(s["stable"]["improvementPct"] >= -2. for s in strata.values())
        assert 0 < total["supports"] and min(total["holds"], total["reversals"]) > 0


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("verification requires assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("group", choices=GROUPS, nargs="?", default="holdout")
    run(parser.parse_args().group)
