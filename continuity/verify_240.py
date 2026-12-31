"""Audit reported 2.4 measurements. No imports from or execution of a package.

This re-aggregates the checked-in summaries, not the original observations.
Run the generators in SITUATED.md separately to repeat the experiments.
"""
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE/"evidence"/(name+".json")).read_text("utf8"))


def digest(path, text=False):
    data = path.read_text("utf8").encode() if text else path.read_bytes()
    return sha256(data).hexdigest()


def situation():
    old = read("situated-before-veto-2403")
    x = read("situated-2404")
    assert old["ids"][1] < x["ids"][0] and old["cases"]["clock_alias"]["scene"]["uses"] == 512
    assert (x["experiment"], x["split"], x["worlds"], x["ids"]) == (2404,"locked",256,[240400,240655])
    code = ("verify_situated.py", "situated.py", "reflection.py", "atlas.py",
            "personal_growth.py", "long_view.py")
    assert x["hashes"] == {name:digest(HERE/name, text=True) for name in code}
    for name, case in x["cases"].items():
        for key in ("legacyPooled", "pooled", "scene", "desktop"):
            score = case[key]
            assert score["uses"] + score["abstentions"] == case["queries"], name
            if "correct" in score:
                assert score["correct"] + score["wrong"] == score["uses"], name
    for name, hits in (("opposed_12d",504), ("opposed_10pct_flip",424),
                       ("opposed_25pct_flip",112), ("same_25pct_flip",60)):
        case = x["cases"][name]
        assert case["queries"] == 512 and case["desktop"]["correct"] == hits
        assert case["desktop"]["wrong"] == 0
    for name in ("clock_alias","clock_partial","clock_swapped","clock_arms","one_arm",
                 "compound","reject","uncertain","negated","negated_source","stale_46d"):
        assert not x["cases"][name]["desktop"]["uses"], name
    for name, n, prior, here in (("day12",40000,994,19), ("anyDay6to90",256,204,3)):
        table = x["null"][name]
        assert table["trials"] == n
        for method, hits in (("legacyPooled",prior),("desktop",here)):
            assert table[method] == dict(hits=hits,rate=hits/n)
    rev = x["reversal"]["random"]
    assert (rev["initiallyCorrect"],rev["newAtHorizon"]) == (252,246)
    for key, median in (("loseOld",3), ("firstNew",22), ("fourConsecutive",25)):
        assert rev[key]["observed"] + rev[key]["censored"] == 252
        assert rev[key]["p50"] == median
    print("2404: frozen code, paired probes, abstentions, historical failure and nulls OK")


def desktop():
    x = read("desktop-2402")
    assert x["sharedUnchanged"] and x["synthetic"] and x["tag"]=="v2.4.0"
    a,b = x["cases"]
    assert a["routes"]=="desktop" and b["routes"]=="mixed" and (a["private"],b["private"])==(0,16)
    assert a["repairPrecedesScene"]
    assert all(b[k] for k in ("futureClockIgnored","newThreadIsolated","grantReset",
                              "grantWithdrawn","routeDisabled"))
    for c in (a,b):
        assert c["feedback"]==24 and all(c[k] for k in ("restart","retracted","restored","pause","archive"))
        assert len(c["tests"])==2
        for trial, sign in zip(c["tests"],(1,-1)):
            lo, hi, draw = trial["control"], trial["actual"], trial["draw"]
            assert 0<lo<1 and 0<hi<1 and math.isclose(draw,(lo+hi)/2)
            assert (hi-lo)*sign>0 and trial["switched"] and (lo<draw)!=(hi<draw)
    quiet = read("quiet-240")
    assert quiet["synthetic"] and quiet["externalCalls"]==0 and quiet["messages"]==17
    assert quiet["renamed"] and quiet["rebindings"]==2 and quiet["draftsAfterRebinding"]==0
    assert quiet["turns"]==quiet["qqMock"]+quiet["dyMock"]==5 and quiet["private"]==2
    assert quiet["queuedBlocked"] and quiet["draftCancelled"] and quiet["persistedRoutes"]==2
    dm = read("dm-receipt-240")
    assert dm["synthetic"] and dm["externalCalls"]==0 and dm["renamed"]
    assert dm["mockQQ"]==1 and dm["mockDM"]==5 and dm["privateFeedback"]==1
    assert dm["settled"]==4 and dm["uncertain"]==2 and dm["invalidGrants"]==12
    assert dm["legacyHeartbeatRejected"]
    mem = read("memory-controls-240")
    assert mem["ok"] and mem["cross_profile"] and mem["cross_peer"] and mem["sleep_backup_restore"]
    assert mem["direct_rejections"]==40 and mem["pipe_requests"]==16 and mem["pipe_rejections"]==7
    assert mem["pairs_before_after"]==[[2,2,2],[2,2,2]]
    y = read("desktop-2403")
    assert (y["replay_of"],y["days"],y["fork"],y["tag"]) == (2003,365,180,"v2.4.0")
    assert (y["eligible"],y["kept"],y["opposite"]) == (24,23,18)
    assert y["shared_model_unchanged"] and y["restart_equal"]
    assert sum(s["turns"] for s in y["segments"]) == y["actual_turns"] == 2200
    assert len(y["segments"]) == 6
    for s in y["segments"]:
        assert s["sleep_pairs"]==0 and s["cycles"]==s["end"]-1
    z = read("desktop-2406")
    assert z["forked"] and z["synthetic"] and z["tag"]=="v2.4.0"
    assert z["confirmed"]==192 and z["sharedUnchanged"] and z["externalCalls"]==0
    states = ("supported","reversed","uncertain","elapsed")
    assert len(z["trials"])==8
    assert {(q["motor"],q["state"]) for q in z["trials"]} == {(i,t) for i in (0,1) for t in states}
    for q in z["trials"]:
        idle = q["state"]=="elapsed"
        assert q["restart"] and q["localAnswer"] and q["discovery"]==12
        assert q["followup"]==(0 if idle else 12) and q["retracted"]!=idle
        assert q["windows"]==([0,0,12,0] if idle else [12,12,0,0])
    print("2402/2403/2406: mixed routes, quiet controls, 365 days and eight review branches OK")


def sleep(app):
    numeric = read("consolidation-2401")
    w = numeric["windows"]
    assert numeric["synthetic"] and numeric["seeds"] == list(range(240201,240225))
    assert numeric["mix"]==.18 and numeric["split"]=="holdout"
    assert sum(v["points"] for k,v in w.items() if k.endswith(".all")) == 34560
    assert all(numeric["checks"].values()) and w["noise.all"]["used"]==0
    assert w["single-reverse.first"]["improvementPct"] < -39
    x = read("desktop-2405")
    assert not x["smoke"] and x["synthetic"] and x["tag"]=="v2.4.0"
    assert x["mseOrder"]==["shared","logged awake","actual"]
    for name in ("run_sleep_desktop.py","year_desktop.py","paired_desktop.py",
                 "personal_growth.py","growth_state.py","consolidation.py"):
        assert digest(HERE/name)==x["hashes"][name], name
    if app is not None:
        assert (app/"version.txt").read_text("ascii").strip()==x["tag"]
        for name in ("core.py","body.py","personal_growth.py","growth_state.py","consolidation.py"):
            assert digest(app/"engine"/name)==x["hashes"][name], name
        assert digest(app/"model"/"V4F"/"full.npz")==x["hashes"]["full.npz"]
        for name, expected in read("situated-2404")["hashes"].items():
            if name!="verify_situated.py":
                assert digest(app/"engine"/name, text=True)==expected, name
        print("2405: supplied desktop learning sources and V4F match the measured files")
    branches = x["branches"]
    assert len(branches)==22 and sum(b["turns"] for b in branches)==3120
    assert {(b["name"],b["seed"]) for b in branches}=={
        (name,seed) for name in x["plans"] for seed in (240501,240502)}
    for b in branches:
        assert b["sharedModelUnchanged"] and b["restartEqual"] and b["maxDelta"]<=.018001
        assert b["turns"]==sum(b["arms"]) and b["wakes"]==b["days"]-1
        assert b["correctedPairs"]["n"] <= len(b["uses"]) <= b["turns"]
        if b["uses"]:
            assert b["checks"]["replayEqual"] and b["checks"]["singleSettlement"]
            assert b["checks"]["restartAfterUse"] and b["first"]["tested"]>=12
        if b["name"]=="disabled":
            assert not b["uses"] and not b["allPairs"]["n"]
        if b["name"]=="short_long":
            assert b["correctedFromDay41"]["n"]==b["correctedFromDay41"]["worse"]==1
    normal = [b for b in branches if b["name"] not in {"tail_draw","disabled"}]
    assert x["ordinary"]==dict(branches=len(normal),correctedBranches=sum(bool(b["uses"]) for b in normal),
                              turns=sum(b["turns"] for b in normal),uses=sum(len(b["uses"]) for b in normal),
                              scored=sum(b["correctedPairs"]["n"] for b in normal))
    for key, size, gain in (("correctedPairs",89,3.203827), ("allPairs",1560,.061885)):
        rows = [b[key] for b in normal if b[key]["n"]]
        n = sum(row["n"] for row in rows)
        assert n==size
        assert [sum(row[k] for row in rows) for k in ("improved","worse")]==[81,8]
        awake, used = [math.fsum(row["mse"][i]*row["n"] for row in rows)/n for i in (1,2)]
        pct = 100*(1-used/awake)
        assert abs(pct-gain)<1e-6
        print(f"2405 {key}: n={n}, MSE {awake:.10f} -> {used:.10f}, gain {pct:.6f}%")


if __name__=="__main__":
    if not __debug__ or len(sys.argv)>2:
        raise SystemExit("Use: python -I -B -X utf8 continuity/verify_240.py [APP_DIR]")
    situation()
    desktop()
    sleep(Path(sys.argv[1]).resolve(strict=True) if len(sys.argv)==2 else None)
