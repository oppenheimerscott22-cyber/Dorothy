"""Train on fit, select on valid, then open the untouched family holdout once."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
os.environ["CUBLAS_WORKSPACE_CONFIG"] = ":4096:8"
from capture import GROUPS, ROOT, LENGTH, CUT, SHARED, AXES, sha, validate

import numpy as np
import torch
from network import Batch, Latent, Scale, availability, fixed, normalize, representation


SEEDS=(17,43,89)
MODES=("state_only","without_shared","without_hidden","full")
EPOCHS=120
WINDOWS={"stable":(0,CUT,LENGTH), "mirror":(1,CUT,LENGTH),
         "change24":(2,CUT,CUT+24), "later24":(2,CUT+24,LENGTH),
         "noise":(3,CUT,LENGTH)}
CONTROLS=("mean","frozen_social","personal_social","static_ridge","trace_ridge","state_only")
PENALTIES=(.1,1.,10.,100.,1000.)


def save_json(path,data):
    with path.open("x",encoding="utf8",newline="\n") as f:
        json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write("\n")


def code():
    return {p:hashlib.sha256((HERE/p).read_text("utf8").encode()).hexdigest()
            for p in ("PROTOCOL.md","capture.py","network.py","run.py")}


def read(part,root,device):
    path=root/part
    manifest=json.loads((path/"manifest.json").read_text("utf8"))
    assert manifest["part"]==part and manifest["script"]==sha(HERE/"capture.py")
    assert manifest["shared"]==SHARED and manifest["length"]==LENGTH
    assert sorted(manifest["files"])==sorted(str(i)+".npz" for i in GROUPS[part])
    groups=[]
    for i in GROUPS[part]:
        item=path/(str(i)+".npz")
        assert sha(item)==manifest["files"][item.name]
        with np.load(item,allow_pickle=False) as stream:
            data=dict(stream)
        validate(data,part)
        groups.append(data)
    numeric=Batch(*(torch.from_numpy(np.concatenate([g[k] for g in groups])).to(device)
                    for k in Batch._fields))
    return numeric,manifest["frozen"]


def costs(loss):
    """[families * 4, time, channel] -> [families] and per-axis means."""
    loss=loss.reshape(-1,4,LENGTH,5)
    detail={name:loss[:,b,start:end].mean(1)
            for name,(b,start,end) in WINDOWS.items()}
    total=((detail["stable"]+detail["mirror"])/2 +
           (detail["change24"]+detail["later24"])/2 + detail["noise"])/3
    return total.mean(-1),detail


def ridge_x(batch,scale,mode):
    x,prior=representation(batch,scale,mode,*fixed(batch.y.device))
    return torch.cat([torch.ones_like(x[...,:1]),x],-1).double()*availability(x),prior


def ridge_fit(train,valid,scale,mode):
    x,p=ridge_x(train,scale,mode)
    xx=x.flatten(0,1)
    y=(normalize(train,scale)[1]-p).flatten(0,1).double()
    gram=xx.T@xx
    cov=xx.T@y
    eye=torch.eye(len(gram),device=x.device,dtype=x.dtype)
    v,pv=ridge_x(valid,scale,mode)
    truth=normalize(valid,scale)[1]
    candidates=[]
    for penalty in PENALTIES:
        w=torch.linalg.solve(gram+eye*penalty,cov)
        err=(pv+(v@w).float()-truth).square()
        candidates.append((float(costs(err)[0].mean()),penalty,w))
    return min(candidates,key=lambda p:p[0])


def train_net(train,valid,scale,mode,seed):
    device=train.x.device
    torch.manual_seed(seed)
    model=Latent(mode).to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=.003,weight_decay=.005,foreach=False)
    n=train.x.size(0)
    rand=torch.Generator(device="cpu").manual_seed(seed+2401)
    truth=normalize(valid,scale)[1]
    best=None
    for epoch in range(1,EPOCHS+1):
        order=torch.randperm(n,generator=rand)
        for ids in order.split(24):
            take=ids.to(device)
            batch=Batch(*(a.index_select(0,take) for a in train))
            opt.zero_grad(set_to_none=True)
            pred,_=model(batch,scale)
            loss=(pred-normalize(batch,scale)[1]).square().mean()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True,foreach=False)
            opt.step()
        if epoch%4==0:
            with torch.no_grad():
                valid_loss=(model(valid,scale)[0]-truth).square()
                score=float(costs(valid_loss)[0].mean())
            assert np.isfinite(score)
            if best is None or score<best[0]:
                best=(score,epoch,{k:v.detach().cpu().numpy().copy() for k,v in model.state_dict().items()})
    return best


def plain(batch,scale):
    x=batch.x
    # Frozen = frozen neural parameters plus the existing per-life dynamic
    # state. "mean" is the zero-personal-learning, constant reference.
    return {"mean":torch.zeros_like(batch.y),
            "frozen_social":(torch.cat((x[...,36:38],x[...,-3:]),dim=-1)-scale.my)/scale.sy,
            "personal_social":(x[...,-5:]-scale.my)/scale.sy}


def fit(root,device):
    train,fingerprint=read("fit",root,device)
    valid,check=read("valid",root,device)
    assert fingerprint==check
    folder=root/"heads"
    folder.mkdir(exist_ok=False)
    scale=Scale.fit(train)
    np.savez(folder/"scale.npz",**{k:v.cpu().numpy() for k,v in scale._asdict().items()})
    scores={k:float(costs((v-normalize(valid,scale)[1]).square())[0].mean())
            for k,v in plain(valid,scale).items()}
    selection={"experiment":2401,"code":code(),"shared":SHARED,"frozen":fingerprint,
               "device":str(device),"torch":str(torch.__version__),"numpy":np.__version__,
               "manifests":{p:sha(root/p/"manifest.json") for p in ("fit","valid")},
               "criteria":scores,"networks":{},"penalties":{}}
    for name,mode in (("static_ridge","state_only"),("trace_ridge","full")):
        score,penalty,w=ridge_fit(train,valid,scale,mode)
        scores[name]=score
        selection["penalties"][name]=penalty
        np.savez(folder/(name+".npz"),weights=w.cpu().numpy())
    print("validation controls",scores,flush=True)
    for mode in MODES:
        records=[]
        for seed in SEEDS:
            score,epoch,params=train_net(train,valid,scale,mode,seed)
            np.savez(folder/f"{mode}-{seed}.npz",**params)
            records.append(dict(seed=seed,epoch=epoch,score=score))
            print("validation",mode,records[-1],flush=True)
        selection["networks"][mode]=dict(
            parameters=sum(t.numel() for t in Latent(mode).parameters()),trials=records)
        scores[mode]=float(np.mean([r["score"] for r in records]))
    selection["comparator"]=min(CONTROLS,key=scores.get)
    selection["files"]={f.name:sha(f) for f in sorted(folder.glob("*.npz"))}
    save_json(folder/"selection.json",selection)
    print("LOCKED",sha(folder/"selection.json"),selection["comparator"],flush=True)


def interval(a,b):
    # World-level paired percentile bootstrap. Four branches are NOT
    # independent. Seeds are averaged as losses before drawing 24 families.
    assert len(a)==len(b)==24
    groups=np.random.default_rng(2401).integers(len(a),size=(10000,len(a)))
    score=100.*(1.-a[groups].mean(1)/b[groups].mean(1))
    return dict(improvementPct=float(100.*(1.-a.mean()/b.mean())),
                familyCI95Pct=np.percentile(score,[2.5,97.5]).tolist())


def summary(loss):
    totals,detail=costs(loss)
    axes=((detail["stable"]+detail["mirror"])/2+
          (detail["change24"]+detail["later24"])/2+detail["noise"])/3
    return {"balanced":float(totals.mean()),"byAxis":axes.mean(0).tolist(),
            "byWindow":{k:float(v.mean()) for k,v in detail.items()},
            "familyLoss":totals.tolist()}


@torch.no_grad()
def evaluate(root,device):
    folder=root/"heads"
    selection=json.loads((folder/"selection.json").read_text("utf8"))
    assert selection["code"]==code() and selection["shared"]==SHARED
    assert selection["torch"]==str(torch.__version__) and selection["numpy"]==np.__version__
    assert str(device)==selection["device"]
    assert all(sha(root/k/"manifest.json")==v for k,v in selection["manifests"].items())
    assert all(sha(folder/k)==v for k,v in selection["files"].items())
    assert selection["comparator"]==min(CONTROLS,key=selection["criteria"].get)
    blind,fingerprint=read("blind",root,device)
    assert fingerprint==selection["frozen"]
    with np.load(folder/"scale.npz",allow_pickle=False) as values:
        scale=Scale(*(torch.tensor(values[k],device=device) for k in Scale._fields))
    truth=normalize(blind,scale)[1]
    predictions=plain(blind,scale)
    for name,mode in (("static_ridge","state_only"),("trace_ridge","full")):
        x,p=ridge_x(blind,scale,mode)
        with np.load(folder/(name+".npz"),allow_pickle=False) as values:
            w=torch.tensor(values["weights"],device=device)
        predictions[name]=p+(x@w).float()
    errors={k:(v-truth).square() for k,v in predictions.items()}
    by_seed={}
    flipped=[]
    latent=[]
    cold=[]
    swap=[]
    for mode in MODES:
        model=Latent(mode).to(device).eval()
        trials=[]
        for seed in SEEDS:
            with np.load(folder/f"{mode}-{seed}.npz",allow_pickle=False) as values:
                model.load_state_dict({k:torch.tensor(values[k],device=device) for k in values},strict=True)
            pred,h=model(blind,scale)
            trials.append((pred-truth).square())
            if mode=="full":
                flipped.append((model(blind,scale,disrupt=True)[0]-truth).square())
                rows=pred.reshape(-1,4,LENGTH,5)
                assert torch.allclose(rows[:,0,:CUT+1],rows[:,2,:CUT+1],atol=2.e-5,rtol=0.)
                assert torch.allclose(pred[:,0],predictions["personal_social"][:,0],atol=1.e-6,rtol=0.)
                first=pred[:,0].reshape(-1,4,5)
                cold.append(float((first-first[:,:1]).abs().max()))
                z=h.reshape(-1,4,LENGTH,16)
                delta=(z[:,0]-z[:,1]).square().mean(-1).sqrt()
                latent.append(dict(atStart=float(delta[:,0].max()),later=float(delta[:,CUT:].mean())))
                # Compare identical last probes over paired prior traces.
                # This swaps complete *past* rows, not today's x, key or target.
                donor=Batch(*(torch.cat([a[1::4,:-1],a[::4,-1:]],1) for a in blind))
                alt,alt_h=model(donor,scale)
                swap.append(dict(
                    standardizedOutputRms=float((pred[::4,-1]-alt[:,-1]).square().mean().sqrt()),
                    hiddenRms=float((h[::4,-1]-alt_h[:,-1]).square().mean().sqrt())))
        errors[mode]=torch.stack(trials).mean(0)
        by_seed[mode]=[float(costs(t)[0].mean()) for t in trials]
    errors["wrong_key"]=torch.stack(flipped).mean(0)
    scores={k:summary(t.cpu().double()) for k,t in errors.items()}
    candidate=scores["full"]
    ref=selection["comparator"]
    paired={k:interval(np.asarray(candidate["familyLoss"]),np.asarray(other["familyLoss"]))
            for k,other in scores.items() if k!="full"}
    diff={k:100.*(1.-v/scores[ref]["byWindow"][k]) for k,v in candidate["byWindow"].items()}
    gain=paired[ref]
    gates={"beatsControl":gain["improvementPct"]>=5. and gain["familyCI95Pct"][0]>0.,
           "worstWindow":min(diff.values())>=-2.,
           "historyHelps":paired["state_only"]["familyCI95Pct"][0]>0.,
           "sharedAddsEvidence":paired["without_shared"]["familyCI95Pct"][0]>0.,
           "hiddenAddsEvidence":paired["without_hidden"]["familyCI95Pct"][0]>0.,
           "identicalColdStarts":max(cold)<1.e-5}
    return dict(experiment=2401,synthetic=True,shared=SHARED,branches=["stable","mirror","reverse","noise"],
                worlds=dict(fit=72,validation=24,blind=24),axes=AXES,steps=LENGTH,
                scale=scale.sy.tolist(),seeds=SEEDS,selection=selection,seedLosses=by_seed,
                blindManifest=sha(root/"blind"/"manifest.json"),headLock=sha(folder/"selection.json"),
                scores=scores,paired=paired,byWindowVsControlPct=diff,
                pairedHiddenRms=latent,identicalProbeHistorySwap=swap,
                coldSpread=cold,gates=gates,allGates=all(gates.values()))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out",type=Path)
    ap.add_argument("mode",choices=("fit","blind","replay"))
    ap.add_argument("--device",choices=("cpu","cuda"),default="cpu")
    args=ap.parse_args()
    if not __debug__:
        raise SystemExit("Assertions must stay enabled.")
    root=args.out.resolve(strict=True)
    if root.is_relative_to(ROOT):
        raise SystemExit("Use an external work directory.")
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32=False
    device=torch.device(args.device)
    if device.type=="cuda":
        torch.cuda.set_per_process_memory_fraction(.20)
    if args.mode=="fit":
        fit(root,device)
        return
    result=root/"result-2401.json"
    if args.mode=="blind" and result.exists():
        raise SystemExit("Blind result already sealed; use replay.")
    report=evaluate(root,device)
    if args.mode=="replay":
        assert json.loads(result.read_text("utf8"))==json.loads(json.dumps(report))
        print("Exact replay OK",sha(result))
    else:
        save_json(result,report)
    for k,row in report["scores"].items():
        print(k,round(row["balanced"],6))
    print("paired",report["paired"][report["selection"]["comparator"]])
    print("windows",report["byWindowVsControlPct"])
    print("gates",report["gates"])


if __name__=="__main__":
    main()
