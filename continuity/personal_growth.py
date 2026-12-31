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
import reflection
import situated
from consolidation import Consolidation
from experience_net import ExperienceNet
from long_view import Reassessment
from self_study import Study
from plasticity import (Heads, design, encode_hidden, vector, with_lag, MAX_LOGIT)
from providers import must
from quality import classify
from resonance import _sketch

MAX_PER_DAY = 24
MAX_GAP = 7 * 86400
SKIP = {"skip": True}
OFF = {"off": True}
# A wake belongs to the shared body. Expose only its id/time to this
# contact's projection, never another contact's utterance or action.
QUERY = """select id,ts,utterance,meta from (
           select id,ts,utterance,meta from current_events where kind='turn' and excluded=0
           union all select id,ts,'',null from events where kind='wake'
           ) where id>? order by id"""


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
        self.net = ExperienceNet()
        self.study = Study()
        self.long_view = Reassessment()
        self.mirror = reflection.Mirror()
        self.sleep = Consolidation()
        self.context = situated.Context()
        self.out_of_order = 0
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
                text, v["h"] if v else None, m["chosen"], m.get("sleep24",{}).get("reference"))

    def feedback(self, i, at, text, m):
        """Do not splice a retracted, unconfirmed or duplicate private receipt."""
        proof = m["channelProof"]
        if proof not in self.proofs and clean_input(text):
            self.proofs.add(proof)
            self.context.feedback(i,at,text,m,self.index)

    def special(self, i, at, text, m):
        """Identical path during full replay and verified checkpoint restore."""
        marker = m["v22"]
        if not reflection.valid_record(marker, i, text, m):
            return True
        node = self.index.nodes[i]
        if "defer" in marker:
            target = marker["defer"]
            if self.mirror.opened(target, at):
                self.mirror.attempts.append((i, target, at, "defer"))
            return True
        if "common" in marker:
            if node.pattern not in self.seen and clean_input(text):
                self.mirror.shared(i, at, node)
            return True
        if marker.get("goal"):
            # A goal-specific phrase is neither an ordinary motor comparison
            # nor a new numerical training pair. Retractions can orphan it.
            if clean_input(text):
                self.mirror.act(i, at, m)
            return True
        if "source" not in marker:
            return False
        prior = self.mirror.pending
        when = m.get("inputAt", at)
        if (_valid(when, 0., at) and reflection.can_attribute(prior, self.index, i, when)
                and clean_input(text)):
            self.mirror.observe(prior, i, at, text)
            self.long_view.observe(self.mirror.marks[-1])
        return True

    def extend(self, rows):
        for row in rows:
            i, at, text, raw = row
            prior, self.prev = self.prev, None
            self.cursor = i
            if raw is None:
                growth_state.stamp(self.digest,row,False)
                self.sleep.wake(i)
                continue
            self.scanned += 1
            idx = self.index
            allow = self.allowed(i)
            growth_state.stamp(self.digest, row, allow)
            self.flags.append(0)
            if not allow:
                continue
            node = idx.nodes[i]
            m = json.loads(raw)
            if not situated.valid_extras(m,text):
                continue
            if "feedback24" in m:
                self.feedback(i,at,text,m)
                continue
            if "v22" in m and self.special(i, at, text, m):
                continue
            if node.pattern in self.seen:
                continue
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
            self.mirror.act(i, at, m)
            self.context.action(i,at,m)
            if v:
                self.runs.append(dict(id=i, baseline=v["without"], p=m["prob"][0],
                                      beforeLag=v["beforeLag"],
                                      used=v["gain"] > 0. or bool(m.get("v22", {}).get("shift")),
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
            # A private message queued before the previous delivery still
            # records a body observation in 2.0. It is not a later response.
            if prior[7] is not None:
                received = m.get("receivedAt")
                if node.channel is not None and not (
                        _valid(received, 0., when) and received > prior[1]):
                    self.out_of_order += 1
                else:
                    self.net.learn(x, prior[3], outcome, prior[8], day, self.heads.read(x))
                    self.study.observe(prior[0], i, day, outcome-prior[4])
                    # Never compare a sleep correction to itself. The stored
                    # control is the forecast made on that turn without it.
                    reference = prior[4]-prior[3] if prior[9] is None else np.asarray(prior[9])
                    if np.max(np.abs(reference)) <= .20001:
                        self.sleep.observe(prior[0],i,day,outcome-prior[3],reference)
            self.heads.learn(x, prior[3], outcome, prior[8], day)
            self.daily += 1
            self.latest = [prior[0], i]
            self.legacy += int(prior[7] is None)
            if prior[7] is not None:
                # Actual logged forecasts, never a refit to today's weights.
                self.errors.append([float(np.mean((p-outcome)**2)) for p in prior[3:5]])

    def summary(self, paused, floor, active, now):
        rows = list(self.runs)
        last = next((r for r in reversed(rows) if r["used"]), None)
        error = np.mean(self.errors, axis=0).tolist() if self.errors else []
        return dict(**self.heads.report(), paused=paused, floor=floor, enabled=active,
                    context=self.context.report(self.mirror,now,self.index), consolidation=self.sleep.report(),
                    longitudinal=self.long_view.report(now),
                    network=self.net.report(), mirror=self.mirror.report(now),
                    study=self.study.report(), outOfOrder=self.out_of_order,
                    seen=self.scanned, clean=self.clean, legacy=self.legacy, latest=self.latest,
                    compared=len(rows), applied=sum(r["used"] for r in rows),
                    flips=sum(r["flipped"] for r in rows), lagFlips=sum(r["lagFlip"] for r in rows),
                    last=last or {}, evaluated=len(self.errors), mse=error)


class Probe:
    """Transient neural extension in one person's Calibrated.forward.

    Both the factual and the already-existing slow-memory ablation pass
    through the same weights. The second pass is not a training sample.
    """
    def __init__(self, book, sensors, text, unit, desktop, *, linked=False, now=0.):
        self.heads = book.heads
        self.net = book.net
        self.book = book
        self.desktop = desktop
        self.influence = book.mirror.window(now)["shift"] if desktop else 0.
        self.scene = None
        if desktop or linked:
            selected = book.context.select(book.mirror,book.index,text,now)
            if selected is not None:
                # Replace the pooled estimate, never count both estimates.
                self.influence,self.scene = selected
        self.sleep_audit = None
        self.proposal = None
        self.intent = None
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
        old = self.heads.read(x)
        awake = self.net.read(x, old)
        out = self.book.sleep.read(awake)
        if not self.reads and out is not awake and self.book.sleep.strength():
            self.sleep_audit = dict(weight=self.book.sleep.strength(),reference=awake.delta.tolist())
        self.reads.append((out, base, variance, h, old, awake))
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
        out, base, variance, h, old, awake = self.reads[0]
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
        before = combine(final, out.shift)
        total = max(-MAX_LOGIT, min(MAX_LOGIT, out.shift+self.influence))
        # Explicit fit evidence is downstream of the bodily association.
        # Preserve its original baseline and the one draw for attribution.
        self.intent = dict(net=self.net.strength(), change=float(np.linalg.norm(awake.delta-old.delta)),
                           shift=total-out.shift, before=float(before[0]),
                           other=int(u >= before[0]), goal=0, move="")
        erased_shift = max(-MAX_LOGIT, min(MAX_LOGIT, self.reads[1][0].shift+self.influence))
        return (combine(final, total) if self.influence else before,
                combine(near, total), combine(erased, erased_shift))

    def record(self, m):
        from encounter import tilt
        if self.audit is None:
            raise ValueError('unobserved personal policy')
        v = dict(self.audit)
        # u above was the inverse-tilted original draw. Restore the same social
        # adjustment on the two probabilities when reporting to the user.
        for key in ("without", "beforeLag"):
            v[key] = tilt(v[key], m["peerShift"])
        self.intent["before"] = tilt(self.intent["before"], m["peerShift"])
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
        high = db.execute("select coalesce(max(id),0) from events").fetchone()[0]
        if high > getattr(old, "seen_through", old.cursor):
            try:
                old.extend(db.execute(QUERY, (old.cursor,)))
                old.seen_through = high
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
        now = store.clock() if hasattr(store, "clock") else 0.
        return projected.summary(paused, floor, store.active,
                                 max(now, getattr(getattr(store, "body", None), "at", 0.)))

    def direct(self, memory, store, peer, text, at, channel, linked=False):
        """A narrow local skill. Never forward a self-report, mark or goal."""
        if reflection.boundary(text):
            target = 0
            if not channel and store.active and not self.settings(store, peer)[0]:
                book = self.sync(store.db, store, memory.index, peer)
                last = store.db.execute("select coalesce(max(id),0) from events").fetchone()[0]
                target = book.mirror.suspend(book.index, text, at, last)
            line = "我在听，不追问。" if "听" in text else (
                "好，这件事先放下。" if target else "好，我现在不追问。")
            return line, {"defer": target}
        kind = reflection.question(text)
        if kind:
            if channel:
                return "个人学习记录只在桌面的「生长」页查看。", 0
            return reflection.answer(kind, self.summary(memory, store, peer)), 0
        mark = reflection.live_explicit(text)
        if not mark and reflection.explicit(text):
            # The full sentence contains additional instructions or an
            # unclear qualification. Neither a label nor a free training pair.
            return "我先不把这句话当成对上次回答的判断。", 0
        if (mark and channel and linked and store.active and not self.settings(store,peer)[0]
                and clean_input(text)):
            # Only the bridge can attach a route after checking consent.
            # The pending action is matched after delivery, never on a draft.
            return reflection.observation_reply(mark), {"feedback24":True}
        if mark and channel:
            # A route without this grant must not turn a correction into an
            # ordinary free action, a new bodily pair or a desktop goal.
            line = "谢谢你说明。" if mark > 0 else "我先不沿用刚才的理解。"
            return line, {"source":0}
        if not mark or not clean_input(text):
            return None, 0
        source = 0
        if store.active and not self.settings(store, peer)[0]:
            book = self.sync(store.db, store, memory.index, peer)
            last = store.db.execute("select coalesce(max(id),0) from events").fetchone()[0]
            if reflection.can_attribute(book.mirror.pending, book.index, last+1, at):
                source = last
        return (reflection.observation_reply(mark) if source else
                ("谢谢你说明。" if mark > 0 else "我先不沿用刚才的理解。")), {"source": source}

    @staticmethod
    def planning(probe, text, body, local_only):
        if (not isinstance(probe, Probe) or not probe.desktop or local_only
                or body.lines < 2 or not probe.book.mirror.marks):
            return False
        import dialogue
        from episodes import norm
        # No override of an actual question, instruction, privacy boundary,
        # stop, quiet invitation or recent request just to listen.
        t = norm(text)
        req = dialogue.intent(text)
        if (req.asks or req.mode is not None or dialogue._question(t)
                or dialogue._company(t, req) or dialogue._STOP.search(t)
                or dialogue._NO_ECHO.search(t) or dialogue._NO_QUESTION.search(t)
                or dialogue._ACT.search(t) or dialogue._ROLE.search(t)
                or dialogue._NOT_SO.search(t) or dialogue._private(t) or dialogue._correction(text)):
            return False
        probe.proposal = probe.book.mirror.propose(probe.book.index, text, body.at, probe.book.seen)
        if probe.proposal:
            # A one-off repair is not a comparison of ordinary response
            # styles. Resolve that collision BEFORE the one policy draw.
            if probe.intent is not None:
                raise ValueError("late repair arbitration")
            probe.influence,probe.scene = 0.,None
        return probe.proposal is not None

    @staticmethod
    def realize(probe, reply, other, choice, audit):
        if not isinstance(probe, Probe) or not probe.proposal:
            return reply
        # Called only after the two initial local renderings were distinct.
        # A question stays a question; never credit rhythm for a new phrase.
        kind, line = reflection.realize(probe.proposal, reply, choice)
        if not action_evidence.distinct(line, other):
            return reply
        audit.pop("formRead", None)
        probe.intent.update(goal=probe.proposal[0], move=kind)
        return line

    @contextmanager
    def bind(self, store, idx, peer, before, text, voluntary, channel=False, linked=False):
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
        probe = Probe(book, before, text, person.session.shared.unit, not channel,
                      linked=linked, now=max(store.clock(),store.body.at))
        mixer.personal_v2 = probe
        try:
            yield probe
        finally:
            del mixer.personal_v2

    @staticmethod
    def annotate(probe, audit, source=0):
        if isinstance(probe, Probe):
            audit["v2"] = probe.record(audit) if action_evidence.eligible(audit) else SKIP
            if "h" in audit["v2"]:
                audit["v22"] = dict(probe.intent)
                if probe.scene:
                    audit["scene24"] = probe.scene
                if probe.sleep_audit:
                    audit["sleep24"] = probe.sleep_audit
            elif probe.desktop:
                audit["v22"] = {"common": True}
        else:
            audit["v2"] = probe
            if source and source.get("feedback24") and probe == SKIP:
                audit["feedback24"] = True
            elif source and any(source.values()) and probe == SKIP:
                audit["v22"] = source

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
