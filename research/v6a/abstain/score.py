"""Metrics are over full valid lives, not just the times that passed the gate."""
import numpy as np

from world import ENV, GROUPS, AXES, boundary, SEEDS, N
from learn import CONTROLS, SELECTION


def summaries(errors, valid, group):
    families = GROUPS[group]
    # errors: [seeds, streams, time, axes]. Average each full valid life first.
    by_life = (errors * valid[None, :, :, None]).sum(2) / valid.sum(1)[None, :, None]
    block = by_life.reshape(len(SEEDS), len(families), len(ENV), len(AXES))
    total = float(block.mean())
    scalar = errors.mean(-1).reshape(len(SEEDS), len(families), len(ENV), N)
    subset = {}
    for j, prefix, spans in ((3, "channel", (1, 30)), (4, "break", (1, 24, 30))):
        for duration in spans:
            windows = [scalar[:, i, j, boundary(w):boundary(w) + duration].mean()
                       for i, w in enumerate(families)]
            subset[prefix + str(duration)] = float(np.mean(windows))
    delays = []
    for i, family in enumerate(families):
        start = boundary(family)
        path = scalar[:, i, 4]
        target = 1.1 * path[:, start - 18:start].mean(1)
        rolling = np.lib.stride_tricks.sliding_window_view(path[:, start:start + 30], 6, axis=1)
        meets = rolling.mean(-1) <= target[:, None]
        recovered = meets[:, :-1] & meets[:, 1:]
        delays.extend(np.where(recovered.any(1), recovered.argmax(1) + 7, 31).tolist())
    return dict(loss=total, byAxis=block.mean((0, 1, 2)).tolist(),
                byEnv=dict(zip(ENV, block.mean((0, 1, 3)).tolist())),
                byFamily=block.mean((0, 2, 3)).tolist(), bySeed=block.mean((1, 2, 3)).tolist(),
                windows=subset, delayMean=float(np.mean(delays)),
                unresolved=delays.count(31), delayCount=len(delays))


def paired(ours, baseline, sample):
    a, b = [np.asarray(z["byFamily"]) for z in (ours, baseline)]
    assert np.all(b > 1.e-10)
    draws = 100. * (1. - a[sample].sum(1) / b[sample].sum(1))
    return dict(gainPct=float(100. * (1. - a.mean() / b.mean())),
                ci95Pct=np.percentile(draws, [2.5, 97.5]).tolist())


def conditional(errors, active, veto, valid, control):
    """Diagnostic only: pooled counts and losses per realized seed-position."""
    okay = np.broadcast_to(valid.astype(bool), active.shape)
    decision = active & okay
    b = errors[control].mean(-1)
    q = errors["guard"].mean(-1)
    raw = errors["raw"].mean(-1)
    prior = np.zeros_like(decision)
    prior[:, :, 1:] = decision[:, :, :-1]
    out = {}
    for case in ("all", *ENV):
        keep = np.ones(valid.shape[0], dtype=bool)
        if case != "all":
            keep = np.arange(len(keep)) % len(ENV) == ENV.index(case)
        scope = okay & keep[None, :, None]
        act, abstain = scope & decision, scope & ~decision
        assert np.array_equal(q[abstain], b[abstain])
        assert np.array_equal(q[act], raw[act])
        def mse(x, selected):
            return float(x[selected].mean()) if selected.any() else None
        out[case] = dict(evaluated=int(scope.sum()), active=int(act.sum()),
                         abstain=int(abstain.sum()), activatedRate=float(act.sum() / scope.sum()),
                         vetoed=int((veto & scope).sum()), withdrawals=int((abstain & prior).sum()),
                         vetoWithdrawals=int((abstain & prior & veto).sum()),
                         harmful=int((act & (q > b)).sum()), helpful=int((act & (q < b)).sum()),
                         activeLoss=mse(q, act), controlOnActive=mse(b, act),
                         abstainLoss=mse(q, abstain), rawOnAbstain=mse(raw, abstain))
    return out


def compare(raw, group, control, audits):
    valid = raw["valid"]
    errors = {k: raw[k] for k in CONTROLS + SELECTION}
    n = len(GROUPS[group])
    assert valid.shape == (n * len(ENV), N) and int(valid.sum()) == n * (N * 5 + 28)
    for array in errors.values():
        assert np.isfinite(array).all() and array.shape == (len(SEEDS), n * 6, N, 5)
        assert np.all(array >= 0.)
    scores = {k: summaries(v, valid, group) for k, v in errors.items()}
    if group == "validation":
        assert control == min(CONTROLS, key=lambda name: scores[name]["loss"])
    selected, main = scores[control], scores["guard"]
    sample = np.random.default_rng(6404).integers(n, size=(10000, n))
    comparisons = {k: paired(main, v, sample) for k, v in scores.items() if k != "guard"}
    def differences(key):
        return {k: 100. * (1. - v / selected[key][k]) for k, v in main[key].items()}
    environments, windows = differences("byEnv"), differences("windows")
    report = conditional(errors, raw["active"], raw["veto"], valid, control)
    gain, unrestricted = comparisons[control], comparisons["raw"]
    validation = group == "validation"
    checks = dict(benefit=gain["gainPct"] >= 5. and (validation or gain["ci95Pct"][0] > 0.),
                  environments=min(environments.values()) >= -2.,
                  noise=environments["noise"] >= 0.,
                  reverse=min(windows["break24"], windows["break30"]) >= 0.,
                  noiseRate=report["noise"]["activatedRate"] <= .20,
                  delay=main["delayMean"] <= selected["delayMean"] + 1.,
                  unrecovered=main["unresolved"] <= selected["unresolved"] + len(SEEDS),
                  rawNoninferior=(unrestricted["gainPct"] if validation else unrestricted["ci95Pct"][0]) >= -2.,
                  integrity=bool(audits["disableMismatch"] == audits["rebuildMismatch"] ==
                                 audits["leakage"] == audits["invalidPredictions"] == 0
                                 and audits["sharedPrefixDelta"] < 1.e-8))
    # Worst completed interventions use only synthetic indices, not text or people.
    worsening = (errors["guard"] - errors[control]).mean(-1)
    indices = np.argwhere((worsening > 0.) & raw["active"] & valid[None].astype(bool))
    examples = []
    for idx in sorted(indices, key=lambda z: -worsening[tuple(z)])[:5]:
        seed, row, t = idx.tolist()
        examples.append(dict(seed=SEEDS[seed], family=GROUPS[group][row // 6],
                             condition=ENV[row % 6], at=t, excess=float(worsening[tuple(idx)])))
    return dict(experiment=6404, simulated=True, split=group, families=n, steps=N,
                axes=list(AXES), control=control, comparisons=comparisons, scores=scores,
                envGainsPct=environments, windowGainsPct=windows, checks=checks,
                plannedTransitions=int(valid.size), eligible=int(valid.sum()),
                unconfirmed=int(valid.size - valid.sum()), terminalCensored=int(valid.shape[0]),
                decisionCounts=report, audit=audits, worstInterventions=examples,
                **({"allowSealed": all(checks.values())} if validation
                   else {"allPassed": all(checks.values())}))
