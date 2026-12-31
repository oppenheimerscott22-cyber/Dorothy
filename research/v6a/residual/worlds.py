"""Non-overlapping 2403 random streams, using the untouched 2402 generator."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "gate"))
import corpus as previous
import numpy as np

SPLIT = {key: range(24030000 + 1200 * i, 24030000 + 1200 * i + n)
         for i, (key, n) in enumerate(zip(("experts", "routing", "select", "sealed"),
                                         (96, 72, 24, 32)))}
T = previous.T
sha = previous.sha


def fingerprint():
    h = sha256(previous.sources().encode())
    for name in ("worlds.py", "PROTOCOL.md"):
        h.update((HERE / name).read_text("utf8").encode())
    return h.hexdigest()


def authorize(root):
    """Never unlock the final worlds without a positive validation decision."""
    report = json.loads((root / "validation-2403.json").read_text("utf8"))
    locked = (root / "weights" / "locked.json").read_bytes()
    selection = json.loads(locked)
    if not (report["allowSealed"] is True and report["split"] == "select"
            and selection == report["lock"] and selection["experiment"] == 2403
            and report["lockSha"] == sha256(locked).hexdigest()
            and selection["corpus"] == fingerprint() and all(report["validationChecks"].values())
            and selection["unlock"] is True):
        raise ValueError("No unlocked 2403 validation selection")


def build(root, group, workers):
    assert 1 <= workers <= 8 and not root.is_relative_to(previous.frozen.ROOT)
    if group == "sealed":
        authorize(root)
    directory = root / group
    directory.mkdir(parents=True, exist_ok=False)
    manifest = dict(source=fingerprint(), group=group, shared=previous.SHARED, length=T, files={})
    jobs = [(group, i, directory / f"{i}.npz") for i in SPLIT[group]]
    start = time.monotonic()
    with ProcessPoolExecutor(max_workers=workers, initializer=previous.frozen.setup) as pool:
        for n, (digest, name, uid) in enumerate(pool.map(previous.emit, jobs), 1):
            assert digest == manifest.setdefault("frozen", digest)
            manifest["files"][name] = uid
            if n % 12 == 0 or n == len(jobs):
                print(group, n, "/", len(jobs), round(time.monotonic() - start, 1), "s", flush=True)
    assert manifest["source"] == fingerprint()
    with (directory / "manifest.json").open("x", encoding="utf8", newline="\n") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")


def load(root, group, device):
    import torch
    from network import Batch
    if group == "sealed":
        authorize(root)
    folder = root / group
    meta = json.loads((folder / "manifest.json").read_text("utf8"))
    assert meta["group"] == group and meta["source"] == fingerprint()
    assert meta["shared"] == previous.SHARED and meta["length"] == T
    assert set(meta["files"]) == {f"{i}.npz" for i in SPLIT[group]}
    lives = []
    for i in SPLIT[group]:
        path = folder / f"{i}.npz"
        assert sha(path) == meta["files"][path.name]
        with np.load(path, allow_pickle=False) as archive:
            arrays = dict(archive)
        previous.validate(arrays, group, i)
        lives.append(arrays)
    batch = Batch(*(torch.from_numpy(np.concatenate([row[k] for row in lives])).to(device)
                    for k in ("x", "key", "y")))
    return batch, meta["frozen"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("group", choices=SPLIT)
    parser.add_argument("--workers", type=int, default=3)
    opts = parser.parse_args()
    if not __debug__:
        raise SystemExit("Assertions required.")
    build(opts.root.resolve(), opts.group, opts.workers)
