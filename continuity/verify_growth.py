"""Verify experiment 2001 from source; no tuning or edits to the sealed report."""
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from benchmark_growth import experiment


def gate(r):
    """V2_PROTOCOL.md, family-paired. Keep negative results in the report."""
    t = r["total"]
    assert r["experiment"] == 2001 and r["split"] == "holdout"
    assert t["trajectories"] == 72 and set(r["strata"]) == {"hidden", "context", "mixed", "variable"}
    assert r["baseline"] == "sensor_ridge"
    assert t["stable"]["improvement_pct"] >= 5 and r["stable_ci95"][0] > 0
    assert all(s["stable"]["improvement_pct"] >= -2 for s in r["strata"].values())
    assert t["switch30"]["personal"] <= t["switch30"][r["baseline"]]
    assert len(r["mirror_pp_ci95"]) == 2 and all(a > 0 for a, _ in r["mirror_pp_ci95"])
    assert 0 < t["probes"] <= 72*30
    assert min(t["holds"], t["flips"]) > .80*t["probes"]
    assert t["noise_use_pct"] < 1


def run():
    stored = json.loads((HERE/"evidence"/"growth-2001.json").read_text("utf8"))
    expected = stored["holdout"]
    assert stored["validation"]["best_observed_control"] == expected["baseline"] == "sensor_ridge"
    gate(expected)
    replay = experiment("holdout", "sensor_ridge")
    gate(replay)
    assert list(replay["seeds"]) == expected["seeds"]
    for key in ("plasticity_sha256", "benchmark_growth_sha256", "families"):
        assert replay[key] == expected[key], key
    # Different CPU math libraries may not yield identical last digits.
    a, b = replay["total"], expected["total"]
    for key in ("stable", "switch30", "switch_end"):
        for column in ("sensor_ridge", "personal"):
            assert abs(a[key][column]-b[key][column]) < 1e-5, (key, column)
    for key in ("probes", "holds", "flips", "unrecovered"):
        assert a[key] == b[key], key
    print("PASS: V2 frozen replay", json.dumps(a, allow_nan=False))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("validation requires assertions")
    run()
