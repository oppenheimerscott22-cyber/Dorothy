"""V4L experimental, reversible forecast calibration. No action or reward.

The underlying V4J learner is unchanged. Only a same-peer future contact can
score each forecast. The sole cross-peer statistic is one anonymous vector sum
and its count within this individual. Never pool context, words, sketches,
identity, actions or per-peer coefficients. All other history is peer-local.
"""
from dataclasses import dataclass

import numpy as np

from resonance import CHANNELS, DIM, Resonance, _array, _check

_K = len(CHANNELS)
_LOW = np.array([-1., -1., 0., 0., 0., -1.])
_CENTER = (_LOW + 1.) / 2.  # range center, not a reward or assigned direction
_CAP = 48
_WIDTH = .125
_HALF = np.array([2., 16.])
_D = 12 + 8 * _K
_VERSION = 'V4L.1'


@dataclass
class _Local:
    origin: int               # prior contacts on migration, else 0
    sensor: np.ndarray
    history: np.ndarray       # inputs and alternatives scored only when realized
    error: np.ndarray
    shared: np.ndarray | None  # aggregate available when this read was issued

    def dump(self):
        return dict(origin=self.origin, sensor=self.sensor.tolist(),
                    history=self.history.tolist(), error=self.error.tolist(),
                    shared=None if self.shared is None else self.shared.tolist())

    @classmethod
    def load(cls, state, raw):
        _check(type(state) is dict)
        contacts = raw['contacts']
        origin = state.get('origin')
        _check(type(origin) is int and 0 <= origin < contacts)
        x = _array(state.get('sensor'), (12,), 0., 1.)
        err = _array(state.get('error'), (_K,), -2., 2.)
        _check(contacts > 1 or not err.any())
        _check('shared' in state)
        shared = state['shared']
        if shared is not None:
            _check(contacts > 1)
            shared = _array(shared, (_K,), _LOW, 1.)
        used = min(_CAP, max(0, contacts - max(2, origin + 1)))
        if used:
            lower = np.concatenate([np.zeros(12), np.tile(_LOW, 8)])
            hist = _array(state.get('history'), (used, _D), lower - 1.e-12, 1. + 1.e-12)
            _check(np.all(np.isin(hist[:, -2], [0., 1.])))
            _check(np.array_equal(hist[-1, -_K:], raw['observed'])
                   and np.array_equal(hist[-1, -_K:] - hist[-1, -2 * _K:-_K], err))
        else:
            _check(state.get('history') == [])
            hist = np.empty((0, _D))
        if contacts > 1:
            previous = raw['observed'] - err
            _check(np.all(previous >= _LOW - 1.e-12) and np.all(previous <= 1. + 1.e-12))
        return cls(origin, x, hist, err, shared)

    def fit(self):
        """Local control variates at two time scales; bounded convex mixing.

        For each ordered pair B (reference), A (alternative), minimize prior
        weighted squared residual of B + w*(A-B), with a unit-free one-sample
        penalty. A switch can unwind prior evidence. No previous proposal is
        recomputed using today's measurement.
        """
        if not len(self.history):
            return np.zeros((4, _K)), np.ones(_K)
        h = self.history
        distance = np.square(h[:, :12] - self.sensor).sum(1)
        kernel = np.exp(-distance / (2. * _WIDTH ** 2))
        age = np.arange(len(h) - 1, -1, -1)
        weight = kernel[None] * .5 ** (age[None] / _HALF[:, None])
        mass = weight.sum(1)
        raw, short, pool, prior, agnostic, private, issued, y = np.split(h[:, 12:], 8, axis=1)
        diffs = np.stack([np.broadcast_to(-_CENTER, y.shape), pool - prior,
                          short - raw, private - agnostic], axis=1)
        residual = np.stack([y - _CENTER, y - prior, y - raw, y - agnostic], axis=1)

        def sums(v):
            return (weight @ v.reshape(len(h), -1)).reshape(2, 4, _K)

        penalty = sums(residual ** 2) / np.maximum(1., mass[:, None, None])
        slope = sums(diffs * residual) / (sums(diffs ** 2) + penalty + 1.e-16)
        # The mixture's realized residuals, not re-estimated in-sample errors.
        variance = (1. + weight @ np.square(y - issued)) / (1. + mass[:, None])
        return np.clip(slope, 0., 1.).mean(0), variance.mean(0)


def _read(raw, state):
    """Return a public audit and one unscored local row, without mutating state."""
    if not raw:
        return {}, None
    p = np.asarray(raw['expected'])
    short = np.asarray(raw['recent'])
    if state is None or not raw['count']:
        # Migrated V4J predictions were actually issued as-is. A new peer is
        # entirely cold even if the anonymous aggregate already has examples.
        known = float(raw['count'] != 0)
        return dict(raw, originalExpected=p.tolist(), personalExpected=p.tolist(),
                    personalWeight=[known] * _K, sharedWeight=[0.] * _K,
                    neutralWeight=[0.] * _K, coldWeight=[1. - known] * _K,
                    specialistWeight=[0.] * _K), None
    (cold, shared, specialist, personal), variance = state.fit()
    pool = _CENTER if state.shared is None else state.shared
    prior = _CENTER * (1. - cold)
    agnostic = prior + shared * (pool - prior)
    local = p + specialist * (short - p)
    mean = agnostic + personal * (local - agnostic)
    w_cold = (1. - personal) * (1. - shared) * cold
    w_shared = (1. - personal) * shared if state.shared is not None else np.zeros(_K)
    w_neutral = np.maximum(0., 1. - personal - w_shared - w_cold)
    variance += personal * (1. - personal) * np.square(local - agnostic)
    reliability = raw['confidence'] * personal
    features = reliability * np.stack([mean, (short - raw['long']) / 2., state.error / 2.])
    audit = dict(raw, originalExpected=p.tolist(), personalExpected=local.tolist(),
                 personalWeight=personal.tolist(), sharedWeight=w_shared.tolist(),
                 neutralWeight=w_neutral.tolist(), coldWeight=w_cold.tolist(),
                 specialistWeight=specialist.tolist(), expected=mean.tolist(),
                 error=state.error.tolist(), sigma=np.sqrt(np.minimum(1., variance)).tolist(),
                 confidence=float(reliability.mean()), features=features.reshape(DIM).tolist())
    point = np.concatenate([state.sensor, p, short, pool, prior, agnostic, local, mean])
    return audit, point


class ReliableResonance:
    """Drop-in experimental alternative to Resonance, strictly one individual.

    load() also accepts a V4J snapshot. It retains the true outstanding V4J
    forecast but invents neither previous errors nor historical shared totals.
    Never load a V4L snapshot as V4J.
    """
    def __init__(self):
        self._base = Resonance()
        self._local = {}
        self._n = 0
        self._sum = np.zeros(_K)

    @property
    def turns(self):
        return self._base.turns

    @property
    def at(self):
        return self._base.at

    def summary(self, peer):
        return _read(self._base.summary(peer), self._local.get(peer))[0]

    def _proposal(self, peer, text, sensors, at):
        raw = self._base.preview(peer, text, sensors, at)
        previous = self._base.summary(peer)
        state = self._local.get(peer)
        older, pending = _read(previous, state)
        origin = state.origin if state is not None else previous.get('contacts', 0)
        history = state.history if state is not None else np.empty((0, _D))
        n, total, shared = self._n, self._sum, None
        error = np.zeros(_K)
        if raw['observed'] is not None:
            y = np.asarray(raw['observed'])
            error = y - older['expected']
            n, total = n + 1, total + y
            if n >= 8:
                shared = (total + _CENTER) / (n + 1.)
            if pending is not None:
                item = np.concatenate([pending, y])
                history = np.vstack([history[-(_CAP - 1):], item])
        step = _Local(origin, np.array(sensors, dtype='d', copy=True), history, error, shared)
        audit = _read(raw, step)[0]
        return audit, step, n, total

    def preview(self, peer, text, sensors, at):
        return self._proposal(peer, text, sensors, at)[0]

    def observe(self, peer, text, sensors, at, post, reply, *, delivered_at=None):
        audit, step, n, total = self._proposal(peer, text, sensors, at)
        # The single V4J receipt validates the actual post/reply before commit.
        self._base.observe(peer, text, sensors, at, post, reply, delivered_at=delivered_at)
        self._local[peer] = step
        self._n, self._sum = n, total
        return audit

    def dump(self):
        return dict(version=_VERSION, base=self._base.dump(),
                    resolved=self._n, total=self._sum.tolist(),
                    local={peer: row.dump() for peer, row in self._local.items()})

    @classmethod
    def load(cls, record):
        result = cls()
        if record is None:
            return result
        _check(type(record) is dict)
        if record.get('version') == 1:
            result._base = Resonance.load(record)
            return result
        _check(record.get('version') == _VERSION and type(record.get('base')) is dict)
        result._base = Resonance.load(record['base'])
        n, local = record.get('resolved'), record.get('local')
        _check(type(n) is int and 0 <= n <= result.turns and type(local) is dict)
        totals = _array(record.get('total'), (_K,), _LOW * n, n)
        rows = record['base']['peers']
        _check(local.keys() <= rows.keys())
        observed = 0
        for peer, row in local.items():
            contacts = rows[peer]['contacts']
            state = _Local.load(row, result._base.summary(peer))
            _check(n >= 8 or state.shared is None)
            if contacts > 1 and n >= 8 and rows[peer]['serial'] == result.turns:
                _check(np.array_equal(state.shared, (totals + _CENTER) / (n + 1.)))
            observed += contacts - max(1, state.origin)
            result._local[peer] = state
        _check(observed == n)
        result._n, result._sum = n, totals
        return result
