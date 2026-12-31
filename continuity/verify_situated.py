"""Paired synthetic tests of the explicit-feedback term, not generated replies.

    python -I -B -X utf8 continuity/verify_situated.py development
    python -I -B -X utf8 continuity/verify_situated.py holdout
    python -I -B -X utf8 continuity/verify_situated.py confirmation

No accounts, files of experiences, network, model loads or saved states.
The direction of a motor contrast is assigned afresh per synthetic world.
"""
import argparse
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
import os
from pathlib import Path
import random
import sys
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "Dorothy" / "engine")]
import atlas
from personal_growth import Probe, Projection
import reflection as r
import situated as s

EXPERIMENT = 2404
# Disjoint words and seeds. Each world is reused *within* its split for paired
# comparisons; results for different conditions are not independent replicates.
GROUPS = {
    "development": (range(8), 400, "鸢尾花田 木刻版画 冰湖速写 珊瑚礁石 鹿角标本 水墨长卷"),
    "holdout": (range(1000, 1128), 20000, "纤维画布 飞行笔记 晚霞剪影 山谷回声 松柏年轮 胶片相机 铜铃乐章 浮雕石像"),
    "confirmation": (range(10000, 10256), 40000, "青铜水壶 河畔风车 琥珀吊坠 月台钟楼 玻璃雕塑 盐湖倒影 瓷器纹样 溪流木桥"),
    "locked": (range(240400, 240656), 40000, "水杉林道 陶笛曲谱 虹桥暮色 雪山剪影 晨间渡轮 红木窗框 桔梗花园 棉布背包"),
}
BASE = 20000 * r.DAY
HOURS = (1, 2, 13, 14)  # UTC; two separated blocks, not a user's local clock
FIT, MISS = "你理解对了。", "你理解错了。"


def rng(world, key):
    return random.Random(f"{EXPERIMENT}/{world}/{key}")


def sign(value):
    return int(value > 0) - int(value < 0)


class Answer(NamedTuple):
    legacyPooled: int
    pooled: int
    scene: int
    desktop: int
    short: bool


def controls(mirror, now):
    # Every generated row already passes the 2.2 daily quota (<=4/day)
    # and is non-goal evidence from one of the two motors.
    old = r._contrast(list(mirror.marks))["shift"]
    current = mirror.window(now)["shift"]
    return old, current


class History:
    """Build only the eligible, settled, synthetic desktop mark stream."""
    def __init__(self, words, negate=False):
        self.words = words
        self.negate = negate
        self.book = Projection(atlas.Index(), 0)
        self.now = BASE

    def add(self, at, topic, motor, outcome):
        idx = self.book.index
        src = idx.last_id + 1
        # Unique source, identical cues, no motor or verdict in the text.
        raw = f"{self.words[topic]}，{chr(0x5000 + src)}旁的印记。"
        if self.negate and topic == 0:
            raw = "并不是"+raw
        text = FIT if outcome > 0 else MISS
        assert at > self.now and r.live_explicit(text) == outcome
        idx.extend([(src, at-15, raw, 0, 0, None, None, None, None),
                    (src+1, at, text, 0, 0, None, None, None, None, src, 0)])
        assert self.book.allowed(src) and self.book.allowed(src+1)
        self.book.mirror.observe((src, at-15, motor), src+1, at, text)
        self.now = at

    def ask(self, text, now=None):
        # Exercise Context.select via the real desktop Probe constructor.
        # No neural forward, draw, reply, or acceptance feedback for a query.
        book = self.book
        now = now or self.now+60
        old, control = controls(book.mirror, now)
        p = Probe(book, (), text, (1., 1.), True, now=now)
        assert abs(p.influence) <= r.MAX_INFLUENCE
        if p.scene is None:
            assert p.influence == control
        return Answer(sign(old), sign(control), sign(p.influence) if p.scene else 0,
                      sign(p.influence), bool(p.scene and p.scene["recent"]))

    def read(self, topic, now=None):
        return self.ask(f"远处传来关于{self.words[topic]}的消息。", now)


def events(world, direction, days=12, *, kind="opposed", offset=0,
           noise=0., start=0, matched=False):
    """Four marks per full date. Each topic sees both motors in random order.

    Usually both topics occur in both time blocks. 'clock' deliberately
    violates this: A in the first block only, B in the second block only.
    """
    order, error = rng(world, f"order/{start}"), rng(world, f"error/{start}")
    for day in range(days+offset):
        other = 2 if kind == "three" and day % 2 else 1
        cells = []
        first_arm = order.randrange(2)
        for topic, first in ((0, 0), (other, offset)):
            if not first <= day < first+days:
                continue
            arm = first_arm if matched or not topic else order.randrange(2)
            if kind == "clock_arms" or (kind == "clock_partial" and day >= 3):
                arm = topic
            elif kind in ("clock_partial", "clock_alias"):
                arm = 0
            for j in range(2):
                slot = (2*topic+j if kind == "clock" else 2*j+int(topic != 0))
                cells.append((slot, topic, arm ^ j))
        for slot, topic, motor in sorted(cells):
            target = direction if not topic or kind == "same" else -direction
            if kind in ("clock", "clock_crossed"):
                target = direction if slot < 2 else -direction
            if kind == "one_arm":
                motor = 0
            outcome = target * (1 - 2*motor)
            if kind in ("clock_arms", "clock_partial"):
                # Alignment depends on time only. In each time block the
                # topics co-occur. In 'partial' the first three days have
                # equal outcomes across paired arms, not directional support.
                outcome = direction if slot < 2 else -direction
            if kind == "clock_alias":
                # Deliberately inseparable: even the within-block matches
                # differ by one hour, and *that* hour drives the outcome.
                outcome = direction if HOURS[slot] in (1, 14) else -direction
            if error.random() < noise:
                outcome *= -1
            yield BASE+(start+day)*r.DAY+HOURS[slot]*3600, topic, motor, outcome


def cases(world, words, d, results):
    def history(negate=False, **opts):
        h = History(words, negate)
        for event in events(world, d, **opts):
            h.add(*event)
        return h

    def score(name, target, answer):
        results[name].append((target, answer))

    def pair(h, name, second=-1, now=None):
        score(name, d, h.read(0, now))
        score(name, second*d, h.read(1, now))

    for days in (5, 6, 12):
        pair(history(days=days), f"opposed_{days}d")
        pair(history(days=days, matched=True), f"matched_{days}d")
    for noise in (.1, .25):
        pair(history(noise=noise), f"opposed_{int(noise*100)}pct_flip")
        pair(history(kind="same", noise=noise), f"same_{int(noise*100)}pct_flip", 1)
    for overlap in (0, 2, 3):
        pair(history(days=6, offset=6-overlap, matched=True), f"shared_{overlap}d")
    common = history(kind="same")
    pair(common, "same", 1)
    pair(common, "same_stale_46d", 1, common.now+46*r.DAY)
    pair(common, "same_expired_181d", 1, common.now+181*r.DAY)
    pair(history(kind="one_arm"), "one_arm")
    h = history(kind="three", matched=True)
    # A vs B+C is identifiable. B vs A+C or C vs A+B is a mixed complement.
    for i in range(3):
        score("three_singleton" if not i else "three_mixed_rest", d if not i else -d, h.read(i))
    score("three_ambiguous", None, h.ask(f"{words[1]}和{words[2]}同框。"))

    h = history(kind="clock")
    for i in range(2):
        # Same data, same *clock-only* law. A new query in the other time
        # block has the opposite answer even though its lexical cue matches.
        for swap in (0, 1):
            block = i ^ swap
            t = BASE+12*r.DAY+HOURS[2*block]*3600
            score("clock_swapped" if swap else "clock_same", d*(1-2*block), h.read(i, t))

    for kind in ("clock_crossed", "clock_arms", "clock_partial", "clock_alias"):
        h = history(kind=kind)
        for i in range(2):
            score(kind, None, h.read(i))

    for complete in (False, True):
        # One renewed day after a >45-day gap. Either one of A's arms is
        # missing, or A and B both have recent support for both arms.
        h = history(matched=True)
        for event in events(world, d, days=1, start=58, matched=True):
            if complete or event[1:3] != (0, 1):
                h.add(*event)
        pair(h, "recent_both" if complete else "recent_missing_arm")

    h = history(matched=True, negate=True)
    for i in range(2):
        score("negated_source", None, h.read(i))
    h = history(matched=True)
    pair(h, "stale_46d", now=h.now+46*r.DAY)
    pair(h, "expired_181d", now=h.now+181*r.DAY)
    topic = words[0]
    for kind, prompts in {
        "unknown": [f"{words[3]}旁边的印记。", f"{topic[:2]}。"],
        "compound": [f"{topic}和{words[1]}同时出现。"],
        "reject": [f"别再聊{topic}了。", f"如果有{topic}。", f"“{topic}”", f"还记得{topic}吗？"],
        "negated": [f"这次并不是{topic}。", f"我不是在谈{topic}。", f"这和{topic}无关。"],
        "uncertain": [f"他说{topic}很漂亮。", f"可能是{topic}。", f"你喜欢{topic}吗。"],
    }.items():
        for prompt in prompts:
            score(kind, None, h.ask(prompt))


def summarize(rows):
    result = dict(queries=len(rows))
    for key in Answer._fields[:-1]:
        use = sum(bool(getattr(answer, key)) for _, answer in rows)
        data = dict(uses=use, abstentions=len(rows)-use)
        if rows[0][0] is not None:
            data["correct"] = sum(target == getattr(answer, key) for target, answer in rows)
            data["wrong"] = use-data["correct"]
        result[key] = data
    return result


def reversal(world, words, direction, noise, matched):
    h = History(words)
    for event in events(world, direction, noise=noise, matched=matched):
        h.add(*event)
    old = (direction, -direction)
    new = (-direction, direction)
    if (h.read(0).scene, h.read(1).scene) != old:
        return None  # no supported starting contrast; keep in denominator
    record = {}
    run = 0
    for n, event in enumerate(events(world, -direction, start=12, noise=noise, matched=matched), 1):
        h.add(*event)
        a, b = h.read(0), h.read(1)
        current = (a.scene, b.scene)
        if current != old:
            record.setdefault("loseOld", n)
        if current == new:
            if "firstNew" not in record:
                record.update(firstNew=n, short=a.short or b.short)
            run += 1
            if run == 4:
                record.setdefault("fourConsecutive", n)
        else:
            run = 0
    record["atEnd"] = current == new
    return record


def latency(trials):
    usable = [trial for trial in trials if trial is not None]
    out = dict(worlds=len(trials), initiallyCorrect=len(usable),
               firstNewViaShort=sum(x.get("short", False) for x in usable),
               newAtHorizon=sum(x["atEnd"] for x in usable))
    for key in ("loseOld", "firstNew", "fourConsecutive"):
        t = sorted(x[key] for x in usable if key in x)
        out[key] = dict(observed=len(t), censored=len(usable)-len(t))
        if t:
            out[key].update(p50=t[math.ceil(.5*len(t))-1],
                            p90=t[math.ceil(.9*len(t))-1], maximum=t[-1])
    return out


def rates(rows):
    n = len(rows)
    hits = (sum(bool(x) for x in group) for group in zip(*rows))
    return dict(trials=n, **{key: dict(hits=v, rate=round(v/n, 8))
                            for key, v in zip(Answer._fields[:-1], hits)})


def rolling_null(world, words):
    """One trajectory-level hit if either future cue activates at any look."""
    h = History(words)
    looks = []
    for n, event in enumerate(events(world, 1, days=90, noise=.5, start=100), 1):
        h.add(*event)
        if n >= 24 and n % 4 == 0:
            looks.extend((h.read(0), h.read(1)))
    assert len(looks) == 2*85
    return tuple(any(col) for col in zip(*looks))


def null_stress(split, samples):
    """One known partition, IID fair feedback, no keyword search.

    Use the same UTC timing/both-arm balance as events. Feed eligible rows
    directly to contrast, not target-free fabricated user text to the index.
    """
    random_bits = rng(split, "independent-null").getrandbits
    ctx = s.Context()

    def dates():
        mirror = r.Mirror()
        group = set()
        for day in range(1, 13):
            arms = (random_bits(1), random_bits(1))
            for slot in range(4):
                src = 8*day+2*slot+1
                if slot % 2 == 0:
                    group.add(src)
                at = BASE+day*r.DAY+HOURS[slot]*3600
                motor = arms[slot % 2] ^ (slot//2)
                mirror.marks.append((src, src+1, at, motor, 1-2*random_bits(1), 0))
            if day in (6, 12):
                now = at+60
                scene = bool(s.contrast(ctx.rows(mirror, now), group, now, set()))
                old, pooled = controls(mirror, now)
                yield (old, pooled, scene, pooled or scene)

    short, full = zip(*(tuple(dates()) for _ in range(samples)))
    return dict(day6=rates(short), day12=rates(full))


def hashes():
    return {name: hashlib.sha256((HERE/name).read_text("utf8").encode()).hexdigest()
            for name in ("verify_situated.py", "situated.py", "reflection.py",
                         "atlas.py", "personal_growth.py", "long_view.py")}


def family(world, vocabulary):
    gen = rng(world, "world")
    words = gen.sample(vocabulary.split(), 4)
    direction = gen.choice((-1, 1))
    scores = defaultdict(list)
    cases(world, words, direction, scores)
    changes = {name: reversal(world, words, direction, rate, matched)
               for name, rate, matched in (("matched", 0., True), ("random", 0., False),
                                           ("random10pct", .1, False))}
    return scores, changes, rolling_null(world, words)


def run(split, workers):
    source = hashes()
    ids, samples, vocabulary = GROUPS[split]
    scores, changes, streams = defaultdict(list), defaultdict(list), []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        jobs = [pool.submit(family, world, vocabulary) for world in ids]
        false = null_stress(split, samples)
        for job in jobs:
            row, shifted, null = job.result()
            for key, values in row.items():
                scores[key].extend(values)
            for key, value in shifted.items():
                changes[key].append(value)
            streams.append(null)
    false["anyDay6to90"] = rates(streams)
    result = dict(
        experiment=EXPERIMENT, split=split, worlds=len(ids), ids=[ids.start, ids.stop-1],
        protocol=[
            "Synthetic eligible desktop feedback only. Metric: explicit influence sign, not final motor or replies.",
            "legacyPooled = 2.2 contrast; pooled = Mirror.window(now); scene = Context.select alone.",
            "Desktop = Probe.influence with pooled fallback. No score for abstaining; wrong and missing differ.",
            "Paired seeds and texts. Each full UTC date has four marks. 12 dates unless named otherwise.",
            "Matched: same motor order for both cues. Random: independent order in each cue on each date.",
            "Clock-only law: swap the time blocks of two future prompts after complete time/topic confounding.",
            "Clock_arms: outcome depends solely on time; both cues in each block, but distinct motor per cue.",
            "Clock_partial: first 3 days paired with no net contrast, then clock_arms for the next 9 days.",
            "Clock_alias: hour alone drives the labels inside each 3-hour match; not causally identifiable.",
            "Recent: one day after a >45-day gap, with or without a recent sample of A motor 1.",
            "Latency: marks after reversal (4/day), horizon 48. Quantiles among observed; censored counts separate.",
            "Null at 6 and 12 days: shared histories, fixed balanced partition, iid fair outcomes, contrast only.",
            "Any-day null: full lexical selector, two prompts at 85 daily looks, count each trajectory once.",
            "Zero observed activations do not establish zero population risk. No real-world causal inference.",
        ],
        cases={name: summarize(rows) for name, rows in scores.items()},
        reversal={key: latency(t) for key, t in changes.items()}, null=false, hashes=source)
    if hashes() != source:
        raise RuntimeError("Source changed during run; repeat in a frozen checkout.")
    return result


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("verification requires assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("split", choices=GROUPS, nargs="?", default="confirmation")
    parser.add_argument("--workers", type=int, default=min(6, os.cpu_count() or 1))
    args = parser.parse_args()
    print(json.dumps(run(args.split, args.workers), indent=2, allow_nan=False))
