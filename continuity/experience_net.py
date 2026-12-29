"""Per-contact nonlinear forecaster, trained only on admitted, completed pairs.

The action is *not* an input or a training target. Only the contrast of the
two observed outcome clouds can connect a useful prediction to an action.
No transcript, user ID, reward, shared-model call or sampling API is needed.
"""
import base64
import math

import numpy as np

from plasticity import LIMIT, MAX_LOGIT, WIDTH, Output


HIDDEN = 32
PARAMETERS = HIDDEN * WIDTH + (HIDDEN + 1) * 2
WINDOW, DAYS, ARM = 48, 4, 8
MARGIN = .14
FORMAT = "experience/2101.1"
BOUND = 4.
MAX_COUNT = 2**48

# Identical, content-blind starting basis for every contact. It is created
# once, outside every conversation, without touching the app's random stream.
# The trainable changes to this basis and the whole readout start at zero.
_BASIS = np.random.default_rng(2101).integers(0, 2, size=(HIDDEN, WIDTH)) - .5
_BASIS[:, 0] = 0.
_BASIS.setflags(write=False)


def _check(condition):
    if not condition:
        raise ValueError("invalid experience network observation or checkpoint")


def _array(value, size, limit):
    if not isinstance(value, np.ndarray):
        _check(type(value) in (list, tuple) and len(value) == size and
               all(isinstance(v, (int, float, np.integer, np.floating)) and
                   not isinstance(v, (bool, np.bool_)) for v in value))
    raw = np.asarray(value)
    _check(raw.shape == (size,) and raw.dtype.kind in "iuf")
    a = raw.astype(np.float64, copy=False)
    _check(((a >= -limit) & (a <= limit)).all())
    return a


def _reference(value):
    _check(isinstance(value, Output))
    for number, low, high in ((value.strength, 0., 1.), (value.recent, 0., 1.),
                              (value.shift, -MAX_LOGIT, MAX_LOGIT)):
        _check(type(number) in (int, float) and low <= number <= high)
    return _array(value.delta, 2, LIMIT)


def _pack(array):
    return base64.b64encode(array.astype("<f8", copy=False).tobytes()).decode("ascii")


def _unpack(data, rows, cols, bound):
    n = rows * cols * 8
    _check(type(data) is str and len(data) == 4 * ((n + 2) // 3))
    buf = base64.b64decode(data, validate=True)
    _check(len(buf) == n)
    a = np.frombuffer(buf, "<f8").reshape(rows, cols).astype("d", copy=True)
    _check((np.abs(a) <= bound).all() and _pack(a) == data)
    return a


def _gain(loss):
    # A negligible denominator is absence of evidence, not a perfect gain.
    best = min(loss[0], loss[1])
    return 1. - float(loss[2] / best) if best > 1.e-12 else 0.


class ExperienceNet:
    """One private, bounded, prequential challenger to both existing forecasts."""

    def __init__(self):
        self.hidden = np.zeros((HIDDEN, WIDTH))
        self.readout = np.zeros((HIDDEN + 1, 2))
        # Only the last two evidence blocks; no raw features or source text.
        # [day, arm, true residual (2), V2 correction (2), candidate (2)]
        self.history = np.zeros((WINDOW, 8))
        self.count = self.days = 0
        self.last_day = None

    def _forward(self, x):
        z = (_BASIS + self.hidden) @ x
        # Even curvature detects interactions a linear readout can miss.
        t = 1. / (1. + z*z)
        f = 1. - t
        phi = np.empty(HIDDEN + 1)
        phi[:-1] = (f - f.mean()) * .625
        phi[-1] = .25
        raw = phi @ self.readout
        return z, t, phi, raw, np.clip(raw, -1., 1.) * LIMIT

    def predict(self, x):
        """Shadow correction in physical units. Never itself authorizes use."""
        return self._forward(_array(x, WIDTH, 1.))[-1]

    def learn(self, x, prior, measured, action, day, reference):
        """Supply Heads.read(x) for the *old* state, before Heads.learn()."""
        x = _array(x, WIDTH, 1.)
        r = _array(measured, 2, 1.) - _array(prior, 2, 16.)
        control = _reference(reference)
        _check(type(day) is int and 0 <= day < MAX_COUNT and
               (self.last_day is None or day >= self.last_day) and
               type(action) is int and action in (0, 1) and self.count < MAX_COUNT-1)
        # Score the old candidate on the actual outcome BEFORE any update.
        # The clipping of the gradient below is not applied to this scoreboard.
        z, t, phi, raw, before = self._forward(x)
        if self.count >= WINDOW:
            self.history[:-1] = self.history[1:]
        slot = self.history[min(self.count, WINDOW-1)]
        slot[:2] = day, action
        slot[2:4], slot[4:6], slot[6:8] = r, control, before
        self.count += 1
        self.days += int(day != self.last_day)
        self.last_day = day

        # Normalized online gradient on a clipped residual, not a rating.
        # Differentiate through both the centering and the hidden curvature
        # using the PRE-update readout. The first step only fits the readout.
        err = np.clip(np.clip(r / LIMIT, -1., 1.) - raw, -1., 1.)
        upstream = self.readout[:-1] @ err
        grad = (upstream - upstream.mean()) * 1.25 * z * t**2
        self.hidden += (.5 / max(1., float(x @ x))) * np.outer(grad, x)
        self.readout += (.24 / (.25 + float(phi @ phi))) * np.outer(phi, err)
        np.clip(self.hidden, -BOUND, BOUND, out=self.hidden)
        np.clip(self.readout, -BOUND, BOUND, out=self.readout)

    def _evidence(self):
        n = min(self.count, WINDOW)
        rows = self.history[:n]
        ones = int(rows[:, 1].sum())
        support = [n-ones, ones]
        days = 1 + int(np.count_nonzero(np.diff(rows[:, 0]))) if n else 0
        r = rows[:, 2:4]
        losses = np.column_stack([np.square(e).mean(axis=1)
                                  for e in (r, r-rows[:, 4:6], r-rows[:, 6:8])])
        gains, weight = [], 0.
        if n == WINDOW:
            gains = [_gain(block.mean(axis=0)) for block in np.split(losses, 2)]
            # Two non-overlapping evidence blocks plus a recent veto. No
            # promotion from one lucky outcome, and no permanent promotion.
            recent = _gain(losses[-8:].mean(axis=0))
            floor = min(*gains, recent)
            # One pronounced reversal vetoes the NEXT use without erasing
            # weights. Do not use the surprise to change the earlier forecast.
            last = rows[-1, 6:8]
            size = float(last @ last)
            surprise = size > 1.e-7 and float(last @ r[-1]) < -.25*size
            if days >= DAYS and min(support) >= ARM and floor > MARGIN and not surprise:
                weight = .8 * min(1., (floor-MARGIN)/.36)
        mse = losses.mean(axis=0).tolist() if n else [0., 0., 0.]
        return weight, support, days, mse, gains

    def strength(self):
        return self._evidence()[0] if self.count >= WINDOW else 0.

    def _association(self, candidate, fallback):
        # Balanced arm centroids, not action frequencies. The two axes do
        # not have a preferred sign. A better forecast alone is not evidence
        # for a different action: preserve the original shift in that case.
        rows = self.history
        arms = [np.clip(rows[rows[:, 1] == k, 2:4], -LIMIT, LIMIT) for k in (0, 1)]
        a, b = (cloud.mean(axis=0) for cloud in arms)
        va, vb = (float(np.square(cloud-center).sum(axis=1).mean())
                  for cloud, center in zip(arms, (a, b)))
        direction = a-b
        gap = float(direction @ direction)
        uncertainty = va/len(arms[0]) + vb/len(arms[1])
        if gap <= max(1.e-12, 4.*uncertainty):
            return fallback
        centered = candidate - (a+b)*.5
        den = math.sqrt(gap * (float(centered @ centered) + (va+vb)*.5 + 1.e-12))
        cosine = max(-1., min(1., float(centered @ direction)/den))
        n = min(map(len, arms))
        return MAX_LOGIT * (1.-4.*uncertainty/gap) * n/(n+4.) * cosine

    def read(self, x, reference):
        """Return the original Output unchanged unless strictly promoted."""
        x = _array(x, WIDTH, 1.)
        control = _reference(reference)
        weight = self.strength()
        if not weight:
            return reference
        candidate = self._forward(x)[-1]
        shift = self._association(candidate, reference.shift)
        combined = (1.-weight)*control + weight*candidate
        movement = reference.shift + weight*(shift-reference.shift)
        return Output(np.clip(combined, -LIMIT, LIMIT),
                      max(-MAX_LOGIT, min(MAX_LOGIT, movement)),
                      min(1., weight + (1.-weight)*reference.strength), reference.recent)

    def report(self):
        strength, samples, days, mse, gains = self._evidence()
        h = float(np.linalg.norm(self.hidden))
        r = float(np.linalg.norm(self.readout))
        return dict(pairs=self.count, parameters=PARAMETERS, days=self.days,
                    minPairs=WINDOW, minDays=DAYS, minArm=ARM, samples=samples,
                    window=min(self.count, WINDOW), windowDays=days,
                    active=strength > 0., strength=strength, improvements=gains,
                    hiddenNorm=h, readoutNorm=r, norm=math.hypot(h, r),
                    baselineMse=mse[0], referenceMse=mse[1], candidateMse=mse[2])

    def dump(self):
        return dict(format=FORMAT, pairs=self.count, days=self.days,
                    hidden=_pack(self.hidden), readout=_pack(self.readout),
                    window=_pack(self.history[:min(self.count, WINDOW)]))

    @classmethod
    def restore(cls, data):
        """Strict numeric data only. The caller binds it to the journal prefix."""
        _check(type(data) is dict and set(data) == {
            "format", "pairs", "days", "hidden", "readout", "window"} and
            data["format"] == FORMAT)
        n, days = data["pairs"], data["days"]
        _check(type(n) is int and type(days) is int and 0 <= days <= n < MAX_COUNT)
        net = cls()
        net.hidden = _unpack(data["hidden"], HIDDEN, WIDTH, BOUND)
        net.readout = _unpack(data["readout"], HIDDEN+1, 2, BOUND)
        size = min(n, WINDOW)
        rows = _unpack(data["window"], size, 8, MAX_COUNT)
        _check((np.abs(rows[:, 2:4]) <= 17.).all() and
               (np.abs(rows[:, 4:]) <= LIMIT).all() and
               ((rows[:, 1] == 0.) | (rows[:, 1] == 1.)).all())
        if not n:
            _check(not net.hidden.any() and not net.readout.any())
        else:
            seq = rows[:, 0]
            _check(((seq >= 0.) & (seq < MAX_COUNT) & (seq == np.floor(seq))).all()
                   and (np.diff(seq) >= 0.).all())
            seen = 1 + int(np.count_nonzero(np.diff(seq)))
            _check(seen <= days <= seen + min(n-size, int(seq[0])))
            if n == 1:
                _check(not net.hidden.any())
            if n <= WINDOW:
                _check(not rows[0, 6:8].any())
            net.last_day = int(seq[-1])
        net.history[:size] = rows
        net.count, net.days = n, days
        return net
