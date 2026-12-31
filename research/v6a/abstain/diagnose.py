"""Exploratory failure localization after scoring. No re-training or model selection."""
import json
from pathlib import Path
import sys
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import verified, CASES


def diagnostic(root):
    report = json.loads((root / "validation.json").read_text("utf8"))
    raw = verified(root / "raw-validation.npz", report["rawSha"])
    active = raw["active"]
    a = raw["guard"].mean(-1)
    b = raw[report["control"]].mean(-1)
    ids = report["lock"]["registration"]["split"]["validation"]
    cuts = np.array([np.random.default_rng([6404, 0, i]).choice([36, 40, 44]) for i in ids])
    output = dict(descriptiveOnly=True, split="validation", validationRaw=report["rawSha"])
    for label in ("break", "channel"):
        k = CASES.index(label)
        windows = {}
        times = np.arange(active.shape[-1])[None, :] - cuts[:, None]
        for name, start, end in (("before", -12, -1), ("first", 0, 0), ("nextFive", 1, 5),
                                 ("next24", 6, 29), ("after30", 30, 84)):
            mask = np.broadcast_to((times >= start) & (times <= end), active[:, k::6].shape)
            fired = active[:, k::6] & mask
            errors = a[:, k::6] - b[:, k::6]
            windows[name] = dict(positions=int(mask.sum()), active=int(fired.sum()),
                                 harmful=int((errors[fired] > 0.).sum()),
                                 excess=float(errors[mask].mean()))
        row = np.arange(len(ids)) * 6
        initial = active[:, row+k, cuts]
        windows["sameDecisionAsSteady"] = int((initial == active[:, row, cuts]).sum())
        windows["withdrawnImmediatelyAfterFirst"] = int(
            (initial & ~active[:, row+k, cuts+1]).sum())
        output[label] = windows
    k = CASES.index("noise")
    fired = active[:, k::6]
    output["noise"] = dict(families=len(ids), touched=int(fired.any((0, 2)).sum()),
                           worsened=int(((a[:, k::6] - b[:, k::6]).mean((0, 2)) > 0.).sum()))
    return output


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Expected the local data directory.")
    print(json.dumps(diagnostic(Path(sys.argv[1])), ensure_ascii=False, allow_nan=False, indent=2))
