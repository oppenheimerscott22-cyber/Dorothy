"""Independent numerical checks of the 2403 validation lock and any held-out report.

Only NumPy and the public reports are used. Nothing is loaded from the application.
"""
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
CONTROLS = ("state", "fast", "slow", "personal", "mean", "trace_ridge", "constant", "adaptive")
FITTED = ("gate2402", "residual", "no_loss", "no_prior", "no_sign")
WINDOWS = ("stable", "mirror", "change24", "later24", "noise", "rename")
SEEDS = [137, 269, 521]


def vector(seq, n):
    a = np.asarray(seq, dtype=float)
    assert a.shape == (n,) and np.isfinite(a).all() and (a >= 0.).all()
    return a


def audit_lock(report):
    m = report["lock"]
    raw = (json.dumps(m, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    assert sha256(raw).hexdigest() == report["lockSha"]
    assert m["seeds"] == SEEDS and m["experiment"] == 2403 and m["shared"] == 40202627
    assert m["parameters"] == {"predictors": 3202, "gate2402": 892, "residual": 3367,
                               "no_loss": 285, "no_prior": 2606, "no_sign": 2165}
    scripts = {"capture.py", "network.py"}
    scripts.update("gate/" + k for k in ("corpus.py", "router.py", "experiment.py", "PROTOCOL.md"))
    scripts.update("residual/" + k for k in ("worlds.py", "correction.py", "study.py", "PROTOCOL.md"))
    assert set(m["code"]) == scripts
    for file in scripts:
        digest = sha256((HERE.parent / file).read_text("utf8").encode()).hexdigest()
        assert m["code"][file] == digest, file
    files = {f"{name}-{seed}.npz" for name in ("predict", "constant", *FITTED) for seed in SEEDS}
    assert set(m["files"]) == files | {"scale.npz", "ridge.npz"}
    assert set(m["manifests"]) == {"experts", "routing", "select"}
    for value in (m["frozen"], m["corpus"], report["splitSha"],
                  *m["files"].values(), *m["manifests"].values()):
        assert re.fullmatch("[0-9a-f]{64}", value)
    assert len(set(m["manifests"].values())) == 3
    assert m["ridgePenalty"] in (.1, 1., 10., 100., 1000.)
    assert [s["seed"] for s in m["settings"]] == SEEDS
    for config in m["settings"]:
        assert config["decay"] in (1.5, 5., 18.)
        assert config["temperature"] in (.5, 2., 8.)
        assert set(config["epochs"]) == set(FITTED)
        assert all(epoch in range(4, 81, 4) for epoch in config["epochs"].values())
    assert set(m["validation"]) == set(CONTROLS + FITTED)
    assert all(0. < x < math.inf for x in m["validation"].values())
    assert m["control"] == min(CONTROLS, key=m["validation"].get)
    return m["control"]


def audit(report):
    assert report["experiment"] == 2403 and report["synthetic"] is True
    assert report["steps"] == 112 and report["split"] in ("select", "sealed")
    assert report["axes"] == ["energy", "load", "overlap", "gap", "volume"]
    assert (vector(report["targetStd"], 5) >= .002).all()
    assert set(report["strength"]) == set(WINDOWS)
    assert all(0. <= s <= 1.000001 for s in report["strength"].values())
    selected = audit_lock(report)
    validation = report["split"] == "select"
    n = 24 if validation else 32
    assert report["evaluatedFamilies"] == n
    m = report["lock"]
    if validation:
        assert report["splitSha"] == m["manifests"]["select"]
        assert "allPassed" not in report and "checks" not in report
    else:
        assert m["unlock"] is True and report["splitSha"] not in m["manifests"].values()
        assert "allowSealed" not in report and "validationChecks" not in report
    scores, pairs = report["scores"], report["paired"]
    assert set(scores) == set(CONTROLS + FITTED) == set(report["seedScores"])
    assert set(pairs) == set(scores) - {"residual"}
    ids = np.random.default_rng(2403).integers(n, size=(10000, n))
    ours = vector(scores["residual"]["byFamily"], n)
    for name, item in scores.items():
        data = vector(item["byFamily"], n)
        assert (data > 0.).all()
        axes = vector(item["byAxis"], 5)
        assert set(item["windows"]) == set(WINDOWS)
        means = vector([item["windows"][key] for key in WINDOWS], 6)
        balanced = np.average(means, weights=[1, 1, 1, 1, 2, 2])
        values = vector(report["seedScores"][name], 1 if name in ("mean", "trace_ridge") else 3)
        for x in (item["balanced"], data.mean(), axes.mean()):
            assert math.isclose(balanced, x, rel_tol=1.e-10), name
        assert math.isclose(balanced, values.mean(), rel_tol=2.e-6), name
        if validation:
            assert abs(balanced - m["validation"][name]) < 1.e-5
        if name == "residual":
            continue
        gain = 100. * (1. - ours.sum() / data.sum())
        samples = 100. * (1. - ours[ids].sum(1) / data[ids].sum(1))
        assert math.isclose(gain, pairs[name]["gainPct"], abs_tol=1.e-8), name
        assert np.allclose(np.percentile(samples, [2.5, 97.5]), pairs[name]["ci95Pct"],
                           atol=1.e-8, rtol=0.), name
    gains = {k: 100. * (1. - v / scores[selected]["windows"][k])
             for k, v in scores["residual"]["windows"].items()}
    assert gains == report["windowGainsPct"]

    def bound(name):
        return pairs[name]["gainPct"] if validation else pairs[name]["ci95Pct"][0]

    checks = {"benefit": pairs[selected]["gainPct"] >= 5. and bound(selected) > 0.,
              "worstWindow": min(gains.values()) >= -2.,
              "earlyAndNoise": min(gains["change24"], gains["noise"]) >= 0.,
              "settledLossHelps": bound("no_loss") > 0.,
              "notWorseWithoutSharedControl": bound("no_prior") >= -2.,
              "notWorseThanGate2402": bound("gate2402") >= -2.,
              "cold": bool(vector(report["coldSpread"], 3).max() < 1.e-5)}
    if validation:
        assert checks == report["validationChecks"]
        assert all(checks.values()) is report["allowSealed"] is m["unlock"]
    else:
        assert checks == report["checks"] and all(checks.values()) is report["allPassed"]
    return selected, pairs[selected], checks


def verify(directory):
    validation = json.loads((directory / "validation-2403.json").read_text("utf8"))
    assert validation["split"] == "select"
    print("Verified validation:", audit(validation))
    path = directory / "result-2403.json"
    if path.exists():
        sealed = json.loads(path.read_text("utf8"))
        assert sealed["split"] == "sealed" and sealed["lock"] == validation["lock"]
        print("Verified independent held-out report:", audit(sealed))
    elif not validation["allowSealed"]:
        print("Stopped at validation. No held-out score.")
    else:
        print("Validation only; held-out result not available.")


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) > 2:
        raise SystemExit("Assertions required. Optional argument: directory with the reports.")
    verify(Path(sys.argv[1]) if len(sys.argv) == 2 else HERE)
