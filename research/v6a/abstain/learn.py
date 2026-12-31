"""Read-only prequential predictors. The heads train on disjoint world groups."""
import numpy as np

GRID = ((3, 1), (8, 8), (12, 3), (24, 2), (30, 8))
STATIC = ("mean", "personal", "sma4", "sma12", "ridge", "state", "recent3",
          "cue3", "cue36", "clock36", "rls16", "rls64")
CONTROLS = STATIC + tuple(f"adaptive_{h}_{z}" for h, z in GRID)
SELECTION = ("guard", "raw", "long_only", "short_only")


def normalize(data, scales):
    x = ((data["x"] - scales["mx"]) / scales["sx"]).clip(-6., 6.)
    y = (data["y"] - scales["my"]) / scales["sy"]
    return x, y


def fit_constants(data):
    mask = data["valid"].astype(bool)
    x, y = data["x"][mask].astype("d"), data["y"][mask].astype("d")
    values = dict(mx=x.mean(0), sx=x.std(0).clip(.002), my=y.mean(0), sy=y.std(0).clip(.002))
    zx, zy = normalize(data, values)
    design = np.c_[zx[mask], np.ones(len(x))]
    values["ridge"] = np.linalg.solve(design.T @ design + 5. * np.eye(design.shape[1]),
                                      design.T @ zy[mask])
    return values


def forward(model, x):
    for index in (0, 2, 4):
        x = x @ model[f"{index}.weight"].T + model[f"{index}.bias"]
        if index != 4:
            x = x / (1. + np.exp(-x.clip(-100., 100.)))
    return x


def fit_network(x, y, valid, seed, residual, device):
    import torch
    from torch import nn
    torch.manual_seed(seed + (6404 if residual else 0))
    rng = torch.Generator().manual_seed(seed + (6405 if residual else 1))
    a, b = (64, 32) if residual else (48, 24)
    m = nn.Sequential(nn.Linear(x.shape[-1], a), nn.SiLU(),
                      nn.Linear(a, b), nn.SiLU(), nn.Linear(b, 5)).to(device)
    opt = torch.optim.AdamW(m.parameters(), lr=.003, weight_decay=.005, foreach=False)
    xx, yy, ok = [torch.tensor(v, dtype=torch.float32, device=device) for v in (x, y, valid)]
    for _ in range(72):
        for sub in torch.randperm(len(xx), generator=rng).split(12):
            ids = sub.to(device)
            z = m(xx.index_select(0, ids))
            pred = 2. * z.tanh() if residual else z
            active = ok.index_select(0, ids)
            error = (yy.index_select(0, ids) - pred).square().mean(-1)
            loss = ((active * error).sum(1) / active.sum(1)).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(m.parameters(), 1., error_if_nonfinite=True, foreach=False)
            opt.step()
    params = {k: p.detach().cpu().numpy().copy() for k, p in m.state_dict().items()}
    reference = m(xx).detach().cpu().numpy()
    assert np.max(np.abs(reference - forward(params, x))) < .0001
    return params


def structure(data):
    v = data["valid"].astype(bool)
    t = np.arange(v.shape[1])
    age = t[:, None] - t[None]
    visible = (age > 0) & v[:, None, :]
    tok = data["token"]
    same = tok[:, :, None] == tok[:, None, :]
    ch = data["channel"]
    linked = ch[:, :, None] == ch[:, None, :]
    h = data["hour"]
    dt = np.abs(h[:, :, None] - h[:, None, :])
    period = np.minimum(dt, 24. - dt) <= 1.
    return age.clip(0), (visible, visible & same, visible & period, visible & same & linked)


def traces(data, state, truth):
    age, scopes = structure(data)
    error = (truth - state).clip(-4., 4.)
    items, controls = [], {}
    for half in (3, 36):
        exponential = np.exp2(-age / half)
        for key, scope in zip(("recent", "cue", "clock", "linked"), scopes):
            mass = scope * exponential
            denom = mass.sum(-1, keepdims=True)
            # A lone old observation is not a precise estimate.
            w = mass / np.maximum(denom, .000001)
            confidence = denom / (1. + denom)
            mean = w @ error
            variance = np.maximum(0., w @ (error ** 2) - mean ** 2)
            items.extend([mean * confidence, variance * confidence, confidence])
            controls[f"{key}{half}"] = state + mean * confidence
    return np.concatenate(items, -1), controls


def candidate_features(data, scales, state_net):
    x, truth = normalize(data, scales)
    state = forward(state_net, x)
    past, _ = traces(data, state, truth)
    return np.concatenate((x, past), -1), truth - state


def discount_ridge(data, state, truth, half):
    """Causal, regularized per-stream least squares on currently visible features."""
    x = data["x"]
    b, t = data["valid"].shape
    slot = (data["hour"] // 4).astype(int) % 6
    feat = np.concatenate((np.ones((b, t, 1)), np.eye(4)[data["token"].astype(int)],
                           np.eye(6)[slot], np.eye(2)[data["channel"].astype(int)],
                           x[:, :, 16:18], x[:, :, 14:15]), axis=2)
    size = feat.shape[-1]
    prior = 1.5 * np.eye(size)
    gram = np.broadcast_to(prior, (b, size, size)).copy()
    paired = np.zeros((b, size, 5))
    factor = np.exp2(-1. / half)
    out = np.empty_like(state)
    for i in range(t):
        row = feat[:, i, :, None]
        coef = np.linalg.solve(gram, paired)
        out[:, i] = state[:, i] + (row.transpose(0, 2, 1) @ coef)[:, 0]
        row = row * data["valid"][:, i, None, None]
        gram = factor * gram + (1. - factor) * prior + row @ row.transpose(0, 2, 1)
        paired = factor * paired + row * (truth[:, i] - state[:, i])[:, None, :]
    return out


def adaptive(bank, truth, valid, half, sharpness):
    """Combine slope, context, state and moving-average baselines, by past error."""
    estimate = np.zeros_like(truth)
    agg = np.zeros_like(bank[:, 0])
    mass = np.zeros((len(agg), 1, 1))
    discount = np.exp2(-1. / half)
    for i in range(truth.shape[1]):
        logits = -sharpness * agg / np.maximum(mass, 1.)
        weights = np.exp(logits - logits.max(-1, keepdims=True))
        estimate[:, i] = (bank[:, i] * weights).sum(-1) / weights.sum(-1)
        cost = np.minimum(9., (bank[:, i] - truth[:, i, :, None]) ** 2)
        known = valid[:, i, None, None]
        agg = agg * discount + cost * known
        mass = mass * discount + known
    return estimate


def proposals(data, scales, state_net, head_net):
    x, truth = normalize(data, scales)
    valid = data["valid"]
    state = forward(state_net, x)
    pred = dict(mean=np.zeros_like(truth),
                personal=(data["x"][:, :, -5:] - scales["my"]) / scales["sy"])
    age, (past, *_) = structure(data)
    for horizon in (4, 12):
        w = (past & (age <= horizon)).astype("d")
        pred[f"sma{horizon}"] = (w @ truth) / np.maximum(1., w.sum(-1, keepdims=True))
    pred["ridge"] = x @ scales["ridge"][:-1] + scales["ridge"][-1]
    pred["state"] = state
    features, conditional = traces(data, state, truth)
    for key in ("recent3", "cue3", "cue36", "clock36"):
        pred[key] = conditional[key]
    for half in (16, 64):
        pred[f"rls{half}"] = discount_ridge(data, state, truth, half)
    bank = np.stack([pred[k] for k in STATIC], -1)
    for half, sharp in GRID:
        pred[f"adaptive_{half}_{sharp}"] = adaptive(bank, truth, valid, half, sharp)
    assert tuple(pred) == CONTROLS
    proposal = forward(head_net, np.concatenate([x, features], -1))
    pred["raw"] = state + 2. * np.tanh(proposal)
    assert all(np.isfinite(p).all() for p in pred.values())
    return pred, truth


def decide(signal, valid, mode="guard", enabled=True):
    """Read strictly previous outcomes. Suspend promptly on damaging evidence."""
    if mode not in ("guard", "long_only", "short_only"):
        raise ValueError(mode)
    ages = np.arange(signal.shape[1])
    lag = ages[:, None] - ages[None]
    available = valid[:, None, :].astype(bool) & (lag > 0)
    z = []
    for half in (2., 18.):
        samples = signal[:, None, :] * available * np.exp2(-lag.clip(0) / half)
        z.append(samples.sum(-1) / np.sqrt(.03 + (samples ** 2).sum(-1)))
    short, long = z
    last = np.zeros_like(signal)
    last[:, 1:] = (valid * signal)[:, :-1]
    penultimate = np.zeros_like(last)
    penultimate[:, 1:] = last[:, :-1]
    veto = (last < -.35) | ((last < -.025) & (penultimate < -.025))
    warm = available.sum(-1) >= 6
    if mode == "guard":
        desired = ((long >= 1.) & (short > -.15)) | ((short >= 1.45) & (long > -.75))
    elif mode == "long_only":
        desired = long >= 1.
        veto[:] = False
    else:
        desired = short >= 1.45
    allow = desired & warm & ~veto & enabled
    return allow, veto & warm


def choose(base, raw, truth, valid, mode="guard", enabled=True):
    margin = ((truth - base) ** 2 - (truth - raw) ** 2).clip(-2., 2.).mean(-1)
    active, veto = decide(margin, valid, mode, enabled)
    return np.where(active[:, :, None], raw, base), active, veto, margin
