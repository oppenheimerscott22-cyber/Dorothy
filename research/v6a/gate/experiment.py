"""V6A.2 numeric-only stability/reversal experiment. See PROTOCOL.md."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
os.environ["CUBLAS_WORKSPACE_CONFIG"]=":4096:8"
import corpus
import torch
import numpy as np
from network import Batch,Scale,normalize,fixed,representation,availability
from router import Predictions,Router,context,choose,exponential,Offers,Decision
from corpus import T,SPLIT,SCENARIOS,sha,cut,load


SEEDS=(71,193,397)
NAMES=("state","fast","slow","personal")
ROUTERS=("gate","no_loss","no_prior")
BASELINES=NAMES+("mean","trace_ridge","constant","adaptive")
GRID=[(half,temp) for half in (1.5,5.,18.) for temp in (.5,2.,8.)]
BATCH_SIZE=16
EXPERT_EPOCHS=96
GATE_EPOCHS=80
GATE_BATCH=18


def lock():
    scripts=[HERE/k for k in ("corpus.py","experiment.py","router.py","PROTOCOL.md")]
    scripts+=[HERE.parent/k for k in ("capture.py","network.py")]
    return {str(p.relative_to(HERE.parent).as_posix()):
            hashlib.sha256(p.read_text("utf8").encode()).hexdigest() for p in scripts}


def save(path,data):
    with path.open("x",encoding="utf8",newline="\n") as f:
        json.dump(data,f,indent=2,ensure_ascii=False,allow_nan=False)
        f.write("\n")


def tensor_data(root,group,device):
    data,fingerprint=load(root,group)
    return Batch(*(torch.from_numpy(x).to(device) for x in data)),fingerprint


def section(group,device):
    """Only scoring uses the hidden family boundaries and scenario order."""
    assert group in ("select","sealed")
    n=len(SPLIT[group])
    times=torch.arange(T,device=device)
    mask=[]
    for scenario in ("stable","mirror","change24","later24","noise","rename"):
        branch="reverse" if scenario in ("change24","later24") else scenario
        j=SCENARIOS.index(branch)
        begin=torch.tensor([cut(family) for family in SPLIT[group]],device=device)
        if scenario=="later24":
            begin=begin+24
        length=24 if branch=="reverse" else 48
        valid=(times>=begin[:,None]) & (times<begin[:,None]+length)
        assert tuple(valid.shape)==(n,T) and bool((valid.sum(1)==length).all())
        mask.append((scenario,j,valid.float()/length))
    return mask


def costs(errors,mask):
    group=errors.reshape(-1,len(SCENARIOS),T,errors.size(-1))
    detail={name:(group[:,j]*w[...,None]).sum(1) for name,j,w in mask}
    scores=(detail["stable"]+detail["mirror"]+detail["change24"]+detail["later24"]+
            2.*detail["noise"]+2.*detail["rename"])/8.
    return scores,detail


def measure(error,mask):
    return float(costs(error,mask)[0].mean())


def ridge_rows(batch,scale):
    x,p=representation(batch,scale,"full",*fixed(batch.y.device))
    x=torch.cat([x,torch.ones_like(x[...,:1])],-1).double()
    return x*availability(x),p


def ridge_fit(fit,select,scale,mask):
    x,p=ridge_rows(fit,scale)
    x=x.flatten(0,1)
    y=(normalize(fit,scale)[1]-p).flatten(0,1).double()
    gram=x.T@x
    cross=x.T@y
    eye=torch.eye(len(gram),device=gram.device,dtype=gram.dtype)
    s,ps=ridge_rows(select,scale)
    truth=normalize(select,scale)[1]
    scores=[]
    for lam in (.1,1.,10.,100.,1000.):
        w=torch.linalg.solve(gram+lam*eye,cross)
        err=(ps+(s@w).float()-truth).square()
        scores.append((measure(err,mask),lam,w))
    return min(scores,key=lambda row:row[0])


def snapshot(module):
    return {k:p.detach().cpu().numpy().copy() for k,p in module.state_dict().items()}


def restore(path,module,device):
    with np.load(path,allow_pickle=False) as archive:
        module.load_state_dict({k:torch.tensor(archive[k],device=device) for k in archive},strict=True)
    return module.to(device).eval().requires_grad_(False)


def fit_predictions(fit,scale,seed):
    """No validation, gate examples or evaluation output enters this stage."""
    torch.manual_seed(seed)
    model=Predictions().to(fit.x.device)
    optim=torch.optim.AdamW(model.parameters(),lr=.003,weight_decay=.005,foreach=False)
    rng=torch.Generator().manual_seed(seed+101)
    for _ in range(EXPERT_EPOCHS):
        order=torch.randperm(len(fit.x),generator=rng)
        for ids in order.split(BATCH_SIZE):
            idx=ids.to(fit.x.device)
            batch=Batch(*(x.index_select(0,idx) for x in fit))
            offer=model(batch,scale)
            truth=normalize(batch,scale)[1]
            # No expert learns from the identity of a scenario or action.
            err=(offer.prediction[...,:3]-truth.unsqueeze(-1)).square()
            valid=offer.ready[...,:3].unsqueeze(-2)
            loss=(err*valid).sum()/(5*valid.sum())
            optim.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True,foreach=False)
            optim.step()
    return model.eval().requires_grad_(False)


def pick(data,ids):
    p,ready=data.offers
    return Decision(Offers(p.index_select(0,ids),ready.index_select(0,ids)),
                    data.evidence.index_select(0,ids),data.similarity.index_select(0,ids))


def fit_router(mode,obs,truth,check,target,mask,seed):
    """The gate receives only detached expert proposals and delayed errors."""
    device=truth.device
    torch.manual_seed(seed+1000)
    model=Router(mode).to(device)
    optim=torch.optim.AdamW(model.parameters(),lr=.006,weight_decay=.01,foreach=False)
    rng=torch.Generator().manual_seed(seed+2000)
    best=None
    assert not obs.offers.prediction.requires_grad and not obs.evidence.requires_grad
    for epoch in range(1,GATE_EPOCHS+1):
        for ids in torch.randperm(len(truth),generator=rng).split(GATE_BATCH):
            idx=ids.to(device)
            pred,_=model(pick(obs,idx))
            loss=(pred-truth.index_select(0,idx)).square().mean()
            optim.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.,error_if_nonfinite=True,foreach=False)
            optim.step()
        if epoch%4==0:
            with torch.no_grad():
                score=measure((model(check)[0]-target).square(),mask)
                assert np.isfinite(score)
                if best is None or score<best[0]:
                    best=(score,epoch,snapshot(model))
    return best


def fixed_blend(offer,target):
    """Best observed static convex combination from the routing subset."""
    logits=target.new_zeros((5,4),requires_grad=True)
    opt=torch.optim.Adam([logits],lr=.06,foreach=False)
    for _ in range(160):
        prediction,_=choose(*offer,logits)
        loss=(prediction-target).square().mean()
        opt.zero_grad(set_to_none=True)
        loss.backward()
        opt.step()
    return logits.detach()


def fit(root,device):
    train,source=tensor_data(root,"experts",device)
    route,source2=tensor_data(root,"routing",device)
    select,source3=tensor_data(root,"select",device)
    assert source==source2==source3
    where=root/"weights"
    where.mkdir(exist_ok=False)
    scale=Scale.fit(train)
    np.savez(where/"scale.npz",**{k:v.cpu().numpy() for k,v in scale._asdict().items()})
    prefix={k:sha(root/k/"manifest.json") for k in ("experts","routing","select")}
    mask=section("select",device)
    target=normalize(select,scale)[1]
    truth=normalize(route,scale)[1]
    scores={key:[] for key in BASELINES+ROUTERS}
    meta=dict(protocol=2402,code=lock(),frozen=source,shared=corpus.SHARED,manifests=prefix,
              device=str(device),torch=str(torch.__version__),numpy=np.__version__,seeds=SEEDS,
              expertEpochs=EXPERT_EPOCHS,
              parameters={mode:sum(p.numel() for p in Router(mode).parameters()) for mode in ROUTERS})
    meta["parameters"]["predictors"]=sum(p.numel() for p in Predictions().parameters())
    val,penalty,coef=ridge_fit(train,select,scale,mask)
    np.savez(where/"ridge.npz",weights=coef.cpu().numpy())
    scores["trace_ridge"].append(val)
    scores["mean"].append(measure(target.square(),mask))
    meta["ridgePenalty"]=penalty
    locks=[]
    for seed in SEEDS:
        predictor=fit_predictions(train,scale,seed)
        np.savez(where/f"predict-{seed}.npz",**snapshot(predictor))
        r=predictor(route,scale)
        s=predictor(select,scale)
        for j,name in enumerate(NAMES):
            scores[name].append(measure((s.prediction[...,j]-target).square(),mask))
        blend=fixed_blend(r,truth)
        np.savez(where/f"constant-{seed}.npz",logits=blend.cpu().numpy())
        scores["constant"].append(measure((choose(*s,blend)[0]-target).square(),mask))
        configs=[]
        for half,temp in GRID:
            alt=exponential(s,target,half,temp)
            configs.append((measure((alt-target).square(),mask),half,temp))
        best=min(configs)
        scores["adaptive"].append(best[0])
        locked=dict(seed=seed,decay=best[1],temperature=best[2],epochs={})
        for mode in ROUTERS:
            paths=3 if mode=="no_prior" else 4
            a=context(r,route,scale,paths)
            b=context(s,select,scale,paths)
            score,epoch,weights=fit_router(mode,a,truth,b,target,mask,seed)
            locked["epochs"][mode]=epoch
            scores[mode].append(score)
            np.savez(where/f"{mode}-{seed}.npz",**weights)
        locks.append(locked)
        print("validation",seed,locked,{k:round(v[-1],5) for k,v in scores.items()},flush=True)
    meta["settings"]=locks
    meta["validation"]={k:float(np.mean(v)) for k,v in scores.items()}
    meta["control"]=min(BASELINES,key=meta["validation"].get)
    meta["files"]={f.name:sha(f) for f in sorted(where.glob("*.npz"))}
    assert lock()==meta["code"]
    save(where/"locked.json",meta)
    print("LOCK",sha(where/"locked.json"),meta["control"],flush=True)


def paired(a,b):
    assert a.shape==b.shape==(32,)
    sample=np.random.default_rng(2402).integers(32,size=(10000,32))
    pct=100.*(1.-a[sample].mean(1)/b[sample].mean(1))
    return {"gainPct":float(100.*(1.-a.mean()/b.mean())),
            "ci95Pct":np.percentile(pct,[2.5,97.5]).tolist()}


def report(err,mask):
    means,windows=costs(err.cpu().double(),mask)
    return dict(balanced=float(means.mean()),byAxis=means.mean(0).tolist(),
                byFamily=means.mean(1).tolist(),
                windows={k:float(v.mean()) for k,v in windows.items()})


def check_prefix(prediction,mixture):
    rows=prediction.reshape(-1,5,T,5)
    weights=mixture.reshape(-1,5,T,5,4)
    cold=(rows[:,:,0]-rows[:,:1,0]).abs().max()
    assert float(cold)<1.e-5
    for i,family in enumerate(SPLIT["sealed"]):
        t=cut(family)
        for branch,stop in ((2,t+1),(4,t)):
            for view in (rows,weights):
                assert torch.allclose(view[i,0,:stop],view[i,branch,:stop],atol=2.e-5,rtol=0.)
    return float(cold)


@torch.no_grad()
def evaluate(root,device):
    folder=root/"weights"
    meta=json.loads((folder/"locked.json").read_text("utf8"))
    assert meta["code"]==lock() and meta["shared"]==corpus.SHARED
    assert meta["control"]==min(BASELINES,key=meta["validation"].get)
    assert meta["device"]==str(device) and meta["torch"]==str(torch.__version__)
    assert meta["numpy"]==np.__version__ and tuple(meta["seeds"])==SEEDS
    assert all(sha(root/k/"manifest.json")==v for k,v in meta["manifests"].items())
    assert all(sha(folder/k)==v for k,v in meta["files"].items())
    data,fingerprint=tensor_data(root,"sealed",device)
    assert fingerprint==meta["frozen"]
    with np.load(folder/"scale.npz",allow_pickle=False) as scales:
        scale=Scale(*(torch.tensor(scales[k],device=device) for k in Scale._fields))
    mask=section("sealed","cpu")
    target=normalize(data,scale)[1]
    errors={name:[] for name in BASELINES+ROUTERS}
    errors["mean"].append(target.square())
    with np.load(folder/"ridge.npz",allow_pickle=False) as ar:
        matrix=torch.tensor(ar["weights"],device=device)
    design,prior=ridge_rows(data,scale)
    errors["trace_ridge"].append((prior+(design@matrix).float()-target).square())
    cold=[]
    shares=[]
    for cfg in meta["settings"]:
        seed=cfg["seed"]
        pred=restore(folder/f"predict-{seed}.npz",Predictions(),device)
        proposals=pred(data,scale)
        for j,name in enumerate(NAMES):
            errors[name].append((proposals.prediction[...,j]-target).square())
        with np.load(folder/f"constant-{seed}.npz",allow_pickle=False) as ar:
            logits=torch.tensor(ar["logits"],device=device)
        errors["constant"].append((choose(*proposals,logits)[0]-target).square())
        adaptive=exponential(proposals,target,cfg["decay"],cfg["temperature"])
        errors["adaptive"].append((adaptive-target).square())
        for mode in ROUTERS:
            router=restore(folder/f"{mode}-{seed}.npz",Router(mode),device)
            proposal=context(proposals,data,scale,3 if mode=="no_prior" else 4)
            forecast,a=router(proposal)
            errors[mode].append((forecast-target).square())
            if mode=="gate":
                cold.append(check_prefix(forecast,a))
                shares.append(a.mean(-2))
                assert torch.allclose(a.sum(-1),torch.ones_like(a[...,0]),atol=1.e-6)
                assert not torch.any(a.masked_select(~proposals.ready.unsqueeze(-2)))
    authority=costs(torch.stack(shares).mean(0).cpu().double(),mask)[1]
    summary={n:report(torch.stack(e).mean(0),mask) for n,e in errors.items()}
    gate=summary["gate"]
    wins={n:paired(np.array(gate["byFamily"]),np.array(v["byFamily"]))
          for n,v in summary.items() if n!="gate"}
    control=meta["control"]
    main=wins[control]
    delta={k:100.*(1.-loss/summary[control]["windows"][k]) for k,loss in gate["windows"].items()}
    checks={"benefit":main["gainPct"]>=5. and main["ci95Pct"][0]>0.,
            "worstWindow":min(delta.values())>=-2.,
            "earlyAndNoise":min(delta["change24"],delta["noise"])>=0.,
            "settledLossHelps":wins["no_loss"]["ci95Pct"][0]>0.,
            "notWorseWithoutSharedControl":wins["no_prior"]["ci95Pct"][0]>=-2.,
            "cold":max(cold)<1.e-5}
    return dict(experiment=2402,synthetic=True,shared=corpus.SHARED,
                counts={k:len(v) for k,v in SPLIT.items()},steps=T,axes=corpus.AXES,
                lock=meta,lockSha=sha(folder/"locked.json"),sealedSha=sha(root/"sealed"/"manifest.json"),
                targetStd=scale.sy.tolist(),windowGainsPct=delta,
                seedScores={k:[measure(e.cpu().double(),mask) for e in v] for k,v in errors.items()},
                scores=summary,paired=wins,authorityOrder=NAMES,
                authority={k:v.mean(0).tolist() for k,v in authority.items()},
                coldSpread=cold,checks=checks,allPassed=all(checks.values()))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    ap.add_argument("mode",choices=("fit","evaluate","replay"))
    ap.add_argument("--device",choices=("cuda","cpu"),default="cpu")
    args=ap.parse_args()
    root=args.root.resolve(strict=True)
    if not __debug__ or root.is_relative_to(corpus.frozen.ROOT):
        raise SystemExit("Use assertions and an external workspace.")
    device=torch.device(args.device)
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32=False
    if device.type=="cuda":
        torch.cuda.set_per_process_memory_fraction(.20)
    if args.mode=="fit":
        fit(root,device)
        return
    path=root/"result-2402.json"
    if path.exists() and args.mode=="evaluate":
        raise SystemExit("Already sealed. Use replay.")
    result=evaluate(root,device)
    if args.mode=="evaluate":
        save(path,result)
    else:
        assert json.loads(path.read_text("utf8"))==json.loads(json.dumps(result))
        print("EXACT REPLAY",sha(path))
    print({key:round(item["balanced"],6) for key,item in result["scores"].items()})
    print("control",result["lock"]["control"],result["paired"][result["lock"]["control"]])
    print("windows",result["windowGainsPct"])
    print("checks",result["checks"])


if __name__=="__main__":
    main()
