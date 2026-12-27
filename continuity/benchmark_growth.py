"""Paired prequential experiment on synthetic, separable sensor residuals.

No language model, real conversation, weights or accounts. This tests the
personal adapter in isolation; run_growth.py tests it inside the actual V4F.
Each world has a different mapping; the diagnostic motor history is a
controlled correlation, NOT a policy reward. All clocks are virtual.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import sys

os.environ["OPENBLAS_NUM_THREADS"]="1"
os.environ["OMP_NUM_THREADS"]="1"
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
import plasticity as plastic

SEEDS = (17, 43, 89)
START, FORK, TOTAL, PROBES = 64, 128, 224, 30
NAMES = ("hidden", "context", "mixed", "variable")
CONTROLS = ("unchanged", "all_mean", "recent_mean", "sensor_ridge")
GROUPS = dict(development=range(72), validation=range(72, 96), holdout=range(96, 120))
NORM = np.array([.05, .05])
EXPERIMENT = 2001


def matrix(rng, n):
    return np.linalg.qr(rng.normal(size=(n, 2)))[0]


def world(seed, wid):
    rng = np.random.default_rng([EXPERIMENT, seed, wid])
    size = TOTAL+PROBES
    e = wid % 4
    z = rng.uniform(-1., 1., (size, 2))
    axes = matrix(rng, 2)
    signal = (z * [.093, .058]) @ axes
    # Each environment has different channels and amounts of irrelevant input.
    hn = (1., .14, .62, .47)[e]
    cn = (.04, .90, .59, .42)[e]
    noise = (.006, .007, .011, .016)[e]
    hidden = 4.*hn*z @ matrix(rng, 24).T + rng.normal(0., .18, (size, 24))
    sketch = cn*z @ matrix(rng, 16).T + rng.normal(0., .11, (size, 16))
    sketch /= np.maximum(1.e-12, np.linalg.norm(sketch, axis=1, keepdims=True))
    body = np.clip(.5 + rng.normal(0., .15, (size, 12)), .0, 1.)
    body[:, 6:8].sort(axis=1)
    prior = rng.normal(0., .012, (size, 2))
    x = np.stack([plastic.design(b, a, c, plastic.encode_hidden(h))
                  for b,a,c,h in zip(body,prior,sketch,hidden)])
    action = (z[:, 0] + rng.normal(0., .24, size) > 0.).astype(int) ^ int(rng.integers(2))
    error = rng.normal(0., noise, (size,2))
    null = rng.normal(0., .041, (size,2))
    return x, prior, signal, action, error, null


class Baselines:
    def __init__(self):
        self.design = np.eye(plastic.WIDTH-24)*1.5
        self.cross = np.zeros((len(self.design),2))
        self.past = []

    def step(self, x, r):
        raw = x[:-24]
        ridge = raw @ np.linalg.solve(self.design,self.cross)
        zero = np.zeros(2)
        prediction = np.array([zero,
                               np.mean(self.past,0) if self.past else zero,
                               np.mean(self.past[-12:],0) if self.past else zero, ridge])
        self.past.append(r.copy())
        self.design += np.outer(raw,raw)
        self.cross += np.outer(raw,r)
        return np.clip(prediction, -plastic.LIMIT, plastic.LIMIT)


def distance(h, probes, mirror=None):
    # Identical priors and probe inputs, histories with motor names exchanged.
    if mirror is None:
        mirror = copy.deepcopy(h)
        for v in (mirror.means, mirror.mass, mirror.m2):
            v[:] = v[:, ::-1].copy()
        mirror.counts.reverse()
    same = copy.deepcopy(h)
    probabilities = []
    for x in probes:
        a, b, c = (m.read(x) for m in (h, mirror, same))
        assert np.array_equal(a.delta, b.delta) and np.array_equal(a.delta, c.delta)
        assert a.shift == c.shift and abs(a.shift+b.shift)<1e-12
        probabilities.append(plastic.with_lag(.5, a.shift))
    return np.array(probabilities)


def row(seed, wid):
    x, base, signal, actions, noise, null = world(seed,wid)
    h, naive = plastic.Heads(), Baselines()
    negative, twin = plastic.Heads(), plastic.Heads()
    paths = []
    null_use = 0
    probes = x[-PROBES:]
    def sample(i, learner, control, reverse):
        sign = -1. if reverse else 1.
        a = int(actions[i]) ^ int(reverse)
        r = sign*signal[i] + noise[i]
        out = learner.read(x[i])
        predictions = np.vstack((control.step(x[i],r),out.delta))
        loss = np.square((r-predictions)/NORM).mean(1)
        learner.learn(x[i],base[i],base[i]+r,a,i//5)
        return loss
    before = []
    for i in range(FORK):
        if i == 96:
            paths.append(distance(h,probes,twin))
        loss = sample(i,h,naive,False)
        twin.learn(x[i],base[i],base[i]+(signal[i]+noise[i]),1-int(actions[i]),i//5)
        if i >= START:
            before.append(loss)
        null_use += int(negative.read(x[i]).strength > 0.)
        negative.learn(x[i],base[i],base[i]+null[i],int(actions[i]),i//5)
    paths.append(distance(h,probes,twin))
    flipped, reversed_naive = copy.deepcopy(h), copy.deepcopy(naive)
    stable, reverse = [], []
    for i in range(FORK, TOTAL):
        stable.append(sample(i,h,naive,False))
        reverse.append(sample(i,flipped,reversed_naive,True))
    unchanged = distance(h,probes)
    after = distance(flipped,probes)
    # Report sign only for probes with a measurable initial preference.
    supported = np.abs(paths[1]-.5) >= .005
    n = int(supported.sum())
    flips = int((supported & (np.abs(after-.5)>=.005) & ((paths[1]-.5)*(after-.5)<0.)).sum())
    holds = int((supported & (np.abs(unchanged-.5)>=.005) & ((paths[1]-.5)*(unchanged-.5)>0.)).sum())
    # Compare rolling 16-pair error with the last 32 before the switch.
    target = 1.1*float(np.mean(np.array(before)[-32:,-1]))
    rec = next((i for i in range(16,len(reverse)+1)
                if np.mean(np.array(reverse)[i-16:i,-1])<=target), None)
    return dict(
        world=wid, seed=seed, group=NAMES[wid%4],
        stable=np.mean(before+stable,axis=0), switch30=np.mean(reverse[:30],axis=0),
        switch_end=np.mean(reverse[-32:],axis=0), recovery=rec,
        mirror=[float(np.abs(2*v-1).mean()) for v in paths],
        noise=null_use/FORK, probes=n, holds=holds, flips=flips)


def summarize(rows, ref):
    out = dict(trajectories=len(rows))
    for name in ("stable","switch30","switch_end"):
        data = np.array([r[name] for r in rows])
        avg = data.mean(axis=0)
        improve = (1.-float(avg[-1]/avg[ref]))*100.
        out[name] = {k:round(float(v),7) for k,v in zip((*CONTROLS,"personal"),avg)}
        out[name]["improvement_pct"] = round(improve,3)
    out["mirror_pp"] = (100*np.mean([r["mirror"] for r in rows],axis=0)).round(4).tolist()
    for k in ("probes","flips","holds"):
        out[k] = sum(r[k] for r in rows)
    out["noise_use_pct"] = round(100*sum(r["noise"] for r in rows)/len(rows),3)
    times = [r["recovery"] for r in rows if r["recovery"] is not None]
    out["unrecovered"] = len(rows)-len(times)
    out["median_return"] = float(np.median(times)) if times else None
    return out


def experiment(group, baseline=None):
    ids = list(GROUPS[group])
    rows = [row(seed,wid) for wid in ids for seed in SEEDS]
    best = int(np.mean([r["stable"][:-1] for r in rows], axis=0).argmin())
    if group=="validation" or group=="development":
        ref = best
    else:
        if baseline not in CONTROLS:
            raise ValueError("use the reference selected on validation")
        ref = CONTROLS.index(baseline)
    # Paired resampling of independent families, not of messages/probes/seeds.
    per_family = np.array([np.mean([r["stable"] for r in rows if r["world"]==wid],0)
                           for wid in ids])
    draw = np.random.default_rng([EXPERIMENT, 10000]).integers(0,len(ids),(10000,len(ids)))
    means = per_family[draw].mean(1)
    ci = 100*np.percentile(1.-means[:,-1]/means[:,ref],[2.5,97.5])
    mirror = np.array([np.mean([r["mirror"] for r in rows if r["world"]==wid],0)
                       for wid in ids])
    intervals = 100*np.percentile(mirror[draw].mean(1),[2.5,97.5],axis=0)
    report = dict(format=1, experiment=EXPERIMENT, split=group, seeds=SEEDS,
                  mirror_pp_ci95=intervals.T.round(4).tolist(),
                  families=[ids[0],ids[-1]], baseline=CONTROLS[ref],
                  best_observed_control=CONTROLS[best], stable_ci95=ci.round(4).tolist(),
                  total=summarize(rows,ref),
                  strata={name:summarize([r for r in rows if r["group"]==name],ref)
                          for name in NAMES})
    for name in ("plasticity","benchmark_growth"):
        data = Path(__file__).with_name(name+".py").read_text("utf8").encode()
        report[name+"_sha256"] = hashlib.sha256(data).hexdigest()
    return report


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("group",choices=GROUPS)
    parser.add_argument("--baseline",choices=CONTROLS)
    args=parser.parse_args()
    print(json.dumps(experiment(args.group,args.baseline),indent=2,ensure_ascii=False,allow_nan=False))
