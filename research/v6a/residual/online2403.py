"""Sequential independent replay of three 2403 forecasts, using NumPy only.

Read a target only after all three estimates have been produced. The recurrence
is independent of the training-time triangular matrix and the Torch modules.
"""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "gate"), str(HERE)]
import numpy as np

from stream_audit import archive, layer, predict as previous_gate, retrieved, softmax
from verify2403 import audit, WINDOWS

TOLERANCE = 5.e-4


def safe_weights(logits, ready, t):
    if t < 4:
        weights = np.zeros_like(logits)
        weights[..., 3 if t == 0 else 0] = 1.
        return weights
    logits[~ready, :, 1:3] = -np.inf
    return softmax(logits)


def corrections(key, previous, deviations):
    n, t = len(key), len(previous)
    if t == 0:
        return np.zeros((n, 5, 2)), np.zeros((n, 5, 2)), np.zeros(n, dtype=bool)
    other = np.stack([z[0] for z in previous], axis=1)
    signal = np.stack(deviations, axis=1)
    projection = np.einsum("bd,btd->bt", key, other)
    match = retrieved(key, other, True).sum(axis=1) >= 2
    proximity = np.clip((projection - .4) / .55, 0., 1.) ** 2
    signed, strengths = [], []
    for duration in (2., 24.):
        mass = proximity * np.exp2(-np.arange(t, 0, -1) / duration)
        den = mass.sum(1, keepdims=True)
        strengths.append(np.broadcast_to(den / (1. + den), (n, 5)))
        signed.append(np.einsum("bt,btd->bd", mass, signal) / np.maximum(1., den))
    return np.stack(signed, 2), np.stack(strengths, 2), match


def sequential(inputs, scale, predictor, old_gate, model, setting):
    x, keys, future = inputs
    count = len(x)
    old_avg = np.zeros((count, 5, 3, 3))
    old_squares = np.zeros_like(old_avg)
    avg, squares, mae, signs = np.zeros((4, count, 5, 3, 4))
    base_loss, comp_loss = np.zeros((2, count, 5, 4))
    periods = np.array([1., 4., 18., setting["decay"]])
    rate = np.exp2(-1. / periods)
    mass = np.zeros_like(periods)
    history, deviations, strengths = [], [], []
    losses = {k: [] for k in ("residual", "adaptive", "gate2402")}
    for i in range(x.shape[1]):
        key = keys[:, i]
        offers, old_mix = previous_gate(predictor, old_gate, scale, x[:, i], key, history,
                                        old_avg, old_squares, True)
        old_pred = (offers * old_mix).sum(2)
        direction, support, ready = corrections(key, history, deviations)
        comp_mix = safe_weights(-setting["temperature"] * comp_loss, ready, i)
        adaptive = (offers * comp_mix).sum(2)
        default = (offers * safe_weights(-8. * base_loss, ready, i)).sum(2)
        var = np.maximum(squares - avg ** 2, 0.)
        common = np.broadcast_to(avg.mean(1, keepdims=True), avg.shape)
        fields = (avg, var, mae, common, np.abs(signs), signs * signs[:, :, -1:])
        z = np.concatenate(fields, -1).reshape(count, 5, -1)
        features = np.concatenate((z, np.abs(direction), support), -1)
        logits = layer(model, "scorer", features)
        mix = safe_weights(logits[:, :, :4], ready, i)
        confidence = (1. if i >= 4 else 0.) / (1. + np.exp(-logits[:, :, 4]))
        strengths.append(confidence)
        adjustment = .75 * np.tanh((np.tanh(logits[:, :, -2:]) * direction).sum(-1))
        innovation = ((mix * offers).sum(2) + adjustment - default).clip(-2., 2.)
        forecast = default + confidence * innovation

        # This is the first access to the outcome for step i.
        actual = future[:, i]
        y = (actual - scale["my"]) / scale["sy"]
        for k, pred in (("residual", forecast), ("adaptive", adaptive), ("gate2402", old_pred)):
            losses[k].append((y - pred) ** 2)
        volume = (actual[:, 4] + x[:, i, 38] - scale["mx"][38]) / scale["sx"][38]
        history.append((key, np.c_[y[:, :4], volume].clip(-5., 5.)))
        deviations.append((y - default).clip(-3., 3.))
        error = (y[:, :, None] - offers).clip(-3., 3.)
        cost = error ** 2
        mass = mass * rate + 1.
        base_loss += (cost - base_loss) / mass[2]
        comp_loss += (cost - comp_loss) / mass[3]
        denominator = mass[:3, None]
        old_gain = (cost[:, :, :1] - cost[:, :, 1:]).clip(-4., 4.)[:, :, None, :]
        old_avg += (old_gain - old_avg) / denominator
        old_squares += (old_gain ** 2 - old_squares) / denominator
        gain = ((deviations[-1] ** 2)[:, :, None] - cost).clip(-4., 4.)[:, :, None, :]
        avg += (gain - avg) / denominator
        squares += (gain ** 2 - squares) / denominator
        mae += (np.abs(error)[:, :, None, :] - mae) / denominator
        signs += (np.sign(error)[:, :, None, :] - signs) / denominator
    outputs = {name: np.stack(items, axis=1) for name, items in losses.items()}
    return outputs, np.stack(strengths, axis=1)


def windows(outputs, family_ids):
    assert outputs.shape == (len(family_ids) * 5, 112, 5)
    grouped = outputs.reshape(len(family_ids), 5, 112, 5)
    result = []
    for family, rows in zip(family_ids, grouped):
        t = int(np.random.default_rng([2402, family, 19]).choice([32, 40, 48, 56, 64]))
        a, b, c, d, e = rows[:, t:t + 48]
        result.append([z.mean(0) for z in (a, b, c[:24], c[24:], d, e)])
    return np.stack(result)


def run(root, split):
    report = json.loads((root / ("validation-2403.json" if split == "select" else
                                "result-2403.json")).read_text("utf8"))
    assert report["split"] == split
    audit(report)
    meta = report["lock"]
    directory = root / split
    manifest = (directory / "manifest.json").read_bytes()
    assert sha256(manifest).hexdigest() == report["splitSha"]
    files = json.loads(manifest)["files"]
    ids = range(24032400, 24032424) if split == "select" else range(24033600, 24033632)
    measured = [archive(directory / f"{i}.npz", files[f"{i}.npz"]) for i in ids]
    inputs = [np.concatenate([row[name] for row in measured]) for name in ("x", "key", "y")]

    def load(name):
        return archive(root / "weights" / name, meta["files"][name])

    scores = {k: [] for k in ("residual", "adaptive", "gate2402")}
    strengths = []
    for config in meta["settings"]:
        seed = config["seed"]
        result, strength = sequential(inputs, load("scale.npz"), load(f"predict-{seed}.npz"),
                                      load(f"gate2402-{seed}.npz"), load(f"residual-{seed}.npz"), config)
        for name, rows in result.items():
            scores[name].append(windows(rows, ids))
        strengths.append(windows(strength, ids))
    comparisons = [(np.mean(strengths, (0, 1, 3)), [report["strength"][k] for k in WINDOWS])]
    for name, sets in scores.items():
        summary = np.average(sets, axis=2, weights=[1, 1, 1, 1, 2, 2])
        expected = report["scores"][name]
        comparisons.extend([(summary.mean((1, 2)), report["seedScores"][name]),
                            (summary.mean((0, 2)), expected["byFamily"]),
                            (summary.mean((0, 1)), expected["byAxis"]),
                            (np.mean(sets, (0, 1, 3)), [expected["windows"][w] for w in WINDOWS])])
    discrepancy = max(float(np.abs(a - b).max()) for a, b in comparisons)
    assert discrepancy <= TOLERANCE, discrepancy
    print("Independent NumPy", split, len(ids) * 5 * 112 * len(meta["seeds"]),
          "steps, 3 models; maximum difference across means:", discrepancy)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Run without -O. Required argument: external study directory.")
    location = Path(sys.argv[1])
    run(location, "select")
    if (location / "result-2403.json").exists():
        run(location, "sealed")
