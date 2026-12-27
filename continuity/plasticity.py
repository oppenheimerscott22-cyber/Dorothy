"""Dorothy 2.0 | personal predictive weights, with no text, identity or reward API.

The frozen readout exposes 24 actual hidden activations. The two personal heads
fit the remaining error on the NEXT *measured* energy/load change. The policy
read is a balanced inverse association, not a value function. Event admission
and the one and only draw live outside this module.
"""
from dataclasses import dataclass
import math

import numpy as np

WIDTH = 1 + 12 + 2 + 16 + 24
HEADS = 2
# Each timescale can use the full representation, the sensor/context skip,
# or just the existing hidden representation plus the intercept.
SKIP = WIDTH - 24
HIDDEN = np.r_[0, SKIP:WIDTH]
COEFFICIENTS = HEADS * (WIDTH + SKIP + len(HIDDEN)) * 2
CENTROIDS = HEADS * 2 * 2
MIN_PAIRS, MIN_DAYS, MIN_ARM = 12, 3, 4
# Both paths start with zero coefficients. The recent fit has lighter shrinkage.
DECAY = np.array([.5 ** (1 / 48), 1.0], dtype=np.float64)
RIDGE = np.array([.55, 1.5])[:, None, None] * np.eye(WIDTH)
LIMIT = .20  # physical units per channel; never edit the actual body
MAX_LOGIT = .80


def vector(x, n, lo=-1., hi=1.):
    a = np.asarray(x, dtype=np.float64)
    if a.shape != (n,) or not ((lo <= a) & (a <= hi)).all():
        raise ValueError("invalid personal observation")
    return a


def encode_hidden(hidden):
    # Train and serve the same rounded activation, also after restore.
    a = np.asarray(hidden, dtype='d')
    if a.shape != (24,) or not np.isfinite(a).all():
        raise ValueError("invalid neural activation")
    return np.rint(32767 * np.tanh(a)).astype(np.int16).tolist()


def design(sensors, prior, sketch, code):
    body = vector(sensors, 12, 0.)
    base = vector(prior, 2, -16., 16.)
    context = vector(sketch, 16)
    h = vector(code, 24, -32767., 32767.)
    return np.concatenate(([1.], (body*2.-1.) / math.sqrt(12.),
                           np.tanh(8.*base) / math.sqrt(2.), context,
                           h / (32767.*math.sqrt(24.))))


@dataclass(frozen=True)
class Output:
    delta: np.ndarray
    shift: float
    strength: float
    recent: float


class Heads:
    """Two regularized online least-squares neural readouts, zero cold output.

    Each update first scores the *previous* weights including the zero
    comparator. The fit never receives a target from a model or a rating.
    Slot only indexes paired measurement statistics, not the forward target.
    """
    def __init__(self):
        self.gram = np.zeros((HEADS, WIDTH, WIDTH))
        self.cross = np.zeros((HEADS, WIDTH, 2))
        self.weights = np.zeros_like(self.cross)
        self.skip = np.zeros_like(self.cross[:, :SKIP])
        self.hidden = np.zeros_like(self.cross[:, HIDDEN])
        self.loss = np.zeros(HEADS*3 + 1)
        self.mass = np.zeros((HEADS, 2))
        self.means = np.zeros((HEADS, 2, 2))
        self.m2 = np.zeros((HEADS, 2))
        self.counts = [0, 0]
        self.count = 0
        self.segment = self.breaks = self.contrary = 0
        self.watch = None
        self.days = 0
        self.last_day = None
        self.trace = []

    def candidate(self, x):
        stacked = np.stack((x @ self.weights, x[:SKIP] @ self.skip,
                            x[HIDDEN] @ self.hidden), axis=1)
        return np.clip(stacked, -LIMIT, LIMIT)

    def routing(self):
        # Relative errors, not expert names, decide which representations to
        # trust. Identical errors imply equal weights. Always include a zero
        # comparator when deciding if ANY correction can reach the model.
        losses = np.maximum(1.e-12, self.loss[1:]).reshape(HEADS, 3)
        mass = (losses.min()/losses)**8
        return mass/mass.sum()

    def _monitor(self, r, forecast):
        # A single surprising observation does not erase a stable history.
        # Keep testing the same branch during a run of contradictions.
        # Never invert a motor, assign sentiment, or train on the other action.
        if self.watch is None and self.segment >= MIN_PAIRS and self.loss[0] > 1.e-10:
            best = int(self.loss[1:].argmin())
            if self.loss[1+best] < .75*self.loss[0]:
                self.watch = best
        if self.watch is None:
            return
        pred = forecast[self.watch]
        if pred@pred > 1.e-7 and r@pred < -.25*(pred@pred):
            self.contrary += 1
            if self.contrary < 3:
                return
            # The lifetime bank is never cleared or relearned. Start a new
            # short segment on the observed change, not a fictitious target.
            self.breaks += 1
            self.segment = 0
            self.loss.fill(0.)
            for bank in (self.gram,self.cross,self.mass,self.means,self.m2):
                bank[0].fill(0.)
        self.contrary = 0
        self.watch = None

    def learn(self, x, prior, measured, action, day):
        """One verified adjacent pair only. The observation belongs to its LEFT side."""
        x = vector(x, WIDTH)
        b = vector(prior, 2, -16., 16.)
        y = vector(measured, 2)
        if (type(action) is not int or action not in (0, 1) or type(day) is not int or
                (self.last_day is not None and day < self.last_day)):
            raise ValueError("invalid ordered feedback")
        # Symmetric winsorisation at the maximum correction, not a utility.
        r = np.clip(y - b, -LIMIT, LIMIT)
        forecast = self.candidate(x).reshape(-1, 2)
        prior_errors = np.vstack((r, forecast - r))
        self.loss = .965*self.loss + np.square(prior_errors).mean(axis=1)
        self._monitor(r, forecast)
        self.gram = DECAY[:, None, None]*self.gram + np.outer(x, x)
        self.cross = DECAY[:, None, None]*self.cross + np.outer(x, r)
        reg = self.gram + RIDGE
        self.weights = np.linalg.solve(reg, self.cross)
        self.skip = np.linalg.solve(reg[:, :SKIP, :SKIP], self.cross[:, :SKIP])
        self.hidden = np.linalg.solve(reg[:, HIDDEN, :][:, :, HIDDEN], self.cross[:, HIDDEN])
        if not all(np.isfinite(w).all() for w in (self.weights,self.skip,self.hidden)):
            raise ValueError("non-finite personal weights")
        # Weighted Welford update. No counterfactual observation for 1-action.
        self.mass *= DECAY[:, None]
        self.m2 *= DECAY[:, None]
        self.mass[:, action] += 1.
        diff = r - self.means[:, action]
        self.means[:, action] += diff/self.mass[:, action, None]
        self.m2[:, action] += np.sum(diff*(r-self.means[:, action]), axis=1)
        self.counts[action] += 1
        self.count += 1
        self.segment += 1
        self.days += int(day != self.last_day)
        self.last_day = day
        self.trace.append(self.confidence()[0])
        del self.trace[:-24]

    def confidence(self):
        """Time-ordered comparison to the same unchanged baseline read."""
        score = 1.-float(self.loss[1:].min())/max(1.e-12, float(self.loss[0]))
        if self.loss[0] <= 1.e-12 or score <= .14 or self.segment < 4:
            return 0., .5
        recent = min(1., float(self.routing()[0].sum()))
        if self.count < MIN_PAIRS or self.days < MIN_DAYS or min(self.counts) < MIN_ARM:
            return 0., recent
        ramp = min(1., (score-.14)/.32)
        return ramp * self.count/(self.count+1.) * (.2**self.contrary), recent

    def read(self, x):
        x = vector(x, WIDTH)
        strength, recent = self.confidence()
        if strength == 0.:
            return Output(np.zeros(2), 0., 0., recent)
        routes = self.routing()
        mix = routes.sum(axis=1)
        predicted = np.einsum("ij,ijk->ik", routes, self.candidate(x))/np.maximum(1.e-15,mix[:,None])
        delta = strength*(mix @ predicted)
        # Which action historically preceded a change like the prediction?
        # Equal total weight per action, independent of how often it was taken.
        # A sign flip of BOTH measured axes leaves the policy invariant.
        direction = self.means[:, 0] - self.means[:, 1]
        centered = predicted - self.means.mean(axis=1)
        mass = self.mass.min(axis=1)
        scatter = (np.maximum(0., self.m2) / np.maximum(1., self.mass-1.)).mean(axis=1)
        d2 = np.square(direction).sum(axis=1)
        z2 = np.square(centered).sum(axis=1)
        denom = np.sqrt((d2 + 2*scatter/np.maximum(1., mass)) *
                        (z2 + scatter + 1.e-10))
        evidence = np.sum(direction*centered, axis=1)/np.maximum(1.e-10, denom)
        # Suppress weak or noisy arm separation even if the forward model
        # predicts well. A reliable forecast is not itself a preference.
        separation = np.maximum(0., 1.-4.*scatter/np.maximum(1.e-12, mass*d2))
        support = np.where(mass >= 2., mass/(mass+4.), 0.)*separation
        shift = MAX_LOGIT * strength * float(mix @ (support*np.clip(evidence, -1., 1.)))
        return Output(delta, shift, strength, recent)

    def report(self):
        strength, recent = self.confidence()
        return dict(pairs=self.count, days=self.days, samples=list(self.counts),
                    minPairs=MIN_PAIRS, minDays=MIN_DAYS, minArm=MIN_ARM,
                    coefficients=COEFFICIENTS, centers=CENTROIDS,
                    norm=math.sqrt(sum(float(np.square(w).sum())
                                       for w in (self.weights,self.skip,self.hidden))),
                    strength=strength, breaks=self.breaks,
                    representation=self.routing().sum(axis=0).tolist(),
                    recent=recent, trace=list(self.trace))


def with_lag(p, shift):
    """Add one bounded log odds adjustment, preserving structural zeros."""
    if not 0. <= p <= 1. or not -MAX_LOGIT <= shift <= MAX_LOGIT:
        raise ValueError("invalid personal policy")
    if p in (0., 1.) or not shift:
        return float(p)
    return float(p / (p + (1.-p)*math.exp(-shift)))
