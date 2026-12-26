"""V4L.2: per-channel prequential expert weighting, one instance per life.

Every candidate forecasts the same observable next-contact transition.
The model never sees a future return, experimental phase, role or reward.
It consumes the previous V4J/V4L forecasts unchanged, not action choices.
No new cross-peer information is pooled by this layer.
"""
from dataclasses import dataclass

import numpy as np

from resonance import CHANNELS, DIM, _array, _check
from reliability import ReliableResonance

EXPERTS = ('J', 'L', 'mean', 'recency', 'continuation', 'sensor')
_K = len(CHANNELS)
_E = len(EXPERTS)
_LIMIT = 48
_LOW = np.array([-1., -1., 0., 0., 0., -1.])
_D = 12 + (3 + _E) * _K  # context, lag, measurement, 6 losses, issued residual
_SCHEMA = 'V4L2.1'


@dataclass
class _Bank:
    origin: int
    sensor: np.ndarray
    history: np.ndarray
    error: np.ndarray
    support: float

    def dump(self):
        return dict(origin=self.origin, sensor=self.sensor.tolist(),
                    history=self.history.tolist(), error=self.error.tolist(), support=self.support)

    @classmethod
    def load(cls, saved, raw, support):
        _check(type(saved) is dict)
        origin = saved.get('origin')
        _check(type(origin) is int and 0 <= origin < raw['contacts'])
        _check(type(saved.get('support')) is float and 0. <= saved['support'] <= 1.
               and abs(saved['support'] - support) < 1.e-10)
        x = _array(saved.get('sensor'), (12,), 0., 1.)
        e = _array(saved.get('error'), (_K,), -2., 2.)
        n = min(_LIMIT, raw['contacts'] - origin - 1)
        if n:
            lower = np.concatenate([np.zeros(12), _LOW, _LOW, np.zeros(_K * _E), -np.ones(_K) * 2.])
            upper = np.concatenate([np.ones(24), np.ones(_K * _E) * 4., np.ones(_K) * 2.])
            h = _array(saved.get('history'), (n, _D), lower, upper + 1.e-12)
            _check(np.array_equal(h[-1, 18:24], raw['observed'])
                   and np.array_equal(h[-1, -_K:], e)
                   and np.array_equal(h[1:, 12:18], h[:-1, 18:24])
                   and np.all(np.isin(h[:, 22], [0., 1.])))
        else:
            _check(saved.get('history') == [])
            h = np.empty((0, _D))
        if raw['observed'] is None:
            _check(not e.any())
        else:
            before = raw['observed'] - e
            _check(np.all(before >= _LOW - 1.e-12) and np.all(before <= 1. + 1.e-12))
        return cls(origin, x, h, e, saved['support'])

    def forecast(self, raw):
        """Read a bounded local window. A target enters only after a real return."""
        h = self.history
        n = len(h)
        paths = np.zeros((_E, _K))
        paths[0], paths[1] = raw['originalExpected'], raw['expected']
        weights = np.zeros_like(paths)
        weights[0] = 1.
        if not n:
            return paths, weights, np.ones(_K)
        y = h[:, 18:24]
        age = np.arange(n - 1, -1, -1)
        near = .5 ** (age / 3.)
        decay = .5 ** (age / 16.)
        mean = y.mean(0)
        paths[2], paths[3] = mean, near @ y / near.sum()
        # A kernel forecast in lagged outcomes or contemporaneous sensors.
        # One local-mean pseudo-observation limits extrapolation to novel contexts.
        for k, past, query in ((4, h[:, 12:18], raw['observed']), (5, h[:, :12], self.sensor)):
            d2 = np.square(past - query).sum(1)
            w = decay * np.exp(-.5 * d2 / (.35 ** 2))
            paths[k] = (w @ y + mean) / (w.sum() + 1.)
        scale = (1. + decay @ np.square(h[:, -_K:])) / (1. + decay.sum())
        # No meaningful comparison at a source's initially untrained read.
        # After it falls out of the window, all retained comparisons are usable.
        score = decay.copy()
        if raw['contacts'] - self.origin - 1 <= _LIMIT:
            score[0] = 0.
        if score.sum():
            loss = (score @ h[:, 24:-_K]).reshape(_E, _K)
            relative = (loss + 1.e-12) / (loss.mean(0) + 1.e-12)
            coeff = np.exp(-2. * np.sqrt(score.sum()) * (relative - relative.min(0)))
            weights = coeff / coeff.sum(0)
        return paths, weights, scale


def _read(raw, bank):
    if not raw:
        return {}, None
    if bank is None:
        # A pre-upgrade forecast is still the one that must be scored next.
        w = np.zeros((_E, _K))
        w[1] = 1.
        return dict(raw, calibratedExpected=list(raw['expected']), expertWeights=w.tolist()), None
    paths, weights, scale = bank.forecast(raw)
    extra = dict(calibratedExpected=list(raw['expected']), expertWeights=weights.tolist())
    if not raw['count']:
        return dict(raw, **extra), paths
    mean = np.clip((weights * paths).sum(0), _LOW, 1.)
    sigma = np.sqrt(np.minimum(1., scale + (weights * np.square(paths - mean)).sum(0)))
    # Only the embedded V4L expert can use anonymous totals, midpoint or zero.
    # Keep those contributions explicit rather than counting them as local evidence.
    shared, neutral, cold = (weights[1] * raw[name + 'Weight']
                             for name in ('shared', 'neutral', 'cold'))
    local = np.clip(1. - shared - neutral - cold, 0., 1.)
    personal = (weights[0] * paths[0] + (weights[2:] * paths[2:]).sum(0)
                + weights[1] * raw['personalWeight'] * raw['personalExpected'])
    conditional = np.divide(personal, local, out=np.zeros_like(personal), where=local > 1.e-12)
    confidence = bank.support * local
    drift = np.subtract(raw['recent'], raw['long']) / 2.
    features = confidence * np.stack([mean, drift, bank.error / 2.])
    audit = dict(raw, **extra, expected=mean.tolist(), error=bank.error.tolist(),
                 sigma=sigma.tolist(), confidence=float(confidence.mean()),
                 personalExpected=np.clip(conditional, _LOW, 1.).tolist(),
                 personalWeight=local.tolist(), sharedWeight=shared.tolist(),
                 neutralWeight=neutral.tolist(), coldWeight=cold.tolist(),
                 features=features.reshape(DIM).tolist())
    return audit, paths


class AdaptiveResonance:
    """API-compatible experiment. Call observe once per externally validated receipt.

    The V4J and V4L submodels have a single shared receipt boundary. Every
    migration retains the actual previous read. Prior data are not rescored
    as though a newly added expert had made a prediction in the past.
    """
    def __init__(self):
        self._layer = ReliableResonance()
        self._banks = {}

    @property
    def turns(self):
        return self._layer.turns

    @property
    def at(self):
        return self._layer.at

    def _last(self, peer):
        return _read(self._layer.summary(peer), self._banks.get(peer))

    def summary(self, peer):
        return self._last(peer)[0]

    def _next(self, peer, sensors, raw, support, prior):
        old, candidates = prior
        state = self._banks.get(peer)
        start = state.origin if state else old.get('contacts', 0)
        history = state.history if state else np.empty((0, _D))
        error = np.zeros(_K)
        if raw['observed'] is not None:
            y = np.asarray(raw['observed'])
            error = y - old['expected']
            if candidates is not None:
                lag = old['observed'] or [0.] * _K
                losses = np.square(candidates - y).reshape(-1)
                row = np.concatenate([state.sensor, lag, y, losses, error])
                history = np.vstack([history[-(_LIMIT - 1):], row])
        step = _Bank(start, np.array(sensors, dtype='d', copy=True), history, error, support)
        return _read(raw, step)[0], step

    def preview(self, peer, text, sensors, at):
        prior = self._last(peer)
        raw = self._layer.preview(peer, text, sensors, at)
        # Same underlying read, not a second update. Bound support by V4J's
        # finite-evidence signal, even if the new alternatives all agree.
        support = self._layer._base.preview(peer, text, sensors, at)['confidence']
        return self._next(peer, sensors, raw, support, prior)[0]

    def observe(self, peer, text, sensors, at, post, reply, *, delivered_at=None):
        prior = self._last(peer)
        raw = self._layer.observe(peer, text, sensors, at, post, reply, delivered_at=delivered_at)
        support = self._layer._base.summary(peer)['confidence']
        audit, step = self._next(peer, sensors, raw, support, prior)
        self._banks[peer] = step
        return audit

    def dump(self):
        return dict(version=_SCHEMA, embedded=self._layer.dump(),
                    banks={key: row.dump() for key, row in self._banks.items()})

    @classmethod
    def load(cls, record):
        s = cls()
        if record is None:
            return s
        _check(type(record) is dict)
        if record.get('version') in (1, 'V4L.1'):
            s._layer = ReliableResonance.load(record)
            return s
        _check(record.get('version') == _SCHEMA and type(record.get('embedded')) is dict
               and record['embedded'].get('version') == 'V4L.1'
               and type(record.get('banks')) is dict)
        s._layer = ReliableResonance.load(record['embedded'])
        for key, item in record['banks'].items():
            base = s._layer._base.summary(key)
            _check(bool(base))
            s._banks[key] = _Bank.load(item, base, base['confidence'])
        return s
