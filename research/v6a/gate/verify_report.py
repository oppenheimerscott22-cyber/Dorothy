"""Audit 2402 with NumPy only. No model, account, profile or live app access."""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

import numpy as np


HERE = Path(__file__).resolve().parent
CONTROLS = ("state", "fast", "slow", "personal", "mean", "trace_ridge", "constant", "adaptive")
ROUTERS = ("gate", "no_loss", "no_prior")
WINDOWS = ("stable", "mirror", "change24", "later24", "noise", "rename")
SOURCES = {"gate/" + name for name in ("experiment.py", "router.py", "corpus.py", "PROTOCOL.md")}
SOURCES.update({"capture.py", "network.py"})
SEEDS = [71, 193, 397]


def check_lock(data):
    lock = data["lock"]
    raw = (json.dumps(lock, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    assert sha256(raw).hexdigest() == data["lockSha"]
    assert lock["protocol"] == 2402 and lock["shared"] == data["shared"] == 40202627
    assert lock["parameters"] == {"predictors": 3202, "gate": 892, "no_loss": 244, "no_prior": 627}
    assert lock["seeds"] == SEEDS and lock["expertEpochs"] == 96
    assert lock["ridgePenalty"] in (.1, 1., 10., 100., 1000.)
    assert set(lock["code"]) == SOURCES
    for filename in SOURCES:
        src = (HERE.parent / filename).read_text("utf8").encode()
        assert sha256(src).hexdigest() == lock["code"][filename], filename
    files = {f"{name}-{s}.npz" for s in SEEDS for name in ("predict", "constant", *ROUTERS)}
    assert set(lock["files"]) == files | {"ridge.npz", "scale.npz"}
    assert set(lock["manifests"]) == {"experts", "routing", "select"}
    digests = [lock["frozen"], data["sealedSha"], *lock["files"].values(), *lock["manifests"].values()]
    assert all(re.fullmatch("[0-9a-f]{64}", value) for value in digests)
    assert len(set(lock["manifests"].values()) | {data["sealedSha"]}) == 4
    assert [s["seed"] for s in lock["settings"]] == SEEDS
    for setting in lock["settings"]:
        assert setting["decay"] in (1.5, 5., 18.)
        assert setting["temperature"] in (.5, 2., 8.)
        assert set(setting["epochs"]) == set(ROUTERS)
        assert all(n in range(4, 81, 4) for n in setting["epochs"].values())
    val = lock["validation"]
    assert set(val) == set(CONTROLS + ROUTERS)
    assert all(math.isfinite(x) and x > 0. for x in val.values())
    selected = min(CONTROLS, key=val.get)
    assert lock["control"] == selected
    return selected


def values(x, n):
    vector = np.array(x, dtype=np.float64)
    assert vector.shape == (n,) and np.isfinite(vector).all() and (vector >= 0.).all()
    return vector


def audit(data):
    assert data["experiment"] == 2402 and data["synthetic"] is True
    assert data["steps"] == 112 and data["counts"] == dict(experts=96, routing=72, select=24, sealed=32)
    assert data["axes"] == ["energy", "load", "overlap", "gap", "volume"]
    assert (values(data["targetStd"], 5) >= .002).all()
    selected = check_lock(data)
    scores, comparison = data["scores"], data["paired"]
    assert set(scores) == set(data["seedScores"]) == set(CONTROLS + ROUTERS)
    assert set(comparison) == set(scores) - {"gate"}
    assert data["authorityOrder"] == list(CONTROLS[:4])
    assert set(data["authority"]) == set(WINDOWS)
    for weights in data["authority"].values():
        assert math.isclose(values(weights, 4).sum(), 1., abs_tol=2.e-6)
    gate = values(scores["gate"]["byFamily"], 32)
    ids = np.random.default_rng(2402).integers(32, size=(10000, 32))
    for label, score in scores.items():
        sample = values(score["byFamily"], 32)
        assert (sample > 0.).all()
        axes = values(score["byAxis"], 5)
        n = 1 if label in ("mean", "trace_ridge") else 3
        seeds = values(data["seedScores"][label], n)
        assert set(score["windows"]) == set(WINDOWS)
        windows = values([score["windows"][k] for k in WINDOWS], 6)
        expected = np.average(windows, weights=[1, 1, 1, 1, 2, 2])
        for point in (sample.mean(), axes.mean(), score["balanced"]):
            assert math.isclose(point, expected, rel_tol=1.e-10), label
        # The serialized score averages individual errors in float32 before
        # reducing in float64. Pooling three seed means swaps this order.
        assert math.isclose(seeds.mean(), expected, rel_tol=2.e-6), label
        if label != "gate":
            pair = comparison[label]
            point = 100. * (1. - gate.sum() / sample.sum())
            draws = 100. * (1. - gate[ids].sum(1) / sample[ids].sum(1))
            assert math.isclose(pair["gainPct"], point, abs_tol=1.e-8), label
            assert np.allclose(pair["ci95Pct"], np.percentile(draws, [2.5, 97.5]),
                               atol=1.e-8, rtol=0.), label
    gains = {k: 100. * (1. - loss / scores[selected]["windows"][k])
             for k, loss in scores["gate"]["windows"].items()}
    assert gains == data["windowGainsPct"]
    main = comparison[selected]
    checks = dict(benefit=main["gainPct"] >= 5. and main["ci95Pct"][0] > 0.,
                  worstWindow=min(gains.values()) >= -2.,
                  earlyAndNoise=min(gains["change24"], gains["noise"]) >= 0.,
                  settledLossHelps=comparison["no_loss"]["ci95Pct"][0] > 0.,
                  notWorseWithoutSharedControl=comparison["no_prior"]["ci95Pct"][0] >= -2.,
                  cold=bool(max(values(data["coldSpread"], 3)) < 1.e-5))
    assert data["checks"] == checks and data["allPassed"] is all(checks.values())
    return selected, main, checks


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) > 2:
        raise SystemExit("Run without -O. Optional argument: path to result-2402.json")
    path = Path(sys.argv[1]) if len(sys.argv) == 2 else HERE / "result-2402.json"
    print("Verified protocol, windows, means, paired intervals and conditions:",
          audit(json.loads(path.read_text("utf8"))))
