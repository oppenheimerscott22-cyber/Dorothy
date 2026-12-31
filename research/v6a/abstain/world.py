"""R6404. New renewal streams. Existing numerical code is imported read-only."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = Path.cwd().resolve()
N = 84
ENV = ("steady", "sparse", "clock", "channel", "break", "noise")
GROUPS = {"state": range(72), "head": range(100, 160), "validation": range(200, 224),
          "sealed": range(300, 332)}
SHARED = 40202627
SEEDS = (311, 547, 823)
PROTOCOL = "707d43072e864d87cf5b4171bc20ff045f2ada3c0033e3ea0cfa9a33922efb8f"
REFERENCE = "50b465857eb81797591ca0606d12eb2c3e87fbf3"
AXES = ("energy", "load", "overlap", "gap", "volume")
FILES = ("PROTOCOL.md", "world.py", "learn.py", "score.py", "trial.py")


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def source_lock():
    files = {name: sha256((HERE / name).read_text("utf8").encode()).hexdigest()
             for name in FILES}
    assert files["PROTOCOL.md"] == PROTOCOL
    deps = [REPO / "research/v6a/capture.py", REPO / "continuity/experience_net.py",
            REPO / "continuity/plasticity.py"]
    for sub in ("Dorothy/model/V4E", "Dorothy/model/V4F", "Dorothy/engine"):
        deps += list((REPO / sub).rglob("*.py"))
    h = sha256()
    for p in sorted(deps):
        h.update(p.relative_to(REPO).as_posix().encode() + b"\0")
        h.update(p.read_text("utf8").encode() + b"\0")
    return dict(experiment=6404, reference=REFERENCE, source=files, dependencies=h.hexdigest(),
                seeds=list(SEEDS), steps=N, shared=SHARED,
                split={key: list(value) for key, value in GROUPS.items()})


def save(path, data):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False, indent=2)
        f.write("\n")


def read(path):
    return json.loads(path.read_text("utf8"))


def budget(root):
    size = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    if size >= 3 * 1024 ** 3:
        raise RuntimeError("Scratch cap reached")
    return size


def modes(group, family):
    if group in ("state", "head"):
        return (ENV[(family - GROUPS[group].start) % len(ENV)],)
    return ENV


def rng(family, key):
    return np.random.default_rng([6404, key, family])


def boundary(family):
    return int(rng(family, 0).choice((36, 40, 44)))


def events(family, scenario):
    """Uneven waits, four unlabelled prefixes, and an optional daily timetable."""
    if scenario not in ENV:
        raise ValueError(scenario)
    p = rng(family, 1)
    ranks = np.stack([p.permutation(4) for _ in range(3)])
    clock_ranks = p.permutation(6) % 4
    # Non-overlapping first-character allocation for every family and phrase.
    tails = p.choice(np.arange(0x4100, 0x4d00), (4, 2), replace=False)
    tags = [chr(0x3400 + family * 4 + j) + "".join(map(chr, pair)) for j, pair in enumerate(tails)]
    timetable = np.array([6.8, 7.7, 11.4, 13.1, 18.1, 21.2]) + p.uniform(-.23, .23, size=6)
    wait = np.array([.24, .87, 2.75, 6.8]) * p.uniform(.86, 1.15)
    size = np.array([12, 43, 87, 155]) * p.uniform(.88, 1.12)
    stay = np.array([.12, .35, .63, .84])
    switch = boundary(family)
    clock_start = int(p.integers(0, 6))
    at = float(timetable[clock_start])
    topic = int(p.integers(0, 4))
    length = 60
    # Draw exogenous inputs once so pairings do not move when a branch changes.
    jitter = p.random((N + 1, 8))
    noise = p.integers(0, 4, size=(N + 1, 3))
    channel_bias = int(p.choice((-1, 1)))
    prompts = p.integers(0, 2, N + 1)
    lengths = p.integers(18, 96, N + 1)
    confirmed = np.ones(N + 1, dtype=bool)
    if scenario == "sparse":
        confirmed[1:N] = False
        confirmed[rng(family, 9).choice(np.arange(1, N), 27, replace=False)] = True
    for t in range(N + 1):
        ch = int(scenario == "channel" and t >= switch)
        phrase = tags[topic]
        infix = chr(0x3a00 + int(200 * jitter[t, 0])) + chr(0x3c00 + ch)
        text = ((phrase + infix) * (1 + length // 5))[:length]
        if confirmed[t]:
            yield (text, 1704067200. + at * 3600., "·" * int(lengths[t]),
                   ch, int(prompts[t]), float(jitter[t, 7]))
        if t == N:
            return
        r = ranks[:, topic].copy()
        if scenario == "break" and t >= switch:
            r = 3 - r
        if scenario == "noise":
            r = noise[t]
        calendar = math.sin(at * math.pi / 12.)
        if scenario == "clock":
            slot = (clock_start + t) % 6
            r[1] = clock_ranks[slot]
            gap = (timetable[(slot + 1) % 6] - timetable[slot]) % 24.
            # Calendar jitter is on the arrival, not an accumulating clock drift.
            at = timetable[(slot + 1) % 6] + 24 * ((clock_start + t + 1) // 6)
            at += (jitter[t, 1] - .5) * min(.12, gap / 6.)
        else:
            factor = 1. if scenario == "noise" else 1. + .095 * calendar + .20 * ch * channel_bias
            at += wait[r[0]] * (.72 + .56 * jitter[t, 1]) * factor
        offset = 0. if scenario == "noise" else 7. * calendar + ch * channel_bias * 16.
        length = int(np.clip(round(size[r[1]] + (jitter[t, 3] - .5) * 26. + offset), 8, 205))
        if scenario == "noise":
            topic = int(jitter[t, 4] * 4.)
        elif jitter[t, 4] > stay[r[2]]:
            topic = (topic + 1 + int(3 * jitter[t, 5])) % 4


def setup():
    global frozen
    sys.path.insert(0, str(REPO / "research/v6a"))
    import capture as frozen
    frozen.setup()


def capture(family, mode):
    from storage import individual, calibration, Resonance
    from body import Body
    from resonance import _sketch
    from plasticity import Heads, design, encode_hidden
    from experience_net import ExperienceNet
    person = individual(frozen.MODEL, active=True)
    assert person.parameters == SHARED
    social, heads, net = Resonance(), Heads(), ExperienceNet()
    hidden = []
    tap = calibration().net[3].register_forward_hook(
        lambda module, args, out: hidden.append(out[0].detach().cpu().numpy().copy()))
    counts, previous = [0, 0], None
    codes, rows, outcomes, tokens, channels, times = {}, [], [], [], [], []
    try:
        for i, (text, at, reply, channel, hint, u) in enumerate(events(family, mode)):
            if i == 0:
                start = at
                body = Body(start)
            gap = at - body.at
            if gap >= 5. * 3600:
                body, _ = body.care("sleep", i)
                person.rest()
                body, _ = body.project(at).care("wake", i)
                person.wake()
            else:
                body = body.project(at)
            if body.satiety < .25 and gap >= 1800.:
                body, _ = body.care("feed", i)
            body = body.sense(text)
            key = _sketch(text)
            overlap = float(np.clip(key @ previous[-1], 0., 1.)) if previous is not None else 0.
            sensors = body.sensors(overlap, counts, (at - start) / 86400., 2 * i + 1)
            hidden.clear()
            receipt, readout = person.begin(i + 1, hint, sensors, uniform=u)
            assert len(hidden) == 2
            prior = np.asarray(readout["expected"])
            body = body.after(reply)
            post = np.array([body.energy, body.load])
            person.settle(receipt, post)
            counts[readout["chosen"]] += 1
            social_readout = social.observe("same", text, sensors, at, post, reply)
            if previous is not None:
                phi, base, slot, old_post, old_size, _ = previous
                y = np.asarray(social_readout["observed"])[[0, 1, 2, 3, 5]]
                assert np.allclose(y[:2], np.asarray(sensors)[[1, 3]] - old_post)
                assert abs(y[2] - overlap) < 1.e-9 and abs(y[3] - gap / (gap + 3600.)) < 1.e-9
                assert abs(y[4] - (len(text) / (len(text) + 140.) - old_size)) < 1.e-9
                outcomes.append(y)
                day = int(at // 86400.)
                net.learn(phi, base, y[:2], slot, day, heads.read(phi))
                heads.learn(phi, base, y[:2], slot, day)
            else:
                assert social_readout["observed"] is None
            current = design(sensors, prior, key, encode_hidden(hidden[0]))
            personal = prior + net.read(current, heads.read(current)).delta
            size = len(text) / (len(text) + 140.)
            hour = (at / 3600.) % 24.
            phase = hour * math.pi / 12.
            rows.append(np.r_[sensors, post, size, len(reply) / (len(reply) + 140.),
                              math.sin(phase), math.cos(phase), personal,
                              np.asarray(social_readout["expected"])[[2, 3, 5]]])
            tokens.append(codes.setdefault(text[:3], len(codes)))
            channels.append(channel)
            times.append(hour)
            previous = current, prior, readout["chosen"], post, size, key
        assert heads.count == net.count == len(outcomes) == len(rows) - 1
    finally:
        tap.remove()
    n = len(outcomes)
    def pad(a):
        x = np.asarray(a, dtype="<f4")
        out = np.zeros((N,) + x.shape[1:], dtype="<f4")
        out[:n] = x
        return out
    return dict(x=pad(rows[:n]), y=pad(outcomes), token=pad(tokens[:n]),
                channel=pad(channels[:n]), hour=pad(times[:n]), valid=pad(np.ones(n)))


def validate(data, group, f):
    names = modes(group, f)
    assert set(data) == {"x", "y", "token", "channel", "hour", "valid"}
    for key, a in data.items():
        trailing = {"x": (23,), "y": (5,)}.get(key, ())
        assert a.shape == (len(names), N, *trailing) and a.dtype == np.float32
        assert np.isfinite(a).all()
        for j, m in enumerate(names):
            n = 28 if m == "sparse" else N
            assert np.array_equal(data["valid"][j], np.arange(N) < n)
            assert not np.any(a[j, n:])
        if len(names) == 6:
            stop = boundary(f) + int(key != "y")
            assert np.array_equal(a[0, :stop], a[4, :stop])
    assert np.max(np.abs(data["y"])) <= 1.
    assert np.isin(data["channel"], [0, 1]).all() and np.isin(data["token"], range(4)).all()


def emit(args):
    group, f, path = args
    before = frozen.backbone_id()
    lives = [capture(f, m) for m in modes(group, f)]
    out = {k: np.stack([life[k] for life in lives]) for k in lives[0]}
    validate(out, group, f)
    assert frozen.backbone_id() == before
    with path.open("xb") as stream:
        np.savez(stream, **out)
    return path.name, sha(path), before, int(out["valid"].sum())


def build(root, group, workers):
    assert 1 <= workers <= 4 and group in GROUPS
    assert read(root / "registration.json") == source_lock()
    if group == "sealed":
        authorize(root)
    destination = root / group
    destination.mkdir(exist_ok=False)
    jobs = [(group, i, destination / f"{i}.npz") for i in GROUPS[group]]
    meta = dict(group=group, workers=workers, files={}, registration=sha(root / "registration.json"),
                pairs=0, trajectories=sum(len(modes(group, i)) for i in GROUPS[group]))
    start = time.monotonic()
    with ProcessPoolExecutor(max_workers=workers, initializer=setup) as pool:
        for n, (name, digest, frozen_id, pairs) in enumerate(pool.map(emit, jobs), 1):
            assert frozen_id == meta.setdefault("frozen", frozen_id)
            meta["pairs"] += pairs
            meta["files"][name] = digest
            if n % 8 == 0 or n == len(jobs):
                budget(root)
                print(group, n, "/", len(jobs), round(time.monotonic() - start, 1), "s", flush=True)
    assert read(root / "registration.json") == source_lock()
    save(destination / "manifest.json", meta)


def authorize(root):
    selection = read(root / "validation.json")
    lock = root / "weights" / "locked.json"
    data = read(lock)
    if not (selection["allowSealed"] is True and data["allowSealed"] is True
            and selection["lockSha"] == sha(lock) and selection["lock"] == data
            and data["registration"] == source_lock() and all(selection["checks"].values())
            and all(sha(root / "weights" / f) == h for f, h in data["weights"].items())):
        raise ValueError("Independent holdout remains locked")


def load(root, group):
    if group == "sealed":
        authorize(root)
    manifest = read(root / group / "manifest.json")
    assert manifest["group"] == group and manifest["registration"] == sha(root / "registration.json")
    assert source_lock() == read(root / "registration.json")
    archive = []
    for f in GROUPS[group]:
        name = f"{f}.npz"
        path = root / group / name
        assert sha(path) == manifest["files"][name]
        with np.load(path, allow_pickle=False) as arrays:
            data = dict(arrays)
        validate(data, group, f)
        archive.append(data)
    combined = {k: np.concatenate([d[k] for d in archive]) for k in archive[0]}
    assert int(combined["valid"].sum()) == manifest["pairs"]
    return combined, manifest["frozen"]
