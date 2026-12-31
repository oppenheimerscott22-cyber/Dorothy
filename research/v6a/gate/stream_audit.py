"""Independent online audit. No Torch, batch attention mask or future label as input.

Use the external study directory containing the original weights and raw numeric
measurements. This is an implementation check, not another experiment or selector.
"""
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np

from verify_report import audit, SEEDS, WINDOWS

# Different reductions & precision: compare normalized means, not bit patterns.
TOLERANCE = 5.e-4


def archive(path, digest):
    assert sha256(path.read_bytes()).hexdigest() == digest
    with np.load(path, allow_pickle=False) as arrays:
        return {k: arrays[k].astype(np.float64) for k in arrays.files}


def affine(weights, name, x):
    return x @ weights[name + ".weight"].T + weights[name + ".bias"]


def layer(weights, name, x):
    z = affine(weights, name + ".0", x)
    return affine(weights, name + ".2", z / (1. + np.exp(-z)))


def softmax(x):
    ex = np.exp(x - x.max(axis=-1, keepdims=True))
    return ex / ex.sum(axis=-1, keepdims=True)


def retrieved(key, codes, fp32_match):
    if not fp32_match:
        return np.einsum("bd,btd->bt", key, codes) >= .60
    # One hard decision depends on a float32 inner product. A fused float32
    # multiply-add rounds once per channel, unlike dot with float64 reduction.
    # The weight readers convert stored float32 codes to float64 losslessly.
    # Restrict round-to-single emulation to this comparison, never the losses.
    total = np.zeros(codes.shape[:2], dtype=np.float32)
    for i in range(codes.shape[-1]):
        total = (total + key[:, None, i] * codes[:, :, i]).astype(np.float32)
    return total >= np.float32(.60)


def predict(p, g, s, x, key, history, first, second, fp32_match):
    """Independent single-step computation, vectorized only across streams."""
    age = len(history)
    n = len(x)
    h = ((x - s["mx"]) / s["sx"]).clip(-6., 6.)
    state = np.tanh(layer(p, "state", np.c_[h[:, :12], h[:, 38]]))
    plain = affine(p, "raw", state)
    prior = (x[:, -5:] - s["my"]) / s["sy"]
    choices = [plain]
    ready = np.zeros(n, dtype=bool)
    if age:
        codes, observed = (np.stack(z, axis=1) for z in zip(*history))
        sim = np.einsum("bd,btd->bt", key, codes)
        eligible = retrieved(key, codes, fp32_match)
        ready = eligible.sum(axis=1) >= 2
        for half in (1.5, 28.):
            mass = np.exp(12. * sim) * np.exp2(-np.arange(age, 0, -1) / half) * eligible
            den = mass.sum(axis=1, keepdims=True)
            w = mass / np.where(den > 0., den, 1.)
            mu = np.einsum("bt,btd->bd", w, observed)
            var = np.einsum("bt,btd->bd", w, (observed - mu[:, None]) ** 2)
            z = np.c_[state, mu, var, (w ** 2).sum(1), (w * sim).sum(1)]
            addition = affine(p, "reader", np.tanh(layer(p, "combine", z)))
            choices.append(plain + addition * ready[:, None])
    else:
        choices.extend([plain, plain])
    offers = np.stack([*choices, prior], axis=-1)
    if age < 4:
        weights = np.zeros_like(offers)
        weights[..., 3 if age == 0 else 0] = 1.
    else:
        std = np.sqrt(np.maximum(0., second - first ** 2) + 1.e-8) - 1.e-4
        common = np.broadcast_to(first.mean(axis=1, keepdims=True), first.shape)
        history_stats = np.concatenate((first, std, common), axis=-1).reshape(n, 5, -1)
        gaps = np.abs(offers[..., 1:] - offers[..., :1]).clip(max=4.)
        diff = np.abs(offers[..., 1:2] - offers[..., 2:3]).clip(max=4.)
        enough = np.broadcast_to(ready[:, None, None], diff.shape)
        inputs = np.concatenate((history_stats, gaps, diff, enough), axis=2)
        logits = layer(g, "map", inputs)
        logits[~ready, :, 1:3] = -np.inf
        weights = softmax(logits)
    return offers, weights


def replay(p, g, s, x, keys, future, fp32_match=True):
    # Unlike the parallel training code, keep an incremental accumulator.
    # A future measurement is opened only after the forecast for its row.
    first = np.zeros((len(x), 5, 3, 3))
    second = np.zeros_like(first)
    rate = np.exp2(-1. / np.array([1., 4., 18.]))[:, None]
    mass = 0.
    history, losses, shares = [], [], []
    for i in range(x.shape[1]):
        offers, weights = predict(p, g, s, x[:, i], keys[:, i], history, first, second, fp32_match)
        forecast = (offers * weights).sum(axis=2)
        shares.append(weights.mean(axis=1))
        actual = future[:, i]
        target = (actual - s["my"]) / s["sy"]
        losses.append((forecast - target) ** 2)
        volume = (actual[:, 4] + x[:, i, 38] - s["mx"][38]) / s["sx"][38]
        history.append((keys[:, i], np.c_[target[:, :4], volume].clip(-5., 5.)))
        errors = np.minimum(9., (offers - target[:, :, None]) ** 2)
        benefit = (errors[..., :1] - errors[..., 1:]).clip(-4., 4.)[:, :, None, :]
        mass = rate * mass + 1.
        first += (benefit - first) / mass
        second += (benefit ** 2 - second) / mass
    return np.stack(losses, axis=1), np.stack(shares, axis=1)


def reduce_windows(data):
    assert data.shape[:2] == (160, 112)
    buckets = []
    for i, world in enumerate(data.reshape(32, 5, 112, -1)):
        t = int(np.random.default_rng([2402, 5100 + i, 19]).choice(range(32, 65, 8)))
        stable, mirror, reverse, noise, rename = world[:, t:t + 48]
        rows = [stable, mirror, reverse[:24], reverse[24:], noise, rename]
        buckets.append([row.mean(0) for row in rows])
    return np.stack(buckets)


def run(root):
    report = json.loads((root / "result-2402.json").read_text("utf8"))
    audit(report)
    weights = root / "weights"
    sealed = root / "sealed"
    meta = (sealed / "manifest.json").read_bytes()
    assert sha256(meta).hexdigest() == report["sealedSha"]
    names = json.loads(meta)["files"]
    lives = [archive(sealed / f"{i}.npz", names[f"{i}.npz"]) for i in range(5100, 5132)]
    inputs = [np.concatenate([life[name] for life in lives]) for name in ("x", "key", "y")]

    def load(name):
        return archive(weights / name, report["lock"]["files"][name])

    scale = load("scale.npz")
    codes = inputs[1]
    divergent = []
    for t in range(1, codes.shape[1]):
        before = codes[:, :t]
        a = retrieved(codes[:, t], before, True)
        b = retrieved(codes[:, t], before, False)
        for row, j in np.argwhere(a != b):
            divergent.append((5100 + int(row // 5), int(row % 5), t, int(j)))
    print("Match decisions sensitive to precision (family, branch, t, past):", divergent)
    scores, shares, unrounded = [], [], []
    for seed in SEEDS:
        err, mix = replay(load(f"predict-{seed}.npz"), load(f"gate-{seed}.npz"), scale, *inputs)
        scores.append(reduce_windows(err))
        shares.append(reduce_windows(mix))
        if divergent:
            other, _ = replay(load(f"predict-{seed}.npz"), load(f"gate-{seed}.npz"),
                              scale, *inputs, fp32_match=False)
            unrounded.append(reduce_windows(other))
    truth = report["scores"]["gate"]
    summary = np.average(scores, axis=2, weights=[1, 1, 1, 1, 2, 2])
    comparisons = [(summary.mean((1, 2)), report["seedScores"]["gate"]),
                   (summary.mean((0, 2)), truth["byFamily"]),
                   (summary.mean((0, 1)), truth["byAxis"]),
                   (np.mean(scores, (0, 1, 3)), [truth["windows"][k] for k in WINDOWS]),
                   (np.mean(shares, (0, 1)), [report["authority"][k] for k in WINDOWS])]
    delta = max(float(np.abs(measured - expected).max()) for measured, expected in comparisons)
    if divergent:
        sensitivity = np.average(unrounded, axis=2, weights=[1, 1, 1, 1, 2, 2])
        max_delta = np.abs(sensitivity.mean((0, 2)) - truth["byFamily"]).max()
        print("All-float64 alternative: maximum family deviation", float(max_delta))
    assert delta <= TOLERANCE, delta
    print("Independent NumPy stream check:", len(SEEDS) * 160 * 112, "predictions; "
          "max difference across reported means", delta)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Run without -O. Required argument: external study directory.")
    run(Path(sys.argv[1]))
