"""Read-only independent R6404 checks; no Torch or product modules required."""
import argparse
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from public_view import aggregate, verify_aggregate

CASES = ["steady", "sparse", "clock", "channel", "break", "noise"]
SEEDS = [311, 547, 823]
GRID = [(3, 1), (8, 8), (12, 3), (24, 2), (30, 8)]
STATIC = ["mean", "personal", "sma4", "sma12", "ridge", "state",
          "recent3", "cue3", "cue36", "clock36", "rls16", "rls64"]
BASES = STATIC + [f"adaptive_{h}_{s}" for h, s in GRID]
NAMES = BASES + ["guard", "raw", "long_only", "short_only"]


def canonical(d):
    return sha256((json.dumps(d, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()).hexdigest()


def verified(path, digest):
    assert sha256(path.read_bytes()).hexdigest() == digest, path
    if path.suffix == ".json":
        return json.loads(path.read_text("utf8"))
    with np.load(path, allow_pickle=False) as fields:
        return dict(fields)


def check_table(r):
    assert r["experiment"] == 6404 and r["simulated"] is True
    assert r["split"] in ("validation", "sealed")
    val = r["split"] == "validation"
    n = 24 if val else 32
    assert r["families"] == n and r["steps"] == 84
    assert r["axes"] == ["energy", "load", "overlap", "gap", "volume"]
    assert (r["plannedTransitions"], r["eligible"], r["unconfirmed"], r["terminalCensored"]) == (
        n * 504, n * 448, n * 56, n * 6)
    lock = r["lock"]
    reg = lock["registration"]
    if "summaryFormat" in r:
        verify_aggregate(r)
    else:
        assert r["lockSha"] == canonical(lock)
        assert 0 <= lock["peakGpuBytes"] <= lock["gpuLimitBytes"]
    assert lock["registrationSha"] == canonical(reg)
    assert reg["seeds"] == SEEDS and reg["experiment"] == 6404 and reg["shared"] == 40202627
    assert reg["split"] == {"state": list(range(72)), "head": list(range(100, 160)),
                            "validation": list(range(200, 224)), "sealed": list(range(300, 332))}
    assert reg["steps"] == 84 and lock["personal"] == 2270
    assert lock["statePairs"] == 5376 and lock["headPairs"] == 4480
    assert lock["stateParameters"] == 2453 and lock["headParameters"] == 9413
    assert set(reg["source"]) == {"PROTOCOL.md", "world.py", "learn.py", "trial.py", "score.py"}
    for name, digest in reg["source"].items():
        assert sha256((HERE / name).read_text("utf8").encode()).hexdigest() == digest, name
    assert set(lock["weights"]) == {"scale.npz"} | {
        f"{name}-{seed}.npz" for seed in SEEDS for name in ("state", "head")}
    scores = r["scores"]
    control = lock["control"]
    assert r["control"] == control and set(scores) == set(NAMES)
    if val:
        assert min(BASES, key=lambda k: scores[k]["loss"]) == control
        assert r["splitSha"] == lock["manifests"]["validation"]
        assert "allPassed" not in r
    else:
        assert lock["allowSealed"] and r["splitSha"] not in lock["manifests"].values()
        assert "allowSealed" not in r
    sample = np.random.default_rng(6404).integers(n, size=(10000, n))
    a = np.asarray(scores["guard"]["byFamily"])
    for key, series in scores.items():
        assert list(series["byEnv"]) == CASES and series["delayCount"] == 3 * n
        assert 7. <= series["delayMean"] <= 31. and 0 <= series["unresolved"] <= 3 * n
        assert set(series["windows"]) == {"break1", "break24", "break30", "channel1", "channel30"}
        for seq, size in ((series["byFamily"], n), (series["bySeed"], 3),
                          (series["byAxis"], 5), (list(series["byEnv"].values()), 6)):
            assert len(seq) == size and all(math.isfinite(x) and x >= 0. for x in seq)
            assert math.isclose(float(np.mean(seq)), series["loss"], rel_tol=1.e-10)
        if key != "guard":
            b = np.asarray(series["byFamily"])
            draws = 100. * (1. - a[sample].mean(1) / b[sample].mean(1))
            pair = r["comparisons"][key]
            assert abs(pair["gainPct"] - 100. * (1. - a.sum() / b.sum())) < 1.e-8
            np.testing.assert_allclose(np.percentile(draws, [2.5, 97.5]), pair["ci95Pct"],
                                       atol=1.e-8, rtol=0.)
    ours, default = scores["guard"], scores[control]
    for item, key in (("byEnv", "envGainsPct"), ("windows", "windowGainsPct")):
        expected = {k: 100. * (1. - v / default[item][k]) for k, v in ours[item].items()}
        assert r[key] == expected
    counts = r["decisionCounts"]
    for name in ["all", *CASES]:
        z = counts[name]
        assert z["active"] + z["abstain"] == z["evaluated"] == n * 3 * (
            448 if name == "all" else (28 if name == "sparse" else 84))
        assert z["activatedRate"] == z["active"] / z["evaluated"]
        assert 0 <= z["helpful"] + z["harmful"] <= z["active"]
        assert 0 <= z["vetoWithdrawals"] <= z["withdrawals"] <= z["abstain"]
        assert (z["activeLoss"] is None) == (z["active"] == 0)
    for field in ("active", "abstain", "withdrawals", "harmful", "helpful", "vetoed"):
        assert counts["all"][field] == sum(counts[k][field] for k in CASES)
    g = r["comparisons"][control]
    raw = r["comparisons"]["raw"]
    a = r["audit"]
    assert a["removedEvidence"] == n * 6 * 3
    good = all(a[k] == 0 for k in ("invalidPredictions", "disableMismatch", "rebuildMismatch", "leakage"))
    checks = dict(benefit=g["gainPct"] >= 5. and (val or g["ci95Pct"][0] > 0.),
                  environments=min(r["envGainsPct"].values()) >= -2.,
                  noise=r["envGainsPct"]["noise"] >= 0.,
                  reverse=min(r["windowGainsPct"][k] for k in ("break24", "break30")) >= 0.,
                  noiseRate=counts["noise"]["activatedRate"] <= .20,
                  delay=ours["delayMean"] <= default["delayMean"] + 1.,
                  unrecovered=ours["unresolved"] <= default["unresolved"] + 3,
                  rawNoninferior=(raw["gainPct"] if val else raw["ci95Pct"][0]) >= -2.,
                  integrity=good and a["sharedPrefixDelta"] < 1.e-8)
    assert checks == r["checks"]
    if val:
        assert all(checks.values()) is r["allowSealed"] is lock["allowSealed"]
    else:
        assert all(checks.values()) is r["allPassed"]
    kind = "public digest" if "summaryFormat" in r else "training lock"
    print(r["split"], "verified", kind, "population, ranks, intervals and thresholds:", control, g, checks)


def load_arrays(r, root):
    lock = r["lock"]
    assert verified(root / "registration.json", lock["registrationSha"]) == lock["registration"]
    for part, digest in lock["manifests"].items():
        info = verified(root / part / "manifest.json", digest)
        assert info["frozen"] == lock["frozen"]
    split = root / r["split"]
    manifest = verified(split / "manifest.json", r["splitSha"])
    ids = lock["registration"]["split"][r["split"]]
    assert manifest["frozen"] == lock["frozen"] and manifest["pairs"] == r["eligible"]
    rows = [verified(split / f"{i}.npz", manifest["files"][f"{i}.npz"]) for i in ids]
    data = {key: np.concatenate([x[key] for x in rows]) for key in rows[0]}
    weights = {name: verified(root / "weights" / name, h) for name, h in lock["weights"].items()}
    stats = verified(root / f"raw-{r['split']}.npz", r["rawSha"])
    return data, weights, stats


def audit_detail(r, data, stats):
    n = r["families"]
    declared = np.arange(84)[None] < np.tile([84, 28, 84, 84, 84, 84], n)[:, None]
    np.testing.assert_array_equal(data["valid"], declared)
    np.testing.assert_array_equal(stats["valid"], declared)
    ids = r["lock"]["registration"]["split"][r["split"]]
    for name in NAMES:
        values = stats[name]
        assert values.shape == (3, n * 6, 84, 5)
        assert np.isfinite(values).all() and (values >= 0.).all()
        assert not values[:, ~declared].any()
        summary = r["scores"][name]
        per = np.stack([values[:, i, take].mean(1) for i, take in enumerate(declared)], axis=1)
        parts = per.reshape(3, n, 6, 5)
        for observed, expected in ((parts.mean((1, 2, 3)), summary["bySeed"]),
                                   (parts.mean((0, 2, 3)), summary["byFamily"]),
                                   (parts.mean((0, 1, 2)), summary["byAxis"]),
                                   (parts.mean((0, 1, 3)), list(summary["byEnv"].values()))):
            np.testing.assert_allclose(observed, expected, rtol=1.e-10)
        windows = {k: [] for k in summary["windows"]}
        delays = []
        for i, family in enumerate(ids):
            start = int(np.random.default_rng([6404, 0, family]).choice([36, 40, 44]))
            for seed in range(3):
                for key in windows:
                    j = 4 if key.startswith("break") else 3
                    duration = int(key[5:] if j == 4 else key[7:])
                    windows[key].append(values[seed, i*6+j, start:start+duration].mean())
                path = values[seed, i*6+4]
                target = path[start-18:start].mean() * 1.1
                prev = False
                delay = 31
                for t in range(6, 31):
                    hit = path[start+t-6:start+t].mean() <= target
                    if prev and hit:
                        delay = t
                        break
                    prev = hit
                delays.append(delay)
        assert summary["unresolved"] == delays.count(31)
        assert summary["delayMean"] == float(np.mean(delays))
        for k, v in windows.items():
            assert abs(summary["windows"][k] - np.mean(v)) < 1.e-10
    for name, info in r["decisionCounts"].items():
        selected = declared.copy()
        if name != "all":
            selected[np.arange(n * 6) % 6 != CASES.index(name)] = False
        yes = selected[None] & stats["active"]
        no = selected[None] & ~stats["active"]
        a = stats["guard"].mean(-1)
        b = stats[r["control"]].mean(-1)
        q = stats["raw"].mean(-1)
        assert info["active"] == int(yes.sum()) and info["vetoed"] == int((selected[None] & stats["veto"]).sum())
        assert info["harmful"] == int((a[yes] > b[yes]).sum())
        assert info["helpful"] == int((a[yes] < b[yes]).sum())
        for k, source, mask in (("activeLoss", a, yes), ("controlOnActive", b, yes),
                                ("abstainLoss", a, no), ("rawOnAbstain", q, no)):
            assert info[k] == (float(source[mask].mean()) if mask.any() else None)
    print("Verified all raw positions, windows, withdrawals and recovery denominators.")


def audit_csv(report, table):
    with table.open("r", encoding="utf8", newline="") as f:
        rows = list(csv.DictReader(f))
    n, split = report["families"], report["split"]
    assert len(rows) == n * 6 * len(SEEDS)
    ids = report["lock"]["registration"]["split"][split]
    wanted = {(f, env, seed) for f in ids for env in CASES for seed in SEEDS}
    assert {(int(row["synthetic_world"]), row["branch"], int(row["seed"])) for row in rows} == wanted
    for row in rows:
        assert row["split"] == split and row["control"] == report["control"]
        assert int(row["eligible"]) == (28 if row["branch"] == "sparse" else 84)
        assert int(row["active"]) + int(row["abstain"]) == int(row["eligible"])
    counts = report["decisionCounts"]["all"]
    for field, label in (("active", "active"), ("abstain", "abstain"),
                         ("vetoes", "vetoed"), ("incorrect_interventions", "harmful"),
                         ("withdrawals", "withdrawals")):
        assert sum(int(row[field]) for row in rows) == counts[label]
    for field, name in (("control_loss", report["control"]), ("guard_loss", "guard"),
                        ("ungated_loss", "raw"), ("short_only_loss", "short_only"),
                        ("long_only_loss", "long_only")):
        expected = report["scores"][name]
        for env in CASES:
            mean = np.mean([float(r[field]) for r in rows if r["branch"] == env])
            assert math.isclose(mean, expected["byEnv"][env], rel_tol=1.e-10)
    print("Verified CSV:", len(rows), "trajectory-seed rows.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reports", type=Path, nargs="?", default=HERE / "reports")
    ap.add_argument("--data", type=Path, help="Optional local raw arrays for independent sequential audit")
    args = ap.parse_args()
    if not __debug__:
        raise SystemExit("Assertions required.")
    val = json.loads((args.reports / "validation.json").read_text("utf8"))
    assert val["split"] == "validation"
    checks = [val]
    result = args.reports / "sealed.json"
    if result.exists():
        sealed = json.loads(result.read_text("utf8"))
        assert sealed["split"] == "sealed" and sealed["lock"] == val["lock"]
        checks.append(sealed)
    for report in checks:
        check_table(report)
        table = args.reports / (report["split"] + ".csv")
        if table.is_file():
            audit_csv(report, table)
        if args.data is not None:
            if "summaryFormat" in report:
                complete = json.loads((args.data / (report["split"] + ".json")).read_text("utf8"))
                assert aggregate(complete) == report
                print("Original lock and redacted summary correspond.")
            data, weights, stats = load_arrays(report, args.data)
            audit_detail(report, data, stats)
            from online import verify
            verify(report, data, weights, stats)
    if not val["allowSealed"]:
        if args.data is not None:
            assert not (args.data / "sealed").exists()
        print("Validation stop confirmed; no independent hold-out.")
    elif not result.exists():
        print("Validation only. Independent hold-out not yet reported.")


if __name__ == "__main__":
    main()
