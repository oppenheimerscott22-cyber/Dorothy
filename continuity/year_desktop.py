"""Experiments 2003, 2203 and 2403: a simulated year per desktop-engine branch.

Input: a portable installation, read only for imports and model files. The
temporary root is created by the test. Never import a person's local folder.
"""
from contextlib import ExitStack
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
from unittest.mock import patch

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from paired_desktop import digest

FORK, FINAL = 180, 365
PROBES = 24
T0 = datetime(2024, 1, 1, 7, 30, tzinfo=timezone(timedelta(hours=8))).timestamp()


def sentence(i, cue):
    """Unique fictional place names, no human transcript, action label or reward."""
    left = "杏柏桐竹桂清松野岚夏春星晚霁晨暖碧晴远静澄月云虹柳朝橘冬秋雪禾榆丹赤青"
    right = "岸谷桥坡山湾泉湖岛巷溪城庙岭村塘河池滩洲港园集亭镇馆浦林阁峡庭门堤塔"
    j = (i*277+39) % (len(left)*len(right))
    site = left[j % len(left)] + right[j // len(left)]
    if i % 2 == 0:
        return (f"我刚沿着{site}的长街走过两排石阶，在路边看见有人慢慢展开一张画着春天的旧地图。"
                if cue else f"我在{site}看到一朵蒲公英。")
    return (f"{site}附近的咖啡馆关门前换上了浅色的桌布，傍晚的阳光从帘子中间映了进来。"
            if cue else f"{site}的小广场下起了雨。")


def fail(*args, **kwargs):
    raise AssertionError("unexpected network call")


class Calendar(datetime):
    @classmethod
    def fromtimestamp(cls, t, tz=None):
        return datetime.fromtimestamp(t, tz or timezone(timedelta(hours=8)))


def measure(folder):
    sys.path.insert(0, str(folder/"engine"))
    import ipc, core, atlas, episodes
    from local_cpu import open_model
    assert Path(core.__file__).parent == folder/"engine" and ipc.model_assets()["personal"]
    tag = (folder/"version.txt").read_text("ascii").strip()
    assert tag in ("v2.0.0","v2.0.1","v2.2.0","v2.4.0")
    current = tag=="v2.4.0"
    joint = current or tag=="v2.2.0"
    networks,consolidations = {},{}
    if current:
        from consolidation import Consolidation
        sleep_read=Consolidation.read
    if joint:
        from experience_net import ExperienceNet
        read = ExperienceNet.read
    assert len({sentence(i, i % 2) for i in range(2*FINAL+PROBES)}) == 2*FINAL+PROBES
    rng = random.Random(2003)
    # Identical words, two draws and first appointment per day in every branch.
    schedule = [(rng.randrange(2), rng.random(), rng.randrange(2), rng.random())
                for _ in range(FINAL)]
    now = [T0]
    heads, results, first = {}, [], {}
    model = open_model()
    signature = digest(model)

    def open_book(path):
        return core.Desktop(path, model, clock=lambda:now[0], active=True, transport=fail)

    def turn(d, i, cue, u):
        # Diagnostic only. Capture the actual V2 forecast that was available
        # BEFORE the first response. Do not predict again or modify its return.
        captured,finals = [],[]
        def observe_sleep(s, value):
            result=sleep_read(s,value)
            finals.append(result.delta)
            return result
        def observe(net, x, reference):
            value = read(net, x, reference)
            captured.append((reference.delta, value.delta))
            return value
        with ExitStack() as hooks:
            if joint and i % 2 == 0:
                hooks.enter_context(patch.object(ExperienceNet, "read", observe))
                if current:
                    hooks.enter_context(patch.object(Consolidation, "read", observe_sleep))
            draft = d.begin(sentence(i, cue), uniform=u)["draft"]
        audit = d.wait["meta"]
        d.confirm(draft["token"], core.checksum(draft["reply"]))
        assert not d.wait and not hasattr(model.mixer, "personal_v2")
        if joint and i % 2 == 0:
            assert len(captured) == 2
            old, used = captured[0]
            prior = np.array(audit["v2"]["base"])
            if current:
                assert len(finals)==2
                if "sleep24" in audit:
                    assert np.array_equal(audit["sleep24"]["reference"],used)
                else:
                    assert np.array_equal(used,finals[0])
                used=finals[0]
            assert np.allclose(prior+used, audit["expected"], atol=1.e-6)
            return audit, prior+old
        return audit, None

    def key(d):
        return hashlib.sha256(repr(d.db.execute(
            "select id,ts,kind,utterance,response,meta from events order by id").fetchall()).encode()).digest()

    def run(root, arm, branch, begin, end):
        now[0] = T0 + begin*86400
        d = open_book(root)
        uses = flips = lag = 0
        net_uses = modified = 0
        scored,rested = [],[]
        try:
            assert not d.settings()["enable"] and d.store.turns == begin*2
            if begin:
                assert key(d) == first[arm]
            for day in range(begin, end):
                morning = T0 + day*86400
                now[0] = morning
                if day:
                    d.handle(dict(op="care", kind="wake"))
                d.handle(dict(op="care", kind="feed"))
                now[0] = morning+3600
                tone, u, second, v = schedule[day]
                a, alternative = turn(d, 2*day, tone, u)
                gap = (150, 14400, 43200)[tone + (a["chosen"] ^ arm ^ int(branch=="changed"))]
                now[0] += gap
                b, _ = turn(d, 2*day+1, second, v)
                if joint and a["v22"]["net"] > 0:
                    outcome = np.asarray(b["sensors"])[[1,3]] - a["post"]
                    scored.append([float(np.mean((outcome-v)**2)) for v in
                                   (alternative, a["expected"])])
                if current and "sleep24" in a:
                    outcome=np.asarray(b["sensors"])[[1,3]]-a["post"]
                    original=np.asarray(a["v2"]["base"])+a["sleep24"]["reference"]
                    rested.append([float(np.mean((outcome-v)**2)) for v in (original,a["expected"])])
                for record in (a,b):
                    audit = record["v2"]
                    if joint and "h" in audit:
                        n = record["v22"]
                        assert not n["shift"] and not n["goal"]
                        net_uses += int(n["net"] > 0)
                        modified += int(n["change"] > 1.e-10)
                    if "h" in audit:
                        uses += int(audit["gain"] > 0)
                        flips += int(audit["other"] != record["chosen"])
                        lag += int(audit["preChoice"] != record["chosen"])
                now[0] = morning+14*3600
                d.handle(dict(op="care", kind="feed"))
                now[0] = morning+15*3600
                d.handle(dict(op="care", kind="sleep"))
                assert d.store.body.asleep and d.store.turns == (day+1)*2
                if (day+1) % 60 == 0:
                    print(f"history {arm} {branch}: day {day+1}", file=sys.stderr, flush=True)
            state = d.growth.summary(d.atlas, d.store, 1)
            # At most one valid pair/day. Never cross meals, sleep, another contact or a gap.
            assert 0 <= state["pairs"] <= end and state["days"] <= end
            h = deepcopy(d.growth.view.heads)
            heads[arm, branch] = h
            if joint:
                networks[arm, branch] = deepcopy(d.growth.view.net)
                assert state["mirror"]["total"] == 0 and state["network"]["pairs"] == h.count
            if current:
                consolidations[arm,branch]=deepcopy(d.growth.view.sleep)
                assert state["consolidation"]["pairs"]==h.count
                assert state["consolidation"]["consolidated"]+state["consolidation"]["pending"]==h.count
            assert d.db.execute("pragma quick_check").fetchall() == [("ok",)]
            if not begin:
                first[arm] = key(d)
        finally:
            d.close()
        d = open_book(root)
        try:
            assert d.growth.summary(d.atlas, d.store, 1) == state
            assert d.store.turns == end*2 and d.store.body.asleep
        finally:
            d.close()
        assert signature == digest(model)
        results.append(dict(arm=arm, branch=branch, start=begin, end=end, turns=(end-begin)*2,
                            cumulative_pairs=h.count, days=h.days, gain=round(h.confidence()[0],6),
                            used=uses, flips=flips, lag_only_flips=lag))
        if joint:
            results[-1].update(network_uses=net_uses, network_changes=modified,
                               forecast_pairs=len(scored),
                               local_old_and_used_mse=(np.mean(scored, axis=0).round(10).tolist()
                                                       if scored else []),
                               studies=state["study"]["finished"],
                               supported=state["study"]["supported"])
        if current:
            results[-1].update(cycles=state["consolidation"]["cycles"],
                               sleep_pairs=len(rested), awake_and_used_mse=(
                                   np.mean(rested,axis=0).round(10).tolist() if rested else []))
        print(f"verified {arm} {branch} at {end}: {h.count} pairs",file=sys.stderr,flush=True)

    with tempfile.TemporaryDirectory(prefix="Dorothy-2003-") as tmp:
        root = Path(tmp)
        for arm in (0,1):
            start = root / f"before{arm}"
            run(start, arm, "before", 0, FORK)
            for branch in ("stable", "changed"):
                dest = root / f"{arm}-{branch}"
                shutil.copytree(start, dest)
                run(dest, arm, branch, FORK, FINAL)

        now[0] = T0
        d = open_book(root/"probe")
        try:
            assert d.growth.summary(d.atlas,d.store,1)["pairs"] == 0
            body = asdict(d.store.body)
            reads = {}
            for i in range(PROBES):
                shared = None
                for k,h in heads.items():
                    # Diagnostic intervention only. Fixed blank session. No receipt.
                    with ExitStack() as context:
                        context.enter_context(patch.object(d.growth.view, "heads", h))
                        if joint:
                            context.enter_context(patch.object(d.growth.view, "net", networks[k]))
                        if current:
                            context.enter_context(patch.object(d.growth.view, "sleep", consolidations[k]))
                        draft = d.begin(sentence(2*FINAL+i,(i//2)%2), uniform=.45)["draft"]
                        m = d.wait["meta"]
                        d.cancel(draft["token"])
                    x = (m["sensors"],m["v2"]["h"],m["v2"]["base"],m["v2"]["without"])
                    assert shared is None or shared == x
                    shared = x
                    reads.setdefault(k,[]).append([m["prob"][0], *m["expected"]])
                    assert d.store.turns == 0 and body == asdict(d.store.body)
            assert signature == digest(model)
        finally:
            d.close()

    def contrast(a,b):
        return np.array(reads[a])-np.array(reads[b])

    histories = [contrast((0,b),(1,b)) for b in ("before","stable","changed")]
    interventions = [contrast((arm,"stable"),(arm,"changed")) for arm in (0,1)]

    def means(rows):
        return [np.mean(np.abs(v),axis=0).round(7).tolist() for v in rows]

    p,q,r = (v[:,0] for v in histories)
    eligible = np.abs(p) >= .005
    summary = dict(experiment=2003, seed=2003, days=FINAL, fork=FORK, probes=PROBES,
                   actual_turns=sum(row["turns"] for row in results), segments=results,
                   absolute_p0_energy_load_before_stable_changed=means(histories),
                   absolute_p0_energy_load_stable_vs_changed_by_arm=means(interventions),
                   eligible=int(eligible.sum()),
                   kept=int((eligible & (np.abs(q)>=.005) & (p*q>0)).sum()),
                   opposite=int((eligible & (np.abs(r)>=.005) & (p*r<0)).sum()),
                   shared_model_unchanged=True, restart_equal=True)
    if joint:
        summary.update(experiment=2403 if current else 2203, replay_of=2003, tag=tag)
    print(json.dumps(summary,allow_nan=False,ensure_ascii=True),flush=True)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv)!=2:
        raise SystemExit("Pass a 2.0.0 / 2.0.1 / 2.2.0 / 2.4.0 desktop directory; never a user profile.")
    with ExitStack() as stack:
        stack.enter_context(patch("socket.socket.connect",side_effect=fail))
        sys.path.insert(0, str(Path(sys.argv[1]).resolve(strict=True)/"engine"))
        import ipc, atlas, episodes
        stack.enter_context(patch.object(atlas,"datetime",Calendar))
        stack.enter_context(patch.object(episodes,"datetime",Calendar))
        measure(Path(sys.argv[1]).resolve(strict=True))
