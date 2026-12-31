"""2402 independent streams; new alphabets, varied break dates and held-out decoder.
No profile path, chat client, saved contacts, service call or virtual account.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import hashlib
import json
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import capture as frozen
import numpy as np

T=112
SCENARIOS=("stable","mirror","reverse","noise","rename")
SPLIT={"experts":range(2100,2196), "routing":range(3100,3172),
       "select":range(4100,4124), "sealed":range(5100,5132)}
AXES=frozen.AXES
SHARED=frozen.SHARED
sha=frozen.sha


def sources():
    """Only fingerprint the model and numerical sources actually needed here."""
    root=frozen.ROOT
    files=[HERE/"corpus.py",HERE.parent/"capture.py"]
    for mod in ("Dorothy/model/V4E","Dorothy/model/V4F","Dorothy/engine"):
        files.extend(p for p in (root/mod).rglob("*.py") if "__pycache__" not in p.parts)
    files.extend(root/"continuity"/n for n in ("plasticity.py","experience_net.py"))
    h=hashlib.sha256()
    for f in sorted(files):
        h.update(f.relative_to(root).as_posix().encode()+b"\0")
        h.update(f.read_text("utf8").encode()+b"\0")
    return h.hexdigest()


def scenarios(group,family):
    if group in ("select","sealed"):
        return SCENARIOS
    # A single trajectory per fit family. Include stationarity, reversal,
    # missing association and vocabulary transfer in both independent sets.
    return (("stable","mirror","reverse","noise","rename","noise")[family%6],)


def cut(family):
    return int(np.random.default_rng([2402,family,19]).choice([32,40,48,56,64]))


def stream(family,mode):
    if mode not in SCENARIOS:
        raise ValueError(mode)
    rng=np.random.default_rng([2402,family,31])
    k=int(rng.choice([4,6]))
    basis=rng.choice(np.arange(0x4e00,0x9fa0),size=(2,k,8),replace=False)
    ids=rng.integers(0,k,T+1)
    sides=np.tile([-1.,1.],k//2)
    signs=np.stack([rng.permutation(sides),rng.permutation(sides)],1)[ids[:-1]]
    random=rng.choice([-1.,1.],size=(T,2))
    jitter=rng.normal(size=(T,2))
    break_at=cut(family)
    if mode=="mirror":
        signs=-signs
    elif mode=="reverse":
        signs[break_at:]*=-1.
    elif mode=="noise":
        signs=random
    gap_scale=rng.uniform(.98,1.52)
    vol_scale=rng.uniform(2.7,4.6)
    gaps=3600.*np.exp(.22+gap_scale*signs[:,0]+.41*jitter[:,0]).clip(.08,10.)
    size=np.r_[8.,np.rint(8.+vol_scale*signs[:,1]+1.5*jitter[:,1]).clip(2,15)].astype(int)
    alt=rng.uniform(size=T+1)<.28
    positions=rng.integers(0,8,T+1)
    uniforms=rng.random(T+1)
    reply=rng.integers(15,86,T+1)
    cues=rng.integers(0,2,T+1)
    for t in range(T+1):
        # A new alphabet is a change in the stimulus at t=break_at;
        # the overlap observable one turn earlier also changes then.
        word=basis[int(mode=="rename" and t>=break_at),ids[t]].copy()
        if alt[t]:
            word[positions[t]]=0x3800+t
        text="".join(map(chr,word))*int(size[t])+chr(0x3400+t)
        yield text, float(gaps[t-1] if t else 0.), "·"*int(reply[t]), int(cues[t]), float(uniforms[t])


def replay(family,mode):
    """Capture real module outputs; no generated targets beyond measured observables."""
    from storage import individual,Resonance,calibration
    from body import Body
    from resonance import _sketch
    from plasticity import Heads,design,encode_hidden
    from experience_net import ExperienceNet
    person=individual(frozen.MODEL,active=True)
    assert person.parameters==SHARED
    observer,heads,net=Resonance(),Heads(),ExperienceNet()
    reads=[]
    def tap(module,args,out):
        reads.append(out[0].detach().cpu().numpy().copy())
    handle=calibration().net[3].register_forward_hook(tap)
    start=1712361600.
    b=Body(start)
    hist,key,y=[],[],[]
    counts=[0,0]
    prev=None
    try:
        for t,(text,gap,reply,cue,u) in enumerate(stream(family,mode)):
            arrival=b.at+gap
            if gap>=5.*3600:
                b,_=b.care("sleep",t)
                person.rest()
                b,_=b.project(arrival).care("wake",t)
                person.wake()
            else:
                b=b.project(arrival)
            if b.satiety<.25 and gap>=1800.:
                b,_=b.care("feed",t)
            b=b.sense(text)
            sketch=_sketch(text)
            overlap=float(np.clip(sketch@key[-1],0.,1.)) if key else 0.
            sensors=b.sensors(overlap,counts,(arrival-start)/86400,t*2+1)
            reads.clear()
            receipt,m=person.begin(t+1,cue,sensors,uniform=u)
            assert len(reads)==2
            base=np.array(m["expected"])
            b=b.after(reply)
            post=np.asarray([b.energy,b.load])
            person.settle(receipt,post)
            counts[m["chosen"]]+=1
            s=observer.observe("only",text,sensors,arrival,post,reply)
            if prev is not None:
                observed=np.asarray(s["observed"])[[0,1,2,3,5]]
                y.append(observed)
                phi,prior,slot,previous=prev
                assert np.allclose(observed[:2],np.asarray(sensors)[[1,3]]-previous)
                assert abs(observed[3]-gap/(gap+3600.))<1.e-10
                day=int(arrival//86400)
                net.learn(phi,prior,observed[:2],slot,day,heads.read(phi))
                heads.learn(phi,prior,observed[:2],slot,day)
            else:
                assert s["observed"] is None
            phi=design(sensors,base,sketch,encode_hidden(reads[0]))
            fitted=base+net.read(phi,heads.read(phi)).delta
            hist.append(np.r_[sensors,np.tanh(reads[0]),base,len(text)/(len(text)+140.),
                              fitted,np.asarray(s["expected"])[[2,3,5]]])
            key.append(sketch)
            prev=phi,base,m["chosen"],post
        assert heads.count==net.count==T
    finally:
        handle.remove()
    return dict(x=np.array(hist[:T],dtype="<f4"),key=np.array(key[:T],dtype="<f4"),
                y=np.array(y,dtype="<f4"))


def validate(data,group,family):
    assert set(data)=={"x","key","y"}
    streams=scenarios(group,family)
    for k,n in (("x",44),("key",16),("y",5)):
        a=data[k]
        assert a.shape==(len(streams),T,n) and np.isfinite(a).all() and a.dtype==np.float32
        if len(streams)==1:
            continue
        t=cut(family)
        if k!="y":
            assert np.array_equal(a[:,0],np.repeat(a[:1,0],len(streams),axis=0))
        for mode,count in (("reverse",t+int(k!="y")),("rename",t-int(k=="y"))):
            partner=streams.index(mode)
            assert np.array_equal(a[0,:count],a[partner,:count])
    assert np.max(np.abs(data["y"]))<=1.
    assert np.allclose(np.linalg.norm(data["key"],axis=-1),1.)


def emit(args):
    group,family,path=args
    before=frozen.backbone_id()
    lives=[replay(family,mode) for mode in scenarios(group,family)]
    data={k:np.stack([life[k] for life in lives]) for k in ("x","key","y")}
    validate(data,group,family)
    assert frozen.backbone_id()==before
    with path.open("xb") as f:
        np.savez(f,**data)
    return before,path.name,sha(path)


def build(root,group,workers):
    assert 1<=workers<=8 and not root.is_relative_to(frozen.ROOT)
    directory=root/group
    directory.mkdir(exist_ok=False,parents=True)
    meta=dict(sources=sources(),group=group,shared=SHARED,length=T,files={})
    jobs=[(group,i,directory/f"{i}.npz") for i in SPLIT[group]]
    start=time.monotonic()
    with ProcessPoolExecutor(max_workers=workers,initializer=frozen.setup) as pool:
        for n,(digest,name,token) in enumerate(pool.map(emit,jobs),1):
            assert digest==meta.setdefault("frozen",digest)
            meta["files"][name]=token
            if n%6==0 or n==len(jobs):
                print(group,n,"/",len(jobs),round(time.monotonic()-start,2),"s",flush=True)
    assert meta["sources"]==sources()
    (directory/"manifest.json").write_text(json.dumps(meta,indent=2)+"\n","utf8")


def load(root,group):
    directory=root/group
    meta=json.loads((directory/"manifest.json").read_text("utf8"))
    assert meta["group"]==group and meta["sources"]==sources()
    assert meta["shared"]==SHARED and meta["length"]==T
    assert set(meta["files"])=={f"{n}.npz" for n in SPLIT[group]}
    records=[]
    for family in SPLIT[group]:
        path=directory/f"{family}.npz"
        assert sha(path)==meta["files"][path.name]
        with np.load(path,allow_pickle=False) as stream_data:
            data=dict(stream_data)
        validate(data,group,family)
        records.append(data)
    return [np.concatenate([row[k] for row in records]) for k in ("x","key","y")],meta["frozen"]


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("group",choices=SPLIT)
    cli.add_argument("--workers",type=int,default=3)
    args=cli.parse_args()
    if not __debug__:
        raise SystemExit("Need assertions.")
    build(args.root.resolve(),args.group,args.workers)
