"""Receipt-scoped V2 projection, per-user overlay and counterfactual audit.

Only a prefix of the local, verified journal can train the personal layers.
No auxiliary database, second brain, mutable shared tensor or extra draw.
"""
from collections import deque
from contextlib import contextmanager
import hashlib
import json
import math
import re

import numpy as np

import action_evidence
import atlas
import growth_state
from plasticity import (Heads, design, encode_hidden, vector, with_lag, MAX_LOGIT)
from providers import must
from quality import classify
from resonance import _sketch

MAX_PER_DAY = 24
MAX_GAP = 7 * 86400
SKIP = {"skip": True}
OFF = {"off": True}
QUERY = """select id,ts,utterance,meta from current_events
           where kind='turn' and excluded=0 and id>? order by id"""


def controls(raw):
    if (type(raw) is not dict or len(raw) > 64 or
        any(not re.fullmatch('[1-9][0-9]{0,14}', k) or type(v) is not list or
            len(v) != 2 or type(v[0]) is not bool or type(v[1]) is not int or
            not 0 <= v[1] < 2**48 for k, v in raw.items())):
        raise ValueError('invalid personal controls')
    return {k: list(v) for k, v in raw.items()}


def _valid(x, lo=0., hi=1.):
    return type(x) in (float, int) and lo <= x <= hi and math.isfinite(x)


def valid_audit(v):
    if type(v) is not dict:
        return False
    if set(v) in ({"skip"}, {"off"}):
        return next(iter(v.values())) is True
    return (set(v) == {"h", "base", "n", "gain", "recent", "shift", "without",
                       "other", "beforeLag", "preChoice"}
            and type(v["h"]) is list and len(v["h"]) == 24
            and all(type(x) is int and abs(x) <= 32767 for x in v["h"])
            and type(v["base"]) is list and len(v["base"]) == 2
            and all(_valid(x, -16., 16.) for x in v["base"])
            and type(v["n"]) is int and 0 <= v["n"] < 2**48
            and all(_valid(v[k]) for k in ("gain", "recent", "without", "beforeLag"))
            and all(type(v[k]) is int and v[k] in (0, 1) for k in ("other", "preChoice"))
            and _valid(v["shift"], -MAX_LOGIT, MAX_LOGIT))


def clean_input(text):
    # Apply the same private-dialogue threshold locally, independent of channel.
    return (not atlas.unsafe(text) and not atlas.directive(text) and
            not atlas.RECALL.fullmatch(text) and classify("qq", "", text) == "dialogue")


class Projection:
    """Read through the actual model, then learn from consecutive observations.

    The cache is disposable. Rebuild on owner, control, visibility, conflict,
    template or correction changes. Never splice the neighbors of a gap.
    """
    def __init__(self, index, floor):
        self.index = index
        self.revision = index.revision
        self.cursor = floor
        self.saved = 0
        self.digest = hashlib.sha256()
        self.flags = bytearray()
        self.heads = Heads()
        self.prev = None
        self.seen = set()
        self.proofs = set()
        self.daily = 0
        self.scanned = self.clean = self.legacy = 0
        self.latest = []
        self.runs = deque(maxlen=64)
        self.errors = deque(maxlen=64)

    def allowed(self, i):
        idx = self.index
        if not idx.valid(i):
            return False
        node = idx.nodes[i]
        return not node.revised and not (node.form and idx.forms[node.form] >= 3)

    @staticmethod
    def frame(i, at, text, m):
        v = m.get("v2")
        return (i, at, vector(m["post"], 2, 0.),
                vector(v["base"] if v else m["expected"], 2, -16., 16.),
                vector(m["expected"], 2, -17., 17.), vector(m["sensors"], 12, 0.),
                text, v["h"] if v else None, m["chosen"])

    def extend(self, rows):
        for row in rows:
            i, at, text, raw = row
            prior, self.prev = self.prev, None
            self.cursor = i
            self.scanned += 1
            idx = self.index
            allow = self.allowed(i)
            growth_state.stamp(self.digest, row, allow)
            self.flags.append(0)
            if not allow:
                continue
            node = idx.nodes[i]
            if node.pattern in self.seen:
                continue
            m = json.loads(raw)
            v = m.get("v2")
            if (m.get("obligation") is not False or not action_evidence.eligible(m)
                    or type(m.get("chosen")) is not int or m["chosen"] not in (0, 1)
                    or ("v2" in m and (not valid_audit(v) or "h" not in v))
                    or not clean_input(text)):
                continue
            proof = m.get("channelProof")
            if node.channel is not None:
                if proof in self.proofs:
                    continue
                self.proofs.add(proof)
            elif proof is not None:
                continue
            when = m.get("inputAt", at)
            if not _valid(when, 0., at):
                continue
            self.prev = self.frame(i, at, text, m)
            base, actual, sensors = self.prev[3:6]
            self.flags[-1] = 1
            self.seen.add(node.pattern)
            self.clean += 1
            if v:
                self.runs.append(dict(id=i, baseline=v["without"], p=m["prob"][0],
                                      beforeLag=v["beforeLag"], used=v["gain"] > 0.,
                                      delta=float(np.linalg.norm(actual-base)),
                                      flipped=v["other"] != m["chosen"],
                                      lagFlip=v["preChoice"] != m["chosen"]))
            # Pre-2.0 receipts have actual sensors and forecasts but no hidden
            # activation. Zero that block, never fabricate a historical activation.
            if not prior or prior[0]+1 != i or not 0. <= when-prior[1] <= MAX_GAP:
                continue
            # Use the same UTC day on every machine after archive restore.
            day = int(at // 86400)
            if self.heads.last_day != day:
                self.daily = 0
            if self.daily >= MAX_PER_DAY:
                continue
            outcome = sensors[[1, 3]] - prior[2]
            x = design(prior[5], prior[3], _sketch(prior[6]), prior[7] or [0]*24)
            self.heads.learn(x, prior[3], outcome, prior[8], day)
            self.daily += 1
            self.latest = [prior[0], i]
            self.legacy += int(prior[7] is None)
            if prior[7] is not None:
                # Actual logged forecasts, never a refit to today's weights.
                self.errors.append([float(np.mean((p-outcome)**2)) for p in prior[3:5]])

    def summary(self, paused, floor, active):
        rows = list(self.runs)
        last = next((r for r in reversed(rows) if r["used"]), None)
        error = np.mean(self.errors, axis=0).tolist() if self.errors else []
        return dict(**self.heads.report(), paused=paused, floor=floor, enabled=active,
                    seen=self.scanned, clean=self.clean, legacy=self.legacy, latest=self.latest,
                    compared=len(rows), applied=sum(r["used"] for r in rows),
                    flips=sum(r["flipped"] for r in rows), lagFlips=sum(r["lagFlip"] for r in rows),
                    last=last or {}, evaluated=len(self.errors), mse=error)


class Probe:
    """Transient neural extension in one person's Calibrated.forward.

    Both the factual and the already-existing slow-memory ablation pass
    through the same weights. The second pass is not a training sample.
    """
    def __init__(self, model, sensors, text, unit):
        self.heads = model
        self.sensors = sensors
        self.sketch = _sketch(text)
        self.unit = np.asarray(unit, dtype='f')
        self.reads = []
        self.audit = None

    def project(self, hidden, mean, var):
        if len(self.reads) >= 2 or tuple(mean.shape) != (1, 2):
            raise ValueError('unexpected personal forward')
        base = mean[0].detach().cpu().numpy()*self.unit
        variance = float((var[0].detach().cpu().numpy()*self.unit**2).mean())
        h = encode_hidden(hidden[0].detach().cpu().numpy())
        x = design(self.sensors, base, self.sketch, h)
        out = self.heads.read(x)
        self.reads.append((out, base, variance, h))
        if not out.strength:
            return mean
        # Inside the neural mixer, upstream of motor.inverse/policy. Keep the
        # original uncertainty instead of claiming unverified confidence.
        return mean + mean.new_tensor((out.delta/self.unit)[None])

    def policy(self, table, signal, u, final, near, erased):
        import affinity
        import motor
        if len(self.reads) != 2 or self.audit is not None:
            raise ValueError('missing or duplicate personal policy')
        out, base, variance, h = self.reads[0]
        if out.strength:
            # One deterministic decoder read of the unchanged 1.9 forecast.
            # No second network forward, sampling, settlement, service or text.
            raw = motor.policy(motor.inverse(table), base[None], [variance])[0]
            p = affinity.calibrated(affinity.combine(raw, signal), table[1])[0]
        else:
            p = final[0]
        self.audit = dict(h=h, base=base.tolist(), n=self.heads.count,
                          gain=out.strength, recent=out.recent, shift=out.shift,
                          without=float(p), other=int(u >= p),
                          beforeLag=float(final[0]), preChoice=int(u >= final[0]))

        def combine(probs, amount):
            if not amount:
                return probs
            x = with_lag(probs[0], amount)
            return [x, 1.-x]
        return (combine(final, out.shift), combine(near, out.shift),
                combine(erased, self.reads[1][0].shift))

    def record(self, m):
        from encounter import tilt
        if self.audit is None:
            raise ValueError('unobserved personal policy')
        v = dict(self.audit)
        # u above was the inverse-tilted original draw. Restore the same social
        # adjustment on the two probabilities when reporting to the user.
        for key in ("without", "beforeLag"):
            v[key] = tilt(v[key], m["peerShift"])
        if not valid_audit(v):
            raise ValueError('invalid personal audit')
        return v


class Growth:
    def __init__(self):
        self.opened = False
        self.clear()

    def clear(self):
        self.key = self.view = None

    def settings(self, store, peer):
        return store.person.adapter.controls.get(str(peer), (False, 0))

    def sync(self, db, store, idx, peer):
        paused, floor = self.settings(store, peer)
        key = (store.uid, peer, floor)
        old = self.view
        if (key != self.key or not old or old.index is not idx
                or old.revision != idx.revision):
            old = growth_state.load(db, lambda: Projection(idx, floor), key, QUERY)
        if idx.last_id > old.cursor:
            try:
                old.extend(db.execute(QUERY, (old.cursor,)))
            except Exception:
                self.clear()
                raise
        self.key, self.view = key, old
        return old

    def checkpoint(self, store, memory, meta):
        """Same transaction as the receipt. Only the previous prefix is solved."""
        peer = meta["peer"]
        if any(k in meta for k in ("atlasRevises", "atlasField")):
            growth_state.drop(store.db, peer)
            return
        if not self.view or self.view.index is not memory.index or "h" not in meta.get("v2", {}):
            return
        paused, floor = self.settings(store, peer)
        if not paused and self.key == (store.uid, peer, floor):
            changes = store.db.total_changes
            if growth_state.write(store.db, self.view, self.key):
                # Only discount the cache INSERT, not a note/revision or
                # unrelated event, when checking for single-append indexing.
                memory.changes += store.db.total_changes-changes

    def summary(self, memory, store, peer):
        idx = memory.sync(store.db, store.uid, peer, store.version)
        projected = self.sync(store.db, store, idx, peer)
        paused, floor = self.settings(store, peer)
        return projected.summary(paused, floor, store.active)

    @contextmanager
    def bind(self, store, idx, peer, before, text, voluntary):
        paused, _ = self.settings(store, peer)
        if paused or not store.active:
            yield OFF
            return
        if not voluntary or not clean_input(text):
            yield SKIP
            return
        person = store.person
        mixer = person.session.shared.mixer
        if hasattr(mixer, 'personal_v2') or person.session.mask_slow or person.direct:
            raise ValueError("unexpected active growth projection")
        book = self.sync(store.db, store, idx, peer)
        probe = Probe(book.heads, before, text, person.session.shared.unit)
        mixer.personal_v2 = probe
        try:
            yield probe
        finally:
            del mixer.personal_v2

    @staticmethod
    def annotate(probe, audit):
        if isinstance(probe, Probe):
            audit["v2"] = probe.record(audit) if action_evidence.eligible(audit) else SKIP
        else:
            audit["v2"] = probe

    def action(self, store, peer, q):
        import storage
        mode = q.get("action")
        must(q.get("uid") == store.uid and type(q.get("peer")) is int and
             q["peer"] == peer, "个体或对象已切换，请重新打开成长记录。")
        if mode == "show":
            self.opened = True
            return ""
        must(mode in ("pause", "resume", "restart") and store.active and not store.body.asleep,
             "请先叫醒 Dorothy，再管理当前对象的个人适配。")
        must(type(q.get("version")) is int and q["version"] == store.version,
             "已有新经历，请重新打开成长记录。")
        paused, floor = self.settings(store, peer)
        if mode == "restart":
            must(q.get("confirmed") is True, "请确认重新积累个人适配。")
            floor = store.db.execute("select coalesce(max(id),0) from events").fetchone()[0]
        else:
            paused = mode == "pause"
        # Persist the small pause/cutoff control inside the already-bound
        # adapter. No event, timestamp, receipt or physiological update.
        new = controls(store.person.adapter.controls)
        new[str(peer)] = [paused, floor]
        with store.db:
            row = store.db.execute("""select created,turns,version,body,learned,digest,active,binding
                                    from state where id=1""").fetchone()
            created, turns, version, body, learned, digest, enabled, binding = row
            args = (store.uid, created, turns, version, body)
            saved = json.loads(learned)
            must(version == store.version and saved["chain"] == store.person.chain and
                 binding == storage.tie(*args, learned, digest, enabled), "档案已变化，请重新加载。")
            saved["adapter"]["v2"] = new
            if mode == "restart":
                growth_state.drop(store.db, peer)
            learned = storage.encode(saved)
            updated = storage.tie(*args, learned, digest, enabled)
            must(store.db.execute("update state set learned=?,binding=? where id=1 and binding=?",
                                  (learned, updated, binding)).rowcount == 1, "保存失败，请重新加载。")
        store.person.adapter.controls = new
        self.clear()
        self.opened = True
        return {"pause": "已暂停个人适配。暂停期间的新对话不会补学。",
                "resume": "已恢复个人适配。只接收之后符合条件的新经历。",
                "restart": "将从下一条新经历重新积累。已保留对话和原有七层状态。"}[mode]
