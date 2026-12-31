"""Write compact public trajectory aggregates to stdout. No original inputs."""
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
from audit import CASES, SEEDS, check_table, load_arrays


def rows(root, split):
    report = json.loads((root / f"{split}.json").read_text("utf8"))
    # Verification prints to stdout, so keep the table explicitly separate.
    import contextlib
    with contextlib.redirect_stdout(sys.stderr):
        check_table(report)
    _, _, raw = load_arrays(report, root)
    ids = report["lock"]["registration"]["split"][split]
    control = report["control"]
    yield ["split", "synthetic_world", "branch", "seed", "eligible", "active", "abstain",
           "incorrect_interventions", "vetoes", "withdrawals", "control", "control_loss",
           "guard_loss", "ungated_loss", "long_only_loss", "short_only_loss"]
    for pos, world in enumerate(ids):
        for i, branch in enumerate(CASES):
            row = pos * 6 + i
            valid = raw["valid"][row].astype(bool)
            for j, seed in enumerate(SEEDS):
                active = raw["active"][j, row, valid]
                veto = raw["veto"][j, row, valid]
                a, b = [raw[k][j, row, valid].mean(-1) for k in ("guard", control)]
                losses = [raw[k][j, row, valid].mean()
                          for k in (control, "guard", "raw", "long_only", "short_only")]
                yield [split, world, branch, seed, int(valid.sum()), int(active.sum()),
                       int((~active).sum()), int(((a > b) & active).sum()), int(veto.sum()),
                       int((active[:-1] & ~active[1:]).sum()), control, *map(float, losses)]


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3 or sys.argv[2] not in ("validation", "sealed"):
        raise SystemExit("Usage: tables.py DATA validation|sealed")
    csv.writer(sys.stdout, lineterminator="\n").writerows(rows(Path(sys.argv[1]), sys.argv[2]))
