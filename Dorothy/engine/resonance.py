"""Local, prequential next-contact model. No vocabulary, reward or action.

Only the order of confirmed encounters matters. At the next contact with the
SAME source, the previous forecast becomes measurable. A preview computes that
transition privately; only observe() publishes it. A missing return is censored,
not a negative example. Gaps may contain care or other speakers' turns: these
are observational predictions, not causal assignments to the other person.
"""
from dataclasses import dataclass
import hashlib
import math
import unicodedata

import numpy as np


CHANNELS = ('energy', 'load', 'overlap', 'gap', 'continuity', 'volume')
K = len(CHANNELS)
DIM = 3 * K
_LOW = np.array([-1., -1., 0., 0., 0., -1.])
_SKETCH = 16
_P = 1 + _SKETCH + 12 + 2       # intercept, content, sensors, input & prior reply sizes
_N = _P + K
_TRI = np.tril_indices(_N)
_DECAY = np.array([.5 ** (1 / 3), 1.])  # three same-source transitions vs. lifetime
_LOSS_DECAY = .5 ** (1 / 4)
_PRIOR = np.eye(_P)
_PRIOR[0, 0] = .25             # ridge shrinkage to zero; no preferred signs
_MAX = 2 ** 48


def _check(ok):
    if not ok:
        raise ValueError('invalid resonance event or snapshot')


def _num(x):
    return (isinstance(x, (int, float, np.integer, np.floating))
            and not isinstance(x, (bool, np.bool_)) and -_MAX <= x <= _MAX)


def _array(value, shape, low, high):
    _check(isinstance(value, (list, tuple, np.ndarray)))
    items = np.asarray(value, dtype=object)
    _check(items.shape == shape and all(_num(x) for x in items.flat))
    a = items.astype('d')
    _check(np.all((low <= a) & (a <= high)))
    return a


def _peer(key):
    _check(type(key) is str and 0 < len(key) <= 128 and key.strip() and key.isprintable())


def _time(t):
    _check(_num(t) and 0 <= t < 253402300799)
    return float(t)


def _size(text, limit):
    _check(type(text) is str and 0 < len(text) <= limit)
    n = len(text.strip())
    _check(n)
    return n / (n + 140.)


def _sketch(text):
    """Stable signed character bigram sketch. No words, IDs or raw text stored."""
    s = ' '.join(unicodedata.normalize('NFKC', text).casefold().split())
    s = '\x02' + s + '\x03'
    z = np.zeros(_SKETCH)
    for i in range(len(s) - 1):
        a, b = hashlib.blake2s(s[i:i + 2].encode('utf8'), digest_size=2).digest()
        z[a % _SKETCH] += 1 if b & 1 else -1
    length = float(np.linalg.norm(z))
    if not length:  # rare complete cancellation
        z[hashlib.blake2s(s.encode('utf8')).digest()[0] % _SKETCH] = 1.
        return z
    return z / length


@dataclass
class _Trace:
    serial: int
    at: float
    contacts: int
    x: np.ndarray
    moment: np.ndarray
    loss: np.ndarray
    observed: np.ndarray | None
    error: np.ndarray
    post: np.ndarray | None = None
    delivered: float = 0.

    def read(self):
        """Two independent online multi-output ridge fits. No refit of old forecasts."""
        count = self.contacts - 1
        mass = self.moment[:, 0, 0, None]
        gram = self.moment[:, :_P, :_P]
        cross = self.moment[:, :_P, _P:]
        squares = self.moment[:, _P:, _P:].diagonal(axis1=1, axis2=2)
        rhs = np.concatenate([cross, np.broadcast_to(self.x[None, :, None], (2, _P, 1))], axis=2)
        fit = np.linalg.solve(gram + _PRIOR, rhs)
        w = fit[:, :, :K]
        leverage = fit[:, :, K] @ self.x
        pred = np.clip(self.x @ w, _LOW, 1.)
        # Per-channel inverse past squared error. A draw or no evidence gives 1/2.
        weights = (self.loss[::-1] + 1.e-12) / (self.loss.sum(0) + 2.e-12)
        mean = (weights * pred).sum(0)
        # Ridge residual + one unit of prior dispersion, query leverage and
        # disagreement. Sigma is a scale in channel units, not a coverage claim.
        rss = np.maximum(0., squares - (cross * w).sum(1))
        var = (1. + rss) / (1. + mass) * (1. + leverage[:, None])
        sigma = np.sqrt(np.minimum(1., (weights * (var + (pred - mean) ** 2)).sum(0)))
        # Predictive support, not probability of an emotion or of a good outcome.
        support = mass / (1. + mass) / (1. + leverage[:, None])
        reliability = (weights * support).sum(0) / (1. + sigma)
        features = reliability * np.stack([mean, (pred[0] - pred[1]) / 2., self.error / 2.])
        return dict(contacts=self.contacts, count=count, expected=mean.tolist(),
                    recent=pred[0].tolist(), long=pred[1].tolist(),
                    recentWeight=weights[0].tolist(), sigma=sigma.tolist(),
                    observed=None if self.observed is None else self.observed.tolist(),
                    error=self.error.tolist(), confidence=float(reliability.mean()),
                    features=features.reshape(DIM).tolist())

    def dump(self):
        return dict(serial=self.serial, at=self.at, contacts=self.contacts,
                    x=self.x.tolist(), post=self.post.tolist(), delivered=self.delivered,
                    moment=self.moment[:, _TRI[0], _TRI[1]].tolist(), loss=self.loss.tolist(),
                    observed=None if self.observed is None else self.observed.tolist(),
                    error=self.error.tolist())

    @classmethod
    def load(cls, d, turns):
        _check(type(d) is dict)
        serial, n = d.get('serial'), d.get('contacts')
        _check(type(n) is int and type(serial) is int and 1 <= n <= serial <= turns)
        t = _time(d.get('at'))
        x = _array(d.get('x'), (_P,), -1., 1.)
        _check(x[0] == 1. and abs(np.linalg.norm(x[1:1 + _SKETCH]) - 1.) < 1.e-10
               and np.max(np.abs(x[1 + _SKETCH:-2])) <= 1. / math.sqrt(12.)
               and 0 < x[-2] < 1 and 0 <= x[-1] < 1 and (x[-1] == 0.) == (n == 1))
        post = _array(d.get('post'), (2,), 0., 1.)
        delivered = d.get('delivered')
        _check(_num(delivered) and 0 < delivered < 1)
        packed = _array(d.get('moment'), (2, len(_TRI[0])), 1 - n, n - 1)
        moment = np.zeros((2, _N, _N))
        moment[:, _TRI[0], _TRI[1]] = packed
        moment[:, _TRI[1], _TRI[0]] = packed
        mass = np.array([(1. - _DECAY[0] ** (n - 1)) / (1. - _DECAY[0]), n - 1])
        _check(np.allclose(moment[:, 0, 0], mass, atol=1.e-9, rtol=1.e-12))
        _check(np.all(np.abs(moment) <= mass[:, None, None] + 1.e-8))
        try:
            np.linalg.cholesky(moment + (1. + mass[:, None, None]) * 1.e-10 * np.eye(_N))
        except np.linalg.LinAlgError as exc:
            raise ValueError('invalid resonance moments') from exc
        loss = _array(d.get('loss'), (2, K), 0., 4. / (1. - _LOSS_DECAY))
        error = _array(d.get('error'), (K,), -2., 2.)
        if n == 1:
            _check('observed' in d and d['observed'] is None and not loss.any() and not error.any())
            observed = None
        else:
            observed = _array(d.get('observed'), (K,), _LOW, 1.)
            _check(observed[4] in (0., 1.) and np.all(observed - error >= _LOW - 1.e-10)
                   and np.all(observed - error <= 1. + 1.e-10))
        return cls(serial, t, n, x, moment, loss, observed, error, post, delivered)


class Resonance:
    """One instance per individual, one bounded sufficient-statistic record per peer.

    Call preview before choosing a reply; call observe once per confirmed event,
    in global receipt order. An external receipt ledger provides deduplication.
    The first input has contacts=1, count=0 and a zero 18-vector.
    """
    def __init__(self):
        self._turns = 0
        self._at = 0.
        self._peers = {}

    @property
    def turns(self):
        return self._turns

    @property
    def at(self):
        return self._at

    def _event(self, peer, text, sensors, at):
        _peer(peer)
        at = _time(at)
        _check(at >= self._at and self.turns < _MAX - 1)
        sensor = _array(sensors, (12,), 0., 1.)
        size = _size(text, 4000)
        sketch = _sketch(text)
        old = self._peers.get(peer)
        x = np.concatenate([[1.], sketch, (sensor * 2. - 1.) / math.sqrt(12.),
                            [size, old.delivered if old else 0.]])
        serial = self.turns + 1
        if old is None:
            return _Trace(serial, at, 1, x, np.zeros((2, _N, _N)),
                          np.zeros((2, K)), None, np.zeros(K))
        gap = at - old.at
        y = np.array([sensor[1] - old.post[0], sensor[3] - old.post[1],
                      np.clip(sketch @ old.x[1:1 + _SKETCH], 0., 1.),
                      gap / (gap + 3600.), float(old.serial == self.turns), size - old.x[-2]])
        # Score the prior predictions BEFORE adding the now-resolved (old.x, y).
        prior = old.read()
        err = y - prior['expected']
        loss = _LOSS_DECAY * old.loss + (y - [prior['recent'], prior['long']]) ** 2
        z = np.concatenate([old.x, y])
        moment = _DECAY[:, None, None] * old.moment + np.outer(z, z)
        return _Trace(serial, at, old.contacts + 1, x, moment, loss, y, err)

    def preview(self, peer, text, sensors, at):
        return self._event(peer, text, sensors, at).read()

    def observe(self, peer, text, sensors, at, post, reply, *, delivered_at=None):
        row = self._event(peer, text, sensors, at)
        audit = row.read()  # independent of this receipt's actual post and wording
        # Resolve the previous observation at input, but start the NEXT
        # interval at display confirmation. Waiting for the reply is not
        # time the other person spent deciding when to come back.
        if delivered_at is not None:
            ack = _time(delivered_at)
            _check(ack >= row.at)
            row.at = ack
        row.post = _array(post, (2,), 0., 1.)
        row.delivered = _size(reply, 9000)
        self._peers[peer] = row
        self._at, self._turns = row.at, row.serial
        return audit

    def summary(self, peer):
        _peer(peer)
        row = self._peers.get(peer)
        return {} if row is None else row.read()

    def dump(self):
        return dict(version=1, turns=self.turns, at=self.at,
                    peers={key: row.dump() for key, row in self._peers.items()})

    @classmethod
    def load(cls, record):
        s = cls()
        if record is None:
            return s
        _check(type(record) is dict and type(record.get('version')) is int
               and record['version'] == 1)
        n, rows = record.get('turns'), record.get('peers')
        _check(type(n) is int and 0 <= n < _MAX and type(rows) is dict and len(rows) <= n)
        s._at = _time(record.get('at'))
        for key, row in rows.items():
            _peer(key)
            s._peers[key] = _Trace.load(row, n)
        # Check chronological feasibility even for interleaved peers.
        total = last = 0
        at = 0.
        for row in sorted(s._peers.values(), key=lambda v: v.serial):
            total += row.contacts
            _check(row.serial > last and total <= row.serial and row.at >= at)
            last, at = row.serial, row.at
        _check(total == last == n and at == s._at)
        s._turns = n
        return s
