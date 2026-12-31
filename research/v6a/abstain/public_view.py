"""R6404 publication transform. Only aggregate scores and reproducibility digests."""
import hashlib
import json
from pathlib import Path
import sys

VERSION = "R6404.aggregate.1"
LOCAL_ONLY = ("device", "torch", "numpy", "gpuLimitBytes", "peakGpuBytes")


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    return hashlib.sha256(raw.encode()).hexdigest()


def aggregate(full):
    if full["experiment"] != 6404 or not full["simulated"] or "summaryFormat" in full:
        raise ValueError("Expected an original synthetic R6404 report")
    if digest(full["lock"]) != full["lockSha"]:
        raise ValueError("Damaged training lock")
    brief = json.loads(json.dumps(full, allow_nan=False))
    lock = brief["lock"]
    brief["withinGpuBudget"] = 0 <= lock["peakGpuBytes"] <= lock["gpuLimitBytes"]
    for k in LOCAL_ONLY:
        del lock[k]
    del brief["worstInterventions"]
    # Keep the original lock fingerprint as a reference, not as a claim that
    # the redacted lock itself is byte-for-byte equal to the private original.
    brief["summaryFormat"] = VERSION
    brief["aggregateSha"] = digest(brief)
    return brief


def verify_aggregate(report):
    record = dict(report)
    checksum = record.pop("aggregateSha")
    assert record["summaryFormat"] == VERSION and record["withinGpuBudget"] is True
    assert not (set(record["lock"]) & set(LOCAL_ONLY)) and "worstInterventions" not in record
    assert len(bytes.fromhex(record["lockSha"])) == 32
    assert digest(record) == checksum


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: public_view.py PATH_TO_ORIGINAL_REPORT")
    data = json.loads(Path(sys.argv[1]).read_text("utf8"))
    print(json.dumps(aggregate(data), ensure_ascii=False, indent=2, allow_nan=False))
