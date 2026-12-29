"""Self-calibration projects: select a question from errors, test on later receipts.

Not a third motor policy or a reward. Terms like "above" and "below" refer to
signed numeric forecast residuals. The shadow alternative never edits the body.
"""
from collections import deque
import math
from statistics import median

HISTORY, TEST = 6, 4
AXES = ("精力", "负荷")


class Study:
    def __init__(self):
        self.recent = deque(maxlen=HISTORY)
        self.question = None
        self.last = None
        self.finished = self.supported = 0

    def observe(self, origin, receipt, day, error):
        """One observed change minus the prediction actually logged BEFORE it."""
        sample = [origin, receipt, day, float(error[0]), float(error[1])]
        if self.question is not None:
            q = self.question
            # The proposed offset was frozen on the discovery block. Do not
            # re-fit it to the four receipts on which it is judged.
            q["checks"].append(sample)
            if len(q["checks"]) == TEST:
                self.finished += 1
                self.supported += int(self._result(q)["supported"])
                self.last, self.question = q, None
            return
        self.recent.append(sample)
        if len(self.recent) < HISTORY or self.recent[0][2] == day:
            return
        candidates = []
        for axis in (0, 1):
            values = [v[3+axis] for v in self.recent]
            offset = median(values)
            if abs(offset) < .002 or sum(v*offset > 0. for v in values) < HISTORY-1:
                continue
            # Treat the axes symmetrically; no reward for a particular direction.
            baseline = sum(v*v for v in values)
            benefit = 1. - sum((v-offset)**2 for v in values) / baseline
            if benefit >= .35:
                candidates.append((benefit, axis, offset))
        if not candidates or (len(candidates) == 2 and
                              math.isclose(candidates[0][0], candidates[1][0], abs_tol=1.e-12)):
            return
        _, axis, offset = max(candidates)
        self.question = dict(axis=axis, offset=offset, history=list(self.recent), checks=[])
        self.recent.clear()

    @staticmethod
    def _result(q):
        if not q:
            return {}
        samples = [v[3+q["axis"]] for v in q["checks"]]
        n, offset = len(samples), q["offset"]
        base = sum(v*v for v in samples)/max(n, 1)
        trial = sum((v-offset)**2 for v in samples)/max(n, 1)
        wins = sum(abs(v-offset) < abs(v) for v in samples)
        return dict(axis=AXES[q["axis"]], offset=offset, observed=n, required=TEST,
                    sources=[q["history"][0][0], q["history"][-1][1]],
                    tested=[v[1] for v in q["checks"]], wins=wins,
                    baselineMse=base, trialMse=trial, done=n == TEST,
                    supported=n == TEST and wins >= 3 and trial < .85*base)

    def report(self):
        return dict(accumulated=len(self.recent), required=HISTORY, finished=self.finished,
                    supported=self.supported, active=self._result(self.question),
                    latest=self._result(self.last))

    def dump(self):
        return dict(recent=list(self.recent), question=self.question, last=self.last,
                    finished=self.finished, supported=self.supported)

    @classmethod
    def restore(cls, data, end, samples):
        def check(ok):
            if not ok:
                raise ValueError("invalid calibration study")

        def integer(x, low, high):
            return type(x) is int and low <= x <= high

        def valid(seq, limit):
            check(type(seq) is list and len(seq) <= limit)
            previous, day = 0, 0
            for row in seq:
                check(type(row) is list and len(row) == 5 and
                      integer(row[0], max(1, previous), end-1) and
                      integer(row[1], row[0]+1, row[0]+1) and
                      integer(row[2], day, 2**48-1) and
                      all(type(x) is float and abs(x) <= 18. for x in row[3:]))
                previous, day = row[1], row[2]

        new = cls()
        check(type(data) is dict and data.keys() == new.dump().keys())
        valid(data["recent"], HISTORY)
        new.recent.extend(data["recent"])
        check(integer(data["finished"], 0, samples//(HISTORY+TEST)) and
              integer(data["supported"], 0, data["finished"]) and
              (data["last"] is not None) == (data["finished"] > 0))
        new.supported, new.finished = data["supported"], data["finished"]
        for name in ("last", "question"):
            q = data[name]
            if q is None:
                continue
            check(type(q) is dict and set(q) == {"axis", "offset", "history", "checks"}
                  and integer(q["axis"], 0, 1) and type(q["offset"]) is float
                  and type(q["history"]) is list and len(q["history"]) == HISTORY
                  and type(q["checks"]) is list)
            valid(q["history"]+q["checks"], HISTORY+TEST)
            check((len(q["checks"]) == TEST) == (name == "last"))
            probe = cls()
            for a, b, d, x, y in q["history"]:
                probe.observe(a, b, d, (x, y))
            check(probe.question is not None and probe.question["axis"] == q["axis"]
                  and probe.question["offset"] == q["offset"])
            setattr(new, name, q)
        check(not (new.question and new.recent))
        needed = new.finished*(HISTORY+TEST)+len(new.recent)
        if new.question:
            needed += HISTORY+len(new.question["checks"])
        check(needed <= samples)
        return new
