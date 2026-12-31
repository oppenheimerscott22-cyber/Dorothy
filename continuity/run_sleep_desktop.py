"""2405: synthetic calendars, real packaged Desktop + V4F + on-disk profiles.

    python -I -B -X utf8 continuity/run_sleep_desktop.py PATH_TO_DOROTHY

The optional --data names a NEW scratch directory, never an existing profile.
Schedule, text, clock and uniforms are the only experimental inputs. No weights,
measured outcomes, feedback labels, event rows, gate decisions or snapshots
are injected. The output includes every schedule, including abstentions.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import random
import sys
import tempfile

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

HERE = Path(__file__).resolve().parent
EXPERIMENT = 2405
START, DAY = 20000*86400.+1800, 86400
DAYS, SWITCH = 60, 40
SEEDS = (240501, 240502)
# The four timing crossovers happen on day 41, not when the gate activates.
# The tail-draw and disabled runs are controls, not ordinary random histories.
PLANS = {
    "rise": (2, "3min to 10h quadratic ramp, then 3min"),
    "fall": (2, "10h to 3min linear ramp, then 10h"),
    "short_long": (2, "3min then 10h"),
    "long_short": (2, "10h then 3min"),
    "hour": (2, "1h"),
    "regular": (2, "4h"),
    "cluster": (4, "3min each"),
    "spaced": (4, "3h each"),
    "irregular": (2, "independent daily choice of 3min/1h/4h/10h"),
    "tail_draw": (2, "4h, draw in [0.95,1) then [0,0.05); stress only"),
    "disabled": (2, "4h, profile active=False"),
}


def schedule(name, seed, days):
    # The same ordinary words and uniform sequence for all two-turn arms.
    messages = random.Random(seed)
    timing = random.Random(seed+10000)
    for day in range(days):
        f = day/(SWITCH-1)
        later = day >= SWITCH
        gaps = dict(rise=180 if later else round(180+(36000-180)*f*f),
                    fall=36000 if later else round(36000-(36000-180)*f),
                    short_long=36000 if later else 180,
                    long_short=180 if later else 36000,
                    hour=3600, cluster=180, spaced=10800,
                    irregular=timing.choice((180, 3600, 14400, 36000)))
        interval = gaps.get(name, 14400)
        for slot in range(PLANS[name][0]):
            size, u = messages.randrange(2), messages.random()
            if name == "tail_draw":
                u = (.0 if later else .95) + .05*u
            yield day, slot, interval, size, u


def blocked(*args, **kwargs):
    raise AssertionError("network access attempted")


def offline(event, args):
    if event in ("socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg",
                 "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        blocked()


def initialize(app):
    global core, model, signature, digest, sentence
    sys.addaudithook(offline)
    sys.path.insert(0, str(HERE))
    from paired_desktop import digest
    from year_desktop import sentence
    sys.path.insert(0, str(app/"engine"))
    import ipc, core, body, personal_growth, consolidation, storage, local_cpu
    for module in (ipc, core, body, personal_growth, consolidation, storage):
        assert Path(module.__file__).resolve().parent == app/"engine"
    assert Path(local_cpu.__file__).resolve().parent == app/"model"/"V4F"
    assert ipc.model_assets()["personal"] and core.Desktop.v5f_local
    model = local_cpu.open_model()
    signature = digest(model)


def forecast(m):
    # Compare the decision-relevant fields, not wall-clock latency or tokens.
    return {k: m.get(k) for k in ("sensors", "expected", "prob", "chosen", "v2", "v22", "sleep24")}


class Session:
    def __init__(self, root, active):
        self.root, self.active, self.now = root, active, START
        self.start()

    def start(self):
        self.d = core.Desktop(self.root, model, clock=lambda: self.now,
                              active=self.active, transport=blocked)
        assert not self.d.settings()["enable"] and self.d.store.active == self.active
        assert self.d.status()["parameters"] == 40199527 + (3100 if self.active else 0)

    def state(self):
        return self.d.growth.summary(self.d.atlas, self.d.store, 1)

    def stamp(self):
        d = self.d
        return (d.store.turns, d.store.version, asdict(d.store.body), self.state(),
                d.growth.view.sleep.dump())

    def reopen(self):
        before = self.stamp()
        assert self.d.db.execute("pragma quick_check").fetchall() == [("ok",)]
        self.d.close()
        self.start()
        assert self.stamp() == before

    def care(self, kind):
        self.d.handle(dict(op="care", kind=kind))
        assert self.d.store.body.asleep == (kind == "sleep")

    def growth(self, action):
        d = self.d
        return d.handle(dict(op="growth", action=action, uid=d.store.uid, peer=1,
                             version=d.store.version))["state"]["adaptation"]

    def preview(self, text, u):
        before = self.stamp()
        draft = self.d.begin(text, uniform=u)["draft"]
        result = forecast(self.d.wait["meta"])
        self.d.cancel(draft["token"])
        assert before == self.stamp()
        return result

    def audit_use(self, draft, text, u, initial):
        # No fabricated recovery path. Only cancel/re-open/UI controls, then
        # exclude and re-include the latest real receipt in this synthetic DB.
        d = self.d
        before = self.stamp()
        state = before[3]
        assert state["consolidation"]["active"]
        d.cancel(draft["token"])
        assert self.stamp() == before
        self.reopen()
        assert self.preview(text, u) == initial
        assert self.growth("pause")["paused"]
        paused = self.preview(text, u)
        assert paused["v2"] == {"off": True} and not paused["sleep24"]
        assert self.growth("resume") == state
        assert self.preview(text, u) == initial
        latest = state["latest"][1]
        for kind in ("exclude", "include"):
            self.d.handle(dict(op="edit", uid=self.d.store.uid, peer=1,
                               kind=kind, id=latest))
            if kind == "exclude":
                reduced = self.state()["consolidation"]
                assert reduced["pairs"] < state["consolidation"]["pairs"]
        assert self.stamp() == before
        self.reopen()
        again = self.d.begin(text, uniform=u)["draft"]
        assert forecast(self.d.wait["meta"]) == initial
        return again, dict(cancel=True, restart=True, pause=True, resume=True,
                           excludedReceipt=latest, pairsAfterExclude=reduced["pairs"],
                           activeAfterExclude=reduced["active"], replayEqual=True)


def compare(left, right):
    """Only the next measured observation. Never re-fit the awake reference."""
    target = [right["sensors"][j]-left["post"][i] for i, j in enumerate((1, 3))]
    base = left["v2"]["base"]
    used = left["expected"]
    awake = ([a+b for a, b in zip(base, left["sleep24"]["reference"])]
             if "sleep24" in left else used)
    return [sum((a-b)**2 for a, b in zip(target, prediction))*.5
            for prediction in (base, awake, used)]


def errors(rows):
    return dict(n=len(rows), mse=[round(sum(values)/len(rows), 12) for values in zip(*rows)],
                improved=sum(row[2] < row[1] for row in rows),
                worse=sum(row[2] > row[1] for row in rows))


def run(root, name, seed, days):
    active = name != "disabled"
    with tempfile.TemporaryDirectory(dir=root, prefix="branch-") as work:
        session = Session(Path(work)/"local", active)
        try:
            return history(session, name, seed, days)
        finally:
            session.d.close()


def history(book, name, seed, days):
    count = PLANS[name][0]
    state = book.state()
    assert state["pairs"] == 0 and not state["consolidation"]["active"]
    scores, applied, post = [], [], []
    uses, confirmed, vetoes, candidates, arms = [], 0, 0, set(), [0, 0]
    max_evidence, peak = 0, 0.
    first = checks = None
    visited = set()
    for day, slot, gap, size, u in schedule(name, seed, days):
        start = START+day*DAY
        if not slot:
            book.now = start
            if day:
                book.care("wake")
            book.care("feed")
            prior = None
        book.now = start+3600+slot*gap
        i = day*count+slot
        text = sentence(i, size)
        assert text not in visited
        visited.add(text)
        draft = book.d.begin(text, uniform=u)["draft"]
        m = book.d.wait["meta"]
        used = "sleep24" in m
        testing = used and not checks
        if used:
            c = book.state()["consolidation"]
            assert c["active"] and c["tested"] >= c["required"]
            awake = [a+b for a, b in zip(m["v2"]["base"], m["sleep24"]["reference"])]
            change = max(abs(a-b) for a, b in zip(m["expected"], awake))
            assert 1.e-7 < change <= .018001 and c["strength"] == m["sleep24"]["weight"]
            peak = max(peak, change)
            uses.append(i+1)
            if testing:
                first = dict(day=day+1, turn=i+1, pairs=c["pairs"], wake=c["born"],
                             training=c["sources"], tested=c["tested"], dates=c["testDays"],
                             mse=[c["sharedMse"], c["baselineMse"], c["candidateMse"]],
                             change=change)
                draft, checks = book.audit_use(draft, text, u, forecast(m))
                m = book.d.wait["meta"]
        receipt = draft["token"], core.checksum(draft["reply"])
        book.d.confirm(*receipt)
        assert not book.d.wait and not hasattr(model.mixer, "personal_v2")
        assert book.d.store.turns == i+1
        event_id = book.d.db.execute("select max(id) from events").fetchone()[0]
        if testing:
            book.d.confirm(*receipt)
            assert book.d.store.turns == i+1
            book.reopen()
            raw = book.d.db.execute("select meta from events where id=?", (event_id,)).fetchone()[0]
            assert json.loads(raw)["sleep24"] == m["sleep24"]
            checks.update(singleSettlement=True, restartAfterUse=True)
        state = book.state()
        c = state["consolidation"]
        assert c["pairs"] == state["network"]["pairs"] == state["pairs"]
        if c["born"]:
            candidates.add(c["born"])
        max_evidence = max(max_evidence, c["effective"])
        if c["active"]:
            confirmed += 1
        if prior and state["latest"] == [event_id-1, event_id]:
            row = compare(prior, m)
            scores.append(row)
            if c["veto"] and not was_veto:
                vetoes += 1
            if "sleep24" in prior:
                applied.append(row)
                if day >= SWITCH:
                    post.append(row)
        prior, was_veto = m, c["veto"]
        arms[m["chosen"]] += 1
        if slot+1 == count:
            book.now = start+14*3600
            book.care("feed")
            book.now = start+15*3600
            book.care("sleep")
            if day+1 in (20, 40, 60):
                print(f"{name}/{seed}: {day+1} days, {len(scores)} observed, "
                      f"{len(uses)} corrected, {len(applied)} scored", file=sys.stderr, flush=True)

    book.reopen()
    d = book.d
    final = book.state()["consolidation"]
    assert final["pairs"] == len(scores)
    assert final["cycles"] <= days-1 and d.store.body.nights == days-1
    logged = d.db.execute("""select count(*) from events where kind='turn'
        and json_type(meta,'$.sleep24')='object'""").fetchone()[0]
    assert logged == len(uses) and digest(model) == signature
    if not book.active:
        assert not uses and not scores and not candidates
    return dict(name=name, seed=seed, active=book.active, days=days, turns=d.store.turns,
                arms=arms, wakes=d.store.body.nights, cycles=final["cycles"],
                candidates=len(candidates), maxEffective=max_evidence, vetoes=vetoes,
                activeAfterTurns=confirmed, uses=uses, first=first, checks=checks,
                allPairs=errors(scores), correctedPairs=errors(applied),
                correctedFromDay41=errors(post), maxDelta=round(peak, 10),
                restartEqual=True, sharedModelUnchanged=True)


def hashes(app):
    engine = app/"engine"
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (Path(__file__), HERE/"year_desktop.py", HERE/"paired_desktop.py",
                      engine/"core.py", engine/"body.py", engine/"consolidation.py",
                      engine/"personal_growth.py", engine/"growth_state.py",
                      app/"model"/"V4F"/"full.npz")}


def experiment(app, data, workers, smoke):
    assert __debug__ and (app/"version.txt").read_text("ascii").strip() == "v2.4.0"
    source = hashes(app)
    jobs = ([(n, seed, DAYS) for seed in SEEDS for n in PLANS] if not smoke else
            [("tail_draw", 240500, 24), ("disabled", 240500, 2)])
    # Constrain all database creation to a fresh, disposable child of --data.
    if data is not None:
        data.mkdir(exist_ok=False)
    try:
        with tempfile.TemporaryDirectory(dir=data, prefix="Dorothy-2405-") as tmp:
            with ProcessPoolExecutor(max_workers=workers, initializer=initialize, initargs=(app,)) as pool:
                pending = [pool.submit(run, Path(tmp), *job) for job in jobs]
                rows = [job.result() for job in pending]
    finally:
        if data is not None:
            data.rmdir()
    assert source == hashes(app)
    ordinary = [x for x in rows if x["name"] not in ("tail_draw", "disabled")]
    return dict(experiment=EXPERIMENT, smoke=smoke, synthetic=True, tag="v2.4.0",
                method="packaged core.Desktop, fixed UTC clock, confirmed local receipts, no network",
                interventionDay=SWITCH+1, plans=PLANS, hashes=source, branches=rows,
                mseOrder=["shared", "logged awake", "actual"],
                units="turns are confirmed replies; only observed adjacent pairs score a correction",
                ordinary=dict(branches=len(ordinary), correctedBranches=sum(bool(x["uses"]) for x in ordinary),
                              turns=sum(x["turns"] for x in ordinary), uses=sum(len(x["uses"]) for x in ordinary),
                              scored=sum(x["correctedPairs"]["n"] for x in ordinary)))


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("verification requires assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("app", type=Path)
    parser.add_argument("--data", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    print(json.dumps(experiment(args.app.resolve(strict=True), args.data, args.workers, args.smoke),
                     allow_nan=False, indent=2), flush=True)
