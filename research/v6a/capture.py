"""V6A protocol 2401: numeric worlds only. Never reads a profile or calls a client.

This script observes actual V4F+V4M and replays 2.2's personal prediction
algorithms as comparators. It does NOT run a desktop, choose a personality,
train shared arrays, or let an experimental prediction change its targets.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sys
import time

for var in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[var] = "1"
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LENGTH, CUT = 96, 48
AXES = ("energy", "load", "overlap", "gap", "volume")
GROUPS = {"fit":range(72), "valid":range(72,96), "blind":range(96,120)}
BRANCHES = ("stable", "mirror", "reverse", "noise")
SHARED = 40202627
MODEL = None


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def setup():
    global MODEL
    sys.path[:0] = [str(ROOT/"Dorothy"/"model"/"V4F"), str(ROOT/"Dorothy"/"engine"),
                    str(ROOT/"continuity")]
    from local_cpu import open_model
    import torch
    MODEL = open_model()
    torch.set_num_threads(1)


def backbone_id():
    from storage import calibration
    modules = (MODEL.model, MODEL.bundle.head, MODEL.mixer, calibration())
    tensors = {id(t):t for module in modules for t in module.parameters()}
    assert sum(t.numel() for t in tensors.values()) == SHARED
    assert not any(t.requires_grad for t in tensors.values())
    h = hashlib.sha256()
    for t in tensors.values():
        h.update(t.detach().cpu().numpy().tobytes())
    return h.hexdigest()


def script(family, branch):
    """Independent scene alphabets. Only subsequent observations carry effects.

    Destiny is NOT an input: each family's two balanced, anonymous timing
    and volume associations are independently permuted. No desired action.
    """
    if branch not in BRANCHES:
        raise ValueError(branch)
    rng = np.random.default_rng([2401, family])
    keys = rng.choice(np.arange(0x4e00,0x9fa0), size=(4,8), replace=False)
    words = ["".join(map(chr,k)) for k in keys]
    ids = rng.integers(0,4,LENGTH+1)
    signs = np.column_stack([rng.permutation([-1.,-1.,1.,1.]) for _ in range(2)])[ids[:-1]]
    independent = rng.choice([-1.,1.],size=signs.shape)
    jitter = rng.normal(0.,1.,signs.shape)
    if branch == "mirror":
        signs *= -1.
    elif branch == "reverse":
        signs[CUT:] *= -1.
    elif branch == "noise":
        signs = independent
    gap = np.exp(.22 + 1.32*signs[:,0] + .41*jitter[:,0]).clip(.08,10.) * 3600.
    lengths = np.r_[8, np.rint(8.+4.*signs[:,1]+1.5*jitter[:,1]).clip(2,15)].astype(int)
    draw = rng.random(LENGTH+1)
    # Output volume is exogenous and uncorrelated with chosen slot. An actual
    # prediction cannot improve this score by changing what gets delivered.
    delivery = rng.integers(15,86,LENGTH+1)
    cue = rng.integers(0,2,LENGTH+1)
    for i in range(LENGTH+1):
        token = words[ids[i]]
        text = token * int(lengths[i]) + chr(0x3400+i)
        yield text, float(gap[i-1] if i else 0.), "·"*int(delivery[i]), int(cue[i]), float(draw[i])


def capture(family, branch):
    from storage import individual, Resonance, calibration
    from body import Body
    from resonance import _sketch
    from plasticity import Heads, design, encode_hidden
    from experience_net import ExperienceNet
    actor = individual(MODEL, active=True)
    observer, linear, personal = Resonance(), Heads(), ExperienceNet()
    assert actor.parameters == SHARED
    hidden = []
    def tap(module, args, output):
        hidden.append(output[0].detach().cpu().numpy().copy())
    handle = calibration().net[3].register_forward_hook(tap)
    start = 1712361600.
    body = Body(start)
    keys, features, outcomes = [], [], []
    prior = None
    counts = [0,0]
    try:
        for i, (text, gap, reply, cue, draw) in enumerate(script(family, branch)):
            end = body.at + gap
            if gap >= 5.*3600:
                body, _ = body.care("sleep",i)
                actor.rest()
                body, _ = body.project(end).care("wake",i)
                actor.wake()
            else:
                body = body.project(end)
            if body.satiety < .25 and gap >= 1800:
                body, _ = body.care("feed",i)
            body = body.sense(text)
            key = _sketch(text)
            similarity = float(np.clip(key @ keys[-1], 0., 1.)) if keys else 0.
            x = body.sensors(similarity,counts,(body.at-start)/86400,2*i+1)
            at = body.at
            hidden.clear()
            receipt, audit = actor.begin(i+1,cue,x,uniform=draw)
            assert len(hidden)==2  # factual and ablated; do not mix
            h = hidden[0]
            base = np.asarray(audit["expected"])
            body = body.after(reply)
            post = [body.energy,body.load]
            actor.settle(receipt,post)
            counts[audit["chosen"]] += 1
            event = observer.observe("only",text,x,at,post,reply)
            if prior is not None:
                # Score the outcome that became measurable on this input.
                observed = np.asarray(event["observed"])[[0,1,2,3,5]]
                px, pb, slot, past_post = prior
                assert np.allclose(observed[:2],np.asarray(x)[[1,3]]-past_post)
                assert abs(observed[3]-gap/(gap+3600.))<1.e-10
                outcomes.append(observed)
                # Numeric shadow only, one update per adjacent pair. There
                # is no GUI policy, admission filter, or action supervision.
                day = int(at//86400)
                personal.learn(px,pb,observed[:2],slot,day,linear.read(px))
                linear.learn(px,pb,observed[:2],slot,day)
            else:
                assert event["observed"] is None
            current = design(x,base,key,encode_hidden(h))
            predicted = base + personal.read(current,linear.read(current)).delta
            features.append(np.r_[x, np.tanh(h), base, len(text)/(len(text)+140.),
                                  predicted, np.asarray(event["expected"])[[2,3,5]]])
            keys.append(key)
            prior = (current,base,audit["chosen"],np.asarray(post))
        assert personal.count == linear.count == LENGTH
    finally:
        handle.remove()
    # The final unobserved future is censored, never scored as a zero.
    return {k:np.asarray(v, dtype="<f4") for k,v in (
        ("x",features[:-1]),("key",keys[:-1]),("y",outcomes))}


def branches(part, family):
    if part=="fit":
        return (("stable","mirror","reverse","noise")[family%4],)
    return BRANCHES


def make_family(task):
    part, family, path = task
    before = backbone_id()
    records = [capture(family,b) for b in branches(part,family)]
    data = {name:np.stack([r[name] for r in records]) for name in records[0]}
    validate(data,part)
    assert before == backbone_id()
    tmp = path.with_suffix(".part")
    with tmp.open("wb") as f:
        np.savez(f, **data)
    tmp.replace(path)
    return before, path.name, sha(path)


def validate(data,part):
    expected = 1 if part=="fit" else len(BRANCHES)
    assert set(data)=={"key","x","y"}
    for name,width in (("key",16),("x",44),("y",5)):
        a = data[name]
        assert a.shape==(expected,LENGTH,width) and a.dtype==np.float32
        assert np.isfinite(a).all()
        if part!="fit":
            # x[CUT] also precedes the first changed consequence.
            limit = CUT if name=="y" else CUT+1
            assert np.array_equal(a[0,:limit],a[2,:limit])
            assert name=="y" or np.all(a[:,0]==a[0,0])
    assert np.allclose(np.linalg.norm(data["key"],axis=-1),1.)
    assert np.max(np.abs(data["y"]))<=1.


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out",type=Path)
    ap.add_argument("part",choices=GROUPS)
    ap.add_argument("--jobs",type=int,default=3)
    args = ap.parse_args()
    if not __debug__ or not 1 <= args.jobs <= 8:
        raise SystemExit("Need assertions, and 1 to 8 independent workers.")
    out = args.out.resolve()
    if out.is_relative_to(ROOT):
        raise SystemExit("Use a separate experiment directory outside the repository.")
    out.mkdir(parents=True,exist_ok=True)
    directory = out/args.part
    directory.mkdir(exist_ok=False)
    groups = GROUPS[args.part]
    tasks = [(args.part,j,directory/(str(j)+".npz")) for j in groups]
    t0 = time.monotonic()
    manifest = dict(part=args.part, script=sha(Path(__file__)), numpy=np.__version__,
                    files={}, shared=SHARED, length=LENGTH)
    with ProcessPoolExecutor(max_workers=args.jobs,initializer=setup) as pool:
        for i,(digest,name,check) in enumerate(pool.map(make_family,tasks),1):
            assert digest==manifest.setdefault("frozen",digest)
            manifest["files"][name]=check
            if i%4==0 or i==len(groups):
                print(args.part, i, "/", len(groups), round(time.monotonic()-t0,1),"s",flush=True)
    (directory/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n","utf8")


if __name__=="__main__":
    main()
