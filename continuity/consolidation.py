"""Contact-local sleep consolidation of already measured prediction errors.

No clock, words, actions, rewards or database. A sealed wake can freeze a
candidate, never promote it. Only LATER measured pairs validate it. This is
a bounded residual inside the original predictor, not an extra decision.
"""
from collections import deque
import math

import numpy as np

from plasticity import LIMIT, Output


FORMAT = "rest/2401.2"
FAST, SLOW = 7, 56                     # observed UTC dates, not elapsed silence
MIN_PAIRS, MIN_DAYS, MIN_CYCLES = 8, 4, 2
TEST, TEST_DAYS, WINDOW = 12, 4, 24
MIX, MAX_OFFSET, MIN_OFFSET = .18, .10, .002
MAX_ID = (1 << 48) - 1


def _check(test):
    if not test:
        raise ValueError("invalid consolidation data")


def _int(v, low=0, high=MAX_ID):
    return type(v) is int and low <= v <= high


def _pair(x, bound):
    a = np.asarray(x)
    _check(a.shape == (2,) and a.dtype.kind in "iuf")
    x, y = float(a[0]), float(a[1])
    _check(abs(x) <= bound and abs(y) <= bound)
    return x, y


def _clip(v, limit=LIMIT):
    return max(-limit, min(limit, v))


# Each tuple starts with UTC day, first origin, last receipt, number of
# observations. Extra fields are sums. Multiple wakes cannot multiply a day.
def _append(rows, row):
    if rows and row[0] == rows[-1][0]:
        prev = rows.pop()
        row = (prev[0], prev[1], row[2], *(x+y for x, y in zip(prev[3:], row[3:])))
    rows.append(row)


def _mean(rows, col):
    return sum(r[col]/r[3] for r in rows)/len(rows) if rows else 0.


def _trend(rows, span):
    recent = list(rows)[-span:]
    return [_mean(recent, j) for j in (4, 5)]


def _propose(rows):
    """Equal weight per date; no assumption that either sign is good."""
    fast, slow = _trend(rows, FAST), _trend(rows, SLOW)
    recent = list(rows)[-FAST:]
    offsets = []
    for j, (a, b) in enumerate(zip(fast, slow)):
        agreeing = sum(v[j+4]*a > 0. for v in recent)
        if abs(a) < MIN_OFFSET or agreeing*4 < 3*len(recent):
            offsets.append(0.)
        else:
            # When the long record points the other way, only the recent
            # estimate competes. It still starts over on future evidence.
            estimate = (2.*a+b)/3. if a*b > 0. and abs(a-b) <= abs(a) else a
            offsets.append(_clip(estimate, MAX_OFFSET))
    return tuple(offsets)


def _errors(rows):
    return [_mean(rows, j) for j in (4, 5, 6)]


def _beats(rows):
    original, awake, trial = _errors(rows)
    return trial + 1.e-12 < .85*min(original, awake)


def _gate(scores):
    """Derive both flags from data, never from a persisted approval bit."""
    if not scores:
        return False, False
    if scores[-1][8]:  # a pronounced counterexample vetoes the next use
        return False, True
    if len(scores) < TEST_DAYS or sum(min(4, r[3]) for r in scores) < TEST:
        return False, False
    rows = list(scores)
    cut = len(rows)//2
    # Require improvement in both chronological halves, not one good day.
    # Also check the tail, and require the trial to win on most days.
    won = sum(r[6] < min(r[4], r[5]) and 2*r[7] > r[3] for r in rows)
    ok = (won*4 >= len(rows)*3 and _beats(rows[:cut]) and _beats(rows[cut:])
          and _beats(rows[-2:]))
    return ok, not ok


class Consolidation:
    """One instance per individual, contact and learning origin.

    The owner supplies only admitted consecutive pairs and real wake event
    IDs, in journal order. Paused histories must not call read or observe.
    Reset/exclusion is handled by replaying the filtered journal from scratch.
    """
    def __init__(self):
        self.count = self.consolidated = self.cycles = self.days = 0
        self.cursor = self.last_wake = self._observed_days = 0
        self._pending = deque(maxlen=SLOW)
        self._sealed = deque(maxlen=SLOW)
        self._train = ()
        self._born = 0
        self._offset = (0., 0.)
        self._scores = deque(maxlen=WINDOW)
        self._active = self._veto = False

    def _adjust(self, control):
        return tuple(_clip(a+MIX*b) for a, b in zip(control, self._offset))

    def strength(self):
        return MIX if self._active else 0.

    def read(self, reference):
        """Pure: no scoring or training, not even during a second ablation read."""
        if not self._active:
            return reference
        control = _pair(reference.delta, LIMIT)
        candidate = self._adjust(control)
        if candidate == control:
            return reference
        return Output(np.asarray(candidate), reference.shift,
                      max(reference.strength, MIX), reference.recent)

    def _score(self, day, left, right, target, awake):
        candidate = self._adjust(awake)
        residual = tuple(y-a for y, a in zip(target, awake))
        diff = tuple(c-a for c, a in zip(candidate, awake))
        norm = sum(d*d for d in diff)
        dot = sum(x*d for x, d in zip(residual, diff))
        base = sum(y*y for y in target)*.5
        original = sum(r*r for r in residual)*.5
        trial = sum((y-c)**2 for y, c in zip(target, candidate))*.5
        contrary = int(norm > 1.e-7 and
                       (dot < -.25*norm or trial > 4.*min(base, original)+1.e-7))
        _append(self._scores, (day, left, right, 1, base, original, trial,
                               int(trial < min(base, original)), contrary))
        self._active, self._veto = _gate(self._scores)

    def observe(self, origin, receipt, day, target, awake):
        """One completed pair. Both inputs are relative to the same base.

        target = measured change - original base. awake = the *logged*
        personal delta before this layer, not a replay with today's weights.
        """
        _check(_int(origin, 1) and _int(receipt, 2) and receipt == origin+1 and _int(day))
        if receipt == self.cursor and self._pending and self._pending[-1][2] == receipt:
            return False
        last = self._pending or self._sealed
        _check((not last or day >= last[-1][0]) and origin >= self.cursor
               and (self._pending or origin > self.cursor))
        target = _pair(target, 17.)
        control = tuple(_clip(v) for v in _pair(awake, LIMIT+1.e-5))
        if self._train and not self._veto and day > self._train[-1][0]:
            self._score(day, origin, receipt, target, control)
        self._observed_days += int(not last or day != last[-1][0])
        residual = tuple(_clip(y-a) for y, a in zip(target, control))
        _append(self._pending, (day, origin, receipt, 1, *residual))
        self.cursor = receipt
        self.count += 1
        return True

    def wake(self, wake_id):
        """Seal pending dates once. Empty wakes do not generate observations."""
        _check(_int(wake_id, 1) and (wake_id > self.cursor or
                                     wake_id == self.cursor and not self._pending))
        self.cursor = wake_id
        if not self._pending:
            return False
        for row in self._pending:
            _append(self._sealed, row)
        self._pending.clear()
        self.days = self._observed_days
        self.consolidated = self.count
        self.cycles += 1
        self.last_wake = wake_id
        if ((not self._train or self._veto) and self.consolidated >= MIN_PAIRS
                and self.days >= MIN_DAYS and self.cycles >= MIN_CYCLES):
            self._offset = _propose(self._sealed)
            self._train = tuple(self._sealed) if any(self._offset) else ()
            self._born = wake_id if self._train else 0
            self._scores.clear()
            self._active = self._veto = False
        return True

    def report(self):
        base, awake, trial = _errors(self._scores)
        return dict(pairs=self.count, pending=self.count-self.consolidated,
                    consolidated=self.consolidated, cycles=self.cycles, days=self.days,
                    lastWake=self.last_wake, minDays=MIN_DAYS, minPairs=MIN_PAIRS,
                    minCycles=MIN_CYCLES, fast=_trend(self._sealed, FAST),
                    slow=_trend(self._sealed, SLOW), born=self._born,
                    sources=[self._train[0][1], self._train[-1][2]] if self._train else [],
                    tested=sum(r[3] for r in self._scores), required=TEST,
                    effective=sum(min(4, r[3]) for r in self._scores),
                    testDays=len(self._scores), requiredDays=TEST_DAYS,
                    baselineMse=awake, sharedMse=base, candidateMse=trial,
                    active=self._active, strength=self.strength(), veto=self._veto)

    def dump(self):
        return dict(format=FORMAT, count=self.count, consolidated=self.consolidated,
                    cursor=self.cursor, lastWake=self.last_wake, observed=self._observed_days,
                    cycles=self.cycles, days=self.days, born=self._born,
                    pending=list(map(list, self._pending)), sealed=list(map(list, self._sealed)),
                    train=list(map(list, self._train)), scores=list(map(list, self._scores)))

    @classmethod
    def restore(cls, data, cursor):
        """Verified-prefix cache only. Rebuild the offset and status from numbers."""
        s = cls()
        _check(_int(cursor) and type(data) is dict and data.keys() == s.dump().keys()
               and data["format"] == FORMAT)
        for name in ("cursor", "count", "consolidated", "lastWake", "cycles",
                     "observed", "days", "born"):
            _check(_int(data[name], 0, cursor))
        s.cursor, s.last_wake, s._born = data["cursor"], data["lastWake"], data["born"]
        s.count, s.consolidated = data["count"], data["consolidated"]
        s.cycles, s.days, s._observed_days = data["cycles"], data["days"], data["observed"]
        _check(s.days <= s.consolidated <= s.count and s.days <= s._observed_days <= s.count
               and s._born <= s.last_wake <= s.cursor and s.cycles <= s.consolidated
               and s.consolidated+2*s.cycles <= s.last_wake
               and s.count-s.consolidated+int(s.count > s.consolidated) <= s.cursor-s.last_wake
               and bool(s.last_wake) == bool(s.cycles) == bool(s.consolidated) == bool(s.days))
        s._pending.extend(_validated(data["pending"], SLOW, s.last_wake, s.cursor))
        s._sealed.extend(_validated(data["sealed"], SLOW, 0, s.last_wake-1))
        s._train = tuple(_validated(data["train"], SLOW, 0, s._born-1))
        s._scores.extend(_validated(data["scores"], WINDOW, s._born, s.cursor, scores=True))
        _check(len(s._sealed) == min(s.days, SLOW) and bool(s._pending) == (s.count > s.consolidated)
               and bool(s._train) == bool(s._born) and (not s._scores or s._train))
        for rows, total in ((s._sealed, s.consolidated), (s._pending, s.count-s.consolidated)):
            n = sum(r[3] for r in rows)
            _check(n <= total and (n == total or len(rows) == SLOW))
        if s._pending:
            _check(s._pending[-1][2] == s.cursor and
                   (not s._sealed or s._pending[0][0] >= s._sealed[-1][0]))
            extra = int(bool(s._sealed) and s._pending[0][0] == s._sealed[-1][0])
            _check(len(s._pending) == min(SLOW, s._observed_days-s.days+extra))
        else:
            _check(s._observed_days == s.days)
        if s._train:
            _check(s.cycles >= MIN_CYCLES and len(s._train) >= MIN_DAYS
                   and sum(r[3] for r in s._train) >= MIN_PAIRS and
                   s._train[-1][0] <= s._sealed[-1][0])
            if s._born == s.last_wake:
                _check(s._train == tuple(s._sealed))
            s._offset = _propose(s._train)
            _check(any(s._offset))
            if s._scores:
                _check(s._scores[0][0] > s._train[-1][0] and
                       s._scores[-1][0] <= (s._pending or s._sealed)[-1][0] and
                       sum(r[3] for r in s._scores)+sum(r[3] for r in s._train) <= s.count)
            s._active, s._veto = _gate(s._scores)
        return s


def _validated(rows, limit, after, end, *, scores=False):
    _check(type(rows) is list and len(rows) <= limit)
    day = -1
    for i, r in enumerate(rows):
        _check(type(r) is list and len(r) == (9 if scores else 6)
               and _int(r[0], day+1) and _int(r[1], after+int(i == 0), end)
               and _int(r[2], r[1]+1, end) and _int(r[3], 1, r[2]-r[1]))
        if scores:
            _check(all(type(x) is float and 0. <= x <= 300.*r[3] for x in r[4:7])
                   and _int(r[7], 0, r[3]) and _int(r[8], 0, int(i == len(rows)-1)))
        else:
            _check(all(type(x) is float and abs(x) <= (LIMIT+1.e-12)*r[3] for x in r[4:]))
        day, after = r[0], r[2]
        yield tuple(r)
