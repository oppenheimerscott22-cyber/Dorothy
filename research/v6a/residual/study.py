"""V6A.3 independent residual experiment, including validation stop and locked replay."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
import worlds
import experiment as previous
import numpy as np
import torch
from network import Scale, normalize
from router import Predictions, Router, choose, context, exponential
from correction import Correction, Evidence, MODES, prepare
from worlds import SPLIT, T, sha

SEEDS = (137, 269, 521)
CONTROLS = previous.BASELINES
LABELS = CONTROLS + ("gate2402",) + MODES


def code():
    result = previous.lock()
    result.update({"residual/" + name: sha256((HERE / name).read_text("utf8").encode()).hexdigest()
                   for name in ("study.py", "correction.py", "worlds.py", "PROTOCOL.md")})
    return result


def section(group, device):
    assert group in ("select", "sealed")
    steps = torch.arange(T, device=device)
    cuts = torch.tensor([worlds.previous.cut(f) for f in SPLIT[group]], device=device)
    result = []
    for j, label, offset, span in ((0, "stable", 0, 48), (1, "mirror", 0, 48),
                                   (2, "change24", 0, 24), (2, "later24", 24, 24),
                                   (3, "noise", 0, 48), (4, "rename", 0, 48)):
        k = steps[None] - cuts[:, None] - offset
        inside = (k >= 0) & (k < span)
        assert bool((inside.sum(1) == span).all())
        result.append((label, j, inside.float() / span))
    return result


def train_one(mode, r, truth, v, target, mask, seed):
    assert not any(x.requires_grad for x in r)
    torch.manual_seed(seed + 1000)
    model = Correction(mode).to(truth.device)
    opt = torch.optim.AdamW(model.parameters(), lr=.006, weight_decay=.01, foreach=False)
    rng = torch.Generator().manual_seed(seed + 2000)
    best = None
    for epoch in range(1, 81):
        for indices in torch.randperm(len(truth), generator=rng).split(18):
            take = indices.to(truth.device)
            data = Evidence(*(x.index_select(0, take) for x in r))
            forecast = model(data).forecast
            loss = (forecast - truth.index_select(0, take)).square().mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True,
                                           foreach=False)
            opt.step()
        if epoch % 4 == 0:
            with torch.no_grad():
                score = previous.measure((model(v).forecast - target).square(), mask)
                assert np.isfinite(score)
                if best is None or score < best[0]:
                    best = (score, epoch, previous.snapshot(model))
    return best


def fit(root, device):
    if (root / "sealed").exists():
        raise ValueError("Never fit after generating held-out families.")
    train, frozen = worlds.load(root, "experts", device)
    route, frozen2 = worlds.load(root, "routing", device)
    select, frozen3 = worlds.load(root, "select", device)
    assert frozen == frozen2 == frozen3
    folder = root / "weights"
    folder.mkdir(exist_ok=False)
    scale = Scale.fit(train)
    np.savez(folder / "scale.npz", **{k: v.cpu().numpy() for k, v in scale._asdict().items()})
    params = {m: sum(p.numel() for p in Correction(m).parameters()) for m in MODES}
    params.update(predictors=sum(p.numel() for p in Predictions().parameters()),
                  gate2402=sum(p.numel() for p in Router().parameters()))
    meta = dict(experiment=2403, code=code(), frozen=frozen, corpus=worlds.fingerprint(),
                shared=worlds.previous.SHARED, device=str(device), torch=str(torch.__version__),
                numpy=np.__version__, seeds=list(SEEDS), parameters=params, settings=[],
                manifests={k: sha(root / k / "manifest.json") for k in ("experts", "routing", "select")})
    mask = section("select", device)
    target = normalize(select, scale)[1]
    truth = normalize(route, scale)[1]
    val, penalty, ridge = previous.ridge_fit(train, select, scale, mask)
    np.savez(folder / "ridge.npz", weights=ridge.cpu().numpy())
    meta["ridgePenalty"] = penalty
    chosen = {name: [] for name in LABELS}
    chosen["trace_ridge"].append(val)
    chosen["mean"].append(previous.measure(target.square(), mask))

    def score(pred):
        return previous.measure((pred - target).square(), mask)

    for seed in SEEDS:
        predictor = previous.fit_predictions(train, scale, seed)
        np.savez(folder / f"predict-{seed}.npz", **previous.snapshot(predictor))
        r, v = predictor(route, scale), predictor(select, scale)
        for j, label in enumerate(previous.NAMES):
            chosen[label].append(score(v.prediction[..., j]))
        fixed = previous.fixed_blend(r, truth)
        np.savez(folder / f"constant-{seed}.npz", logits=fixed.cpu().numpy())
        chosen["constant"].append(score(choose(*v, fixed)[0]))
        best, decay, temperature = min((score(exponential(v, target, half, temp)), half, temp)
                                       for half, temp in previous.GRID)
        chosen["adaptive"].append(best)
        setting = dict(seed=seed, decay=decay, temperature=temperature, epochs={})
        for name in ("gate2402", *MODES):
            if name == "gate2402":
                best, epoch, state = previous.fit_router("gate", context(r, route, scale), truth,
                                                         context(v, select, scale), target, mask, seed)
            else:
                best, epoch, state = train_one(name, prepare(r, route, scale, name), truth,
                                                prepare(v, select, scale, name), target, mask, seed)
            np.savez(folder / f"{name}-{seed}.npz", **state)
            chosen[name].append(best)
            setting["epochs"][name] = epoch
        meta["settings"].append(setting)
        print("validation", seed, setting, {k: round(v[-1], 6) for k, v in chosen.items()}, flush=True)
    meta["validation"] = {k: float(np.mean(v)) for k, v in chosen.items()}
    meta["control"] = min(CONTROLS, key=meta["validation"].get)
    meta["files"] = {f.name: sha(f) for f in sorted(folder.glob("*.npz"))}
    assert code() == meta["code"]
    result = evaluate(root, device, "select", meta)
    meta["unlock"] = result["allowSealed"]
    previous.save(folder / "locked.json", meta)
    result.update(lock=meta, lockSha=sha(folder / "locked.json"))
    previous.save(root / "validation-2403.json", result)
    return result


def paired(gate, control):
    a = np.asarray(gate["byFamily"])
    b = np.asarray(control["byFamily"])
    assert a.shape == b.shape and len(a) in (24, 32) and np.all(b > 0.)
    ids = np.random.default_rng(2403).integers(len(a), size=(10000, len(a)))
    draws = 100. * (1. - a[ids].mean(1) / b[ids].mean(1))
    return dict(gainPct=float(100. * (1. - a.mean() / b.mean())),
                ci95Pct=np.percentile(draws, [2.5, 97.5]).tolist())


def checks(pairs, control, window_gain, cold, validation):
    def edge(key):
        pair = pairs[key]
        return pair["gainPct"] if validation else pair["ci95Pct"][0]

    return dict(benefit=pairs[control]["gainPct"] >= 5. and edge(control) > 0.,
                worstWindow=min(window_gain.values()) >= -2.,
                earlyAndNoise=min(window_gain["change24"], window_gain["noise"]) >= 0.,
                settledLossHelps=edge("no_loss") > 0.,
                notWorseWithoutSharedControl=edge("no_prior") >= -2.,
                cold=max(cold) < 1.e-5,
                notWorseThanGate2402=edge("gate2402") >= -2.)


def check_prefix(result, data, group):
    for tensor in (result.forecast, result.strength, result.alternative_mix):
        rows = tensor.reshape(len(SPLIT[group]), 5, T, -1)
        for i, family in enumerate(SPLIT[group]):
            t = worlds.previous.cut(family)
            for branch, stop in ((2, t + 1), (4, t)):
                assert torch.allclose(rows[i, 0, :stop], rows[i, branch, :stop], rtol=0., atol=2.e-5)
    p = result.forecast.view(-1, 5, T, 5)
    assert torch.equal(result.forecast[:, :4], data.baseline[:, :4])
    assert (result.forecast - data.baseline).abs().max() <= 2.00001
    alpha = result.alternative_mix
    assert torch.allclose(alpha.sum(-1), torch.ones_like(data.baseline), atol=1.e-6)
    assert not torch.any(alpha.masked_select(~data.ready.unsqueeze(-2)))
    return float((p[:, :, 0] - p[:, :1, 0]).abs().max())


@torch.no_grad()
def evaluate(root, device, group, meta):
    folder = root / "weights"
    assert meta["code"] == code() and meta["experiment"] == 2403
    assert meta["control"] == min(CONTROLS, key=meta["validation"].get)
    assert meta["device"] == str(device) and meta["torch"] == str(torch.__version__)
    assert meta["numpy"] == np.__version__ and meta["seeds"] == list(SEEDS)
    assert all(sha(root / k / "manifest.json") == v for k, v in meta["manifests"].items())
    assert all(sha(folder / k) == v for k, v in meta["files"].items())
    batch, fingerprint = worlds.load(root, group, device)
    assert fingerprint == meta["frozen"] and worlds.fingerprint() == meta["corpus"]
    with np.load(folder / "scale.npz", allow_pickle=False) as scales:
        scale = Scale(*(torch.tensor(scales[k], device=device) for k in Scale._fields))
    truth = normalize(batch, scale)[1]
    mask = section(group, "cpu")
    errors = {name: [] for name in LABELS}
    errors["mean"].append(truth.square())
    with np.load(folder / "ridge.npz", allow_pickle=False) as ridge:
        coef = torch.tensor(ridge["weights"], device=device)
    design, prior = previous.ridge_rows(batch, scale)
    errors["trace_ridge"].append((prior + (design @ coef).float() - truth).square())
    cold, strength = [], []
    for cfg in meta["settings"]:
        seed = cfg["seed"]
        predictor = previous.restore(folder / f"predict-{seed}.npz", Predictions(), device)
        offers = predictor(batch, scale)
        for j, name in enumerate(previous.NAMES):
            errors[name].append((offers.prediction[..., j] - truth).square())
        with np.load(folder / f"constant-{seed}.npz", allow_pickle=False) as archive:
            logits = torch.tensor(archive["logits"], device=device)
        errors["constant"].append((choose(*offers, logits)[0] - truth).square())
        comp = exponential(offers, truth, cfg["decay"], cfg["temperature"])
        errors["adaptive"].append((comp - truth).square())
        old = previous.restore(folder / f"gate2402-{seed}.npz", Router(), device)
        errors["gate2402"].append((old(context(offers, batch, scale))[0] - truth).square())
        for mode in MODES:
            m = previous.restore(folder / f"{mode}-{seed}.npz", Correction(mode), device)
            data = prepare(offers, batch, scale, mode)
            result = m(data)
            errors[mode].append((result.forecast - truth).square())
            if mode == "residual":
                cold.append(check_prefix(result, data, group))
                strength.append(result.strength)
                assert torch.equal(m(data, enabled=False).forecast, exponential(offers, truth, 18., 8.))
    scores = {k: previous.report(torch.stack(e).mean(0), mask) for k, e in errors.items()}
    if group == "select":
        assert all(abs(scores[k]["balanced"] - v) < 1.e-5 for k, v in meta["validation"].items())
    main = scores["residual"]
    pairs = {k: paired(main, v) for k, v in scores.items() if k != "residual"}
    control = meta["control"]
    gains = {k: 100. * (1. - v / scores[control]["windows"][k]) for k, v in main["windows"].items()}
    verdict = checks(pairs, control, gains, cold, group == "select")
    intensity = previous.costs(torch.stack(strength).mean(0).cpu().double(), mask)[1]
    result = dict(experiment=2403, synthetic=True, split=group, steps=T,
                  axes=list(worlds.previous.AXES), evaluatedFamilies=len(SPLIT[group]),
                  splitSha=sha(root / group / "manifest.json"), targetStd=scale.sy.tolist(),
                  scores=scores, seedScores={k: [previous.measure(e.cpu().double(), mask) for e in v]
                                              for k, v in errors.items()},
                  paired=pairs, windowGainsPct=gains, coldSpread=cold,
                  strength={k: float(v.mean()) for k, v in intensity.items()})
    if group == "select":
        result.update(validationChecks=verdict, allowSealed=all(verdict.values()))
    else:
        result.update(checks=verdict, allPassed=all(verdict.values()))
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("mode", choices=("fit", "replay-validation", "evaluate", "replay"))
    cli.add_argument("--device", choices=("cuda", "cpu"), default="cpu")
    args = cli.parse_args()
    root = args.root.resolve(strict=True)
    if not __debug__ or root.is_relative_to(worlds.previous.frozen.ROOT):
        raise SystemExit("Assertions and external scratch storage required.")
    device = torch.device(args.device)
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32 = False
    if device.type == "cuda":
        torch.cuda.set_per_process_memory_fraction(.20)
    if args.mode == "fit":
        result = fit(root, device)
    else:
        lock = root / "weights" / "locked.json"
        meta = json.loads(lock.read_text("utf8"))
        validation = args.mode == "replay-validation"
        path = root / ("validation-2403.json" if validation else "result-2403.json")
        if args.mode == "evaluate" and path.exists():
            raise SystemExit("Report exists; use replay.")
        result = evaluate(root, device, "select" if validation else "sealed", meta)
        result.update(lock=meta, lockSha=sha(lock))
        if args.mode == "evaluate":
            previous.save(path, result)
        else:
            assert result == json.loads(path.read_text("utf8"))
            print("EXACT REPLAY", sha(path))
    control = result["lock"]["control"]
    print("LOCK", result["lockSha"], control, result["paired"][control])
    print(result["windowGainsPct"])
    print(result.get("validationChecks", result.get("checks")))


if __name__ == "__main__":
    main()
