"""R6404 isolated train, select, stop-or-seal and replay CLI. Run from the source repo."""
import argparse
import os
from pathlib import Path
import sys

for key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[key] = "1"
os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np

import world
import learn
import score


def archive(path, fields):
    with path.open("xb") as f:
        np.savez(f, **fields)


def restore(path):
    with np.load(path, allow_pickle=False) as data:
        return dict(data)


def train(root, device):
    import torch
    if (root / "sealed").exists() or (root / "weights").exists():
        raise ValueError("No refitting the same run")
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32 = False
    if device == "cuda":
        torch.cuda.set_per_process_memory_fraction(.20)
    first, frozen = world.load(root, "state")
    second, frozen2 = world.load(root, "head")
    assert frozen == frozen2
    folder = root / "weights"
    folder.mkdir(exist_ok=False)
    scales = learn.fit_constants(first)
    archive(folder / "scale.npz", scales)
    x, y = learn.normalize(first, scales)
    for seed in world.SEEDS:
        m = learn.fit_network(x, y, first["valid"], seed, False, device)
        archive(folder / f"state-{seed}.npz", m)
        u, residual = learn.candidate_features(second, scales, m)
        h = learn.fit_network(u, residual, second["valid"], seed, True, device)
        archive(folder / f"head-{seed}.npz", h)
        print("fit complete", seed, flush=True)
    meta = dict(registration=world.source_lock(), registrationSha=world.sha(root / "registration.json"),
                manifests={k: world.sha(root / k / "manifest.json") for k in ("state", "head", "validation")},
                weights={p.name: world.sha(p) for p in sorted(folder.glob("*.npz"))},
                frozen=frozen, personal=2270, stateParameters=sum(v.size for v in m.values()),
                headParameters=sum(v.size for v in h.values()), targetStd=scales["sy"].tolist(),
                statePairs=int(first["valid"].sum()), headPairs=int(second["valid"].sum()),
                numpy=np.__version__, torch=str(torch.__version__), device=device,
                peakGpuBytes=int(torch.cuda.max_memory_allocated()) if device == "cuda" else 0,
                gpuLimitBytes=int(.20 * torch.cuda.get_device_properties(0).total_memory)
                if device == "cuda" else 0)
    assert meta["peakGpuBytes"] <= meta["gpuLimitBytes"]
    result = evaluate(root, "validation", meta, False)
    meta.update(control=result["control"], allowSealed=result["allowSealed"])
    world.save(folder / "locked.json", meta)
    result.update(lock=meta, lockSha=world.sha(folder / "locked.json"))
    world.save(root / "validation.json", result)
    return result


def audit_future(data, scales, state, head, pred, truth, control):
    # A later observation, and the *current* target, cannot change this decision.
    before = {k: v[:6].copy() for k, v in data.items()}
    t = 16
    before["x"][:, t + 1:] *= -.75
    before["y"][:, t:] = .3
    before["token"][:, t + 1:] = 1.
    before["hour"][:, t + 1:] = 4.
    before["channel"][:, t + 1:] = 1.
    after, y = learn.proposals(before, scales, state, head)
    old, a, _, _ = learn.choose(pred[control][:6], pred["raw"][:6], truth[:6], before["valid"])
    new, b, _, _ = learn.choose(after[control], after["raw"], y, before["valid"])
    issues = int(np.count_nonzero(a[:, :t+1] != b[:, :t+1]))
    for p, q in [(old, new)] + [(pred[k][:6], after[k]) for k in after]:
        issues += int(np.count_nonzero(np.abs(p[:, :t+1] - q[:, :t+1]) > 1.e-8))
    return issues


def evaluate(root, group, meta, replay):
    folder = root / "weights"
    assert meta["registration"] == world.source_lock()
    assert meta["registrationSha"] == world.sha(root / "registration.json")
    assert all(world.sha(root / k / "manifest.json") == digest for k, digest in meta["manifests"].items())
    assert all(world.sha(folder / file) == digest for file, digest in meta["weights"].items())
    assert meta["numpy"] == np.__version__
    data, frozen = world.load(root, group)
    assert frozen == meta["frozen"]
    valid = data["valid"]
    scales = restore(folder / "scale.npz")
    models, predictions = [], []
    for seed in world.SEEDS:
        models.append((restore(folder / f"state-{seed}.npz"), restore(folder / f"head-{seed}.npz")))
        pred, truth = learn.proposals(data, scales, *models[-1])
        predictions.append(pred)
    arrays = {name: np.stack([(p[name] - truth) ** 2 for p in predictions])
              for name in (*learn.CONTROLS, "raw")}
    if group == "validation":
        control = min(learn.CONTROLS, key=lambda k: score.summaries(arrays[k], valid, group)["loss"])
        assert control == meta.get("control", control)
    else:
        control = meta["control"]
    arrays["valid"] = valid
    active, veto, margins, forecasts = [], [], [], []
    audits = dict(disableMismatch=0, rebuildMismatch=0, leakage=0, invalidPredictions=0,
                  sharedPrefixDelta=0., removedEvidence=0, changedAfterRemoval=0)
    for pred, networks in zip(predictions, models):
        audits["leakage"] += audit_future(data, scales, *networks, pred, truth, control)
        b, q = pred[control], pred["raw"]
        forecast, decisions, stop, signal = learn.choose(b, q, truth, valid)
        disabled = learn.choose(b, q, truth, valid, enabled=False)[0]
        audits["disableMismatch"] += int(np.count_nonzero(b != disabled))
        audits["invalidPredictions"] += int(np.count_nonzero(~np.isfinite(forecast)))
        # Revoke one completed calibration item. Underlying events remain intact.
        changed = valid.copy()
        ix = (valid.sum(1) // 3).astype(int)
        changed[np.arange(len(ix)), ix] = 0.
        revoke = learn.decide(signal, changed)[0]
        earlier = np.arange(world.N)[None] <= ix[:, None]
        compare = (decisions != revoke) & valid.astype(bool)
        audits["removedEvidence"] += len(ix)
        audits["leakage"] += int((compare & earlier).sum())
        audits["changedAfterRemoval"] += int((compare & ~earlier).sum())
        changed[np.arange(len(ix)), ix] = 1.
        restored = learn.choose(b, q, truth, changed)[0]
        audits["rebuildMismatch"] += int(np.count_nonzero(restored != forecast))
        for i, family in enumerate(world.GROUPS[group]):
            cut = world.boundary(family)
            for z in (forecast, b, q, decisions.astype(float)):
                diff = z[6*i, :cut+1] - z[6*i+4, :cut+1]
                cold = z[6*i:6*i+6, 0] - z[6*i, 0]
                audits["sharedPrefixDelta"] = max(audits["sharedPrefixDelta"],
                                                   float(np.abs(diff).max()), float(np.abs(cold).max()))
        active.append(decisions)
        veto.append(stop)
        margins.append(signal)
        forecasts.append(forecast)
    arrays.update(active=np.stack(active), veto=np.stack(veto), margin=np.stack(margins),
                  guard=(np.stack(forecasts) - truth) ** 2)
    for mode in ("long_only", "short_only"):
        arrays[mode] = np.stack([(learn.choose(p[control], p["raw"], truth, valid, mode)[0]
                                  - truth) ** 2 for p in predictions])
    # Padding must not count toward any metric or represent pseudo-observations.
    for name in (*learn.CONTROLS, *learn.SELECTION):
        arrays[name] *= valid[None, :, :, None]
    for name in ("active", "veto", "margin"):
        arrays[name][:, valid == 0] = 0
    report = score.compare(arrays, group, control, audits)
    record = root / f"raw-{group}.npz"
    if replay:
        earlier = restore(record)
        assert set(earlier) == set(arrays)
        assert all(np.array_equal(array, earlier[key]) for key, array in arrays.items())
    else:
        archive(record, arrays)
    report.update(rawSha=world.sha(record), splitSha=world.sha(root / group / "manifest.json"))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("action", choices=("register", *world.GROUPS, "fit", "replay-validation",
                                          "evaluate", "replay"))
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    root = args.data.resolve()
    if (not __debug__ or root.is_relative_to(world.REPO) or root.is_relative_to(world.HERE)
            or world.HERE.is_relative_to(root)):
        raise SystemExit("Use assertions, repository cwd, and a separate external data directory.")
    if args.action == "register":
        root.mkdir(parents=True, exist_ok=True)
        if any(root.iterdir()):
            raise ValueError("Select a fresh external workspace")
        world.save(root / "registration.json", world.source_lock())
        print("REGISTERED", world.sha(root / "registration.json"))
        return
    world.budget(root)
    if args.action in world.GROUPS:
        world.build(root, args.action, args.workers)
        return
    if args.action == "fit":
        result = train(root, args.device)
    else:
        locked = root / "weights" / "locked.json"
        meta = world.read(locked)
        group = "validation" if args.action == "replay-validation" else "sealed"
        destination = root / f"{group}.json"
        replay = args.action != "evaluate"
        if not replay and destination.exists():
            raise ValueError("Already evaluated; use replay.")
        result = evaluate(root, group, meta, replay)
        result.update(lock=meta, lockSha=world.sha(locked))
        if replay:
            assert result == world.read(destination)
            print("EXACT REPLAY", world.sha(destination))
        else:
            world.save(destination, result)
    print("LOCK", result["lockSha"], "baseline", result["control"])
    print(result["comparisons"][result["control"]], result["envGainsPct"])
    print("checks", result["checks"], "scratch", world.budget(root), "bytes")


if __name__ == "__main__":
    main()
