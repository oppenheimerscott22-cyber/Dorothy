"""Independent NumPy online implementation. No training code or prediction masks."""
import numpy as np


def dense(params, x):
    for i in ("0", "2", "4"):
        u = x @ params[i + ".weight"].T + params[i + ".bias"]
        x = u if i == "4" else u / (1. + np.exp(-u))
    return x


def gate(history, keep):
    # Recompute the two running scores from the prefix without consulting a future result.
    length = len(history)
    n = len(keep)
    if length == 0:
        return np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool)
    evidence = np.stack(history, axis=1) * keep
    scores = []
    for half in (2., 18.):
        decay = 2. ** (-1. / half)
        mass, energy = np.zeros(n), np.zeros(n)
        for g in evidence.T:
            # Fold in each observation, then advance the clock one position.
            mass = (mass + g) * decay
            energy = (energy + g * g) * (decay ** 2)
        scores.append(mass / np.sqrt(.03 + energy))
    s, l = scores
    warm = keep.sum(1) >= 6
    veto = evidence[:, -1] < -.35
    if length >= 2:
        veto |= (evidence[:, -2:] < -.025).all(1)
    ordinary = (l >= 1.) & (s > -.15)
    recent = (s >= 1.45) & (l > -.75)
    return ((ordinary | recent) & warm & ~veto, veto & warm,
            (l >= 1.) & warm, (s >= 1.45) & warm & ~veto)


def ridge(rows, error, current, half):
    # Direct weighted normal equations rather than a recursive update.
    if not rows:
        return np.zeros((len(current), 5))
    t = len(rows)
    design = np.stack(rows, axis=1)
    weight = 2. ** (-np.arange(t-1, -1, -1) / half)
    left = design.transpose(0, 2, 1) * weight
    gram = left @ design + 1.5 * np.eye(current.shape[-1])
    coefficient = np.linalg.solve(gram, left @ np.stack(error, axis=1))
    return np.einsum("bf,bfa->ba", current, coefficient)


def summaries(values, token, channel, hour, moment):
    n = len(token)
    counts, signals = [], {}
    if not values:
        return [np.zeros((n, 88))], {key: np.zeros((n, 5)) for key in
                                      ("recent3", "cue3", "cue36", "clock36")}
    keys, channels, clocks, bias = (np.stack(q, axis=1) for q in zip(*values))
    close = np.minimum(np.abs(clocks - hour[:, None]), 24. - np.abs(clocks - hour[:, None])) <= 1.
    same = keys == token[:, None]
    conditions = {"recent": np.ones_like(same), "cue": same, "clock": close,
                  "linked": same & (channels == channel[:, None])}
    for scale in (3., 36.):
        for name, eligible in conditions.items():
            amp = np.exp2(-np.arange(moment, 0, -1) / scale) * eligible
            area = amp.sum(1, keepdims=True)
            w = amp / np.maximum(area, 1.e-6)
            expectation = np.einsum("bt,bta->ba", w, bias)
            variance = np.maximum(0., np.einsum("bt,bta->ba", w, bias ** 2) - expectation ** 2)
            support = area / (1. + area)
            counts.extend([expectation * support, variance * support, support])
            signals[name + str(int(scale))] = expectation * support
    return counts, signals


def verify(report, data, params, raw):
    static = ("mean", "personal", "sma4", "sma12", "ridge", "state", "recent3",
              "cue3", "cue36", "clock36", "rls16", "rls64")
    default = report["control"]
    scale = params["scale.npz"]
    valid = data["valid"].astype(bool)
    take = np.ones_like(valid)
    take[np.arange(len(take)), valid.sum(1) // 3] = False
    max_difference, changes, n = 0., 0, len(valid)
    for j, seed in enumerate((311, 547, 823)):
        state, head = params[f"state-{seed}.npz"], params[f"head-{seed}.npz"]
        residual, features, costs, all_y, observed, margins = [], [], [], [], [], []
        for t in range(84):
            x, key, link, hour = (data[k][:, t] for k in ("x", "token", "channel", "hour"))
            zx = ((x - scale["mx"]) / scale["sx"]).clip(-6., 6.)
            z = dense(state, zx)
            zero = np.zeros_like(z)
            hist, shifts = summaries(observed, key, link, hour, t)
            zy = dense(head, np.concatenate([zx, *hist], axis=1))
            bank = {"mean": zero, "personal": (x[:, -5:] - scale["my"]) / scale["sy"],
                    "ridge": np.c_[zx, np.ones(n)] @ scale["ridge"], "state": z,
                    "raw": z + 2. * np.tanh(zy)}
            for h in (4, 12):
                bank[f"sma{h}"] = np.mean(all_y[-h:], axis=0) if t else zero
            for name in ("recent3", "cue3", "cue36", "clock36"):
                bank[name] = z + shifts[name]
            feat = np.c_[np.ones(n), np.eye(4)[key.astype(int)], np.eye(6)[(hour // 4).astype(int) % 6],
                         np.eye(2)[link.astype(int)], x[:, 16:18], x[:, 14]]
            for half in (16, 64):
                bank[f"rls{half}"] = z + ridge(features, residual, feat, half)
            offered = np.stack([bank[name] for name in static], axis=-1)
            for half, sharp in ((3, 1), (8, 8), (12, 3), (24, 2), (30, 8)):
                if t == 0:
                    choice = offered.mean(-1)
                else:
                    w = np.exp2(-np.arange(t-1, -1, -1) / half)
                    loss = np.einsum("t,tbak->bak", w / w.sum(), prior_losses)
                    coeff = np.exp(-sharp * loss)
                    choice = (offered * coeff).sum(-1) / coeff.sum(-1)
                bank[f"adaptive_{half}_{sharp}"] = choice
            active, veto, long, short = gate(margins, valid[:, :t])
            alt = gate(margins, valid[:, :t] & take[:, :t])[0]
            issued = valid[:, t]
            changes += int(((active != alt) & issued).sum())
            for name, flag in (("guard", active), ("long_only", long), ("short_only", short)):
                bank[name] = np.where(flag[:, None], bank["raw"], bank[default])

            # The transition outcome becomes available only here.
            y = (data["y"][:, t] - scale["my"]) / scale["sy"]
            for name, p in bank.items():
                error = (y - p) ** 2
                measured = raw[name][j, :, t]
                delta = np.abs(measured[issued] - error[issued])
                if delta.size:
                    max_difference = max(max_difference, float(delta.max()))
            assert np.array_equal(active & issued, raw["active"][j, :, t])
            assert np.array_equal(veto & issued, raw["veto"][j, :, t])
            gain = np.clip((y - bank[default]) ** 2 - (y - bank["raw"]) ** 2, -2., 2.).mean(1)
            actual = np.where(issued, gain, 0.)
            np.testing.assert_allclose(actual, raw["margin"][j, :, t], atol=1.e-6)
            margins.append(actual)
            costs.append(np.minimum(9., (y[:, :, None] - offered) ** 2))
            prior_losses = np.stack(costs)
            all_y.append(y)
            residual.append(y - z)
            features.append(feat)
            observed.append((key, link, hour, (y - z).clip(-4., 4.)))
    assert changes == report["audit"]["changedAfterRemoval"]
    assert max_difference < 1.e-5, max_difference
    print("Online audit:", report["eligible"] * 3, "completed positions x", len(bank),
          "forecasts; peak absolute squared-error difference", max_difference)
