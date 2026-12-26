"""Stage A: train one common memory from past observations and future consequences."""
import sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
def batches(v):
    return torch.arange(len(v.seq),device=v.seq.device).split(64)
@torch.no_grad()
def valid(net,ds):
    net.eval()
    z=[]
    for i,v in enumerate(ds):
        losses=[]
        for q in batches(v):
            h=collect(net,v,i,q)
            o=net.head(h)
            loss=taskloss(o,v.target[q],v.memory[q])
            losses.append(float(loss)*len(q))
        z.append(sum(losses)/len(v.seq))
    return z
def train(seed):
    plan=read(ROOT/'protocol.json')
    ok(seed in plan['seeds'],'unplanned run')
    path=ROOT/'runs'/str(seed)
    ok(not path.exists(),'refuse overwrite')
    dev=device(seed)
    ok(dev.type=='cuda','GPU training requested')
    tr=data('train',dev)
    units=[v.units.cpu().tolist() for v in tr]
    va=data('valid',dev,units)
    net=Brain().restore().to(dev)
    keys=[k for k,v in net.named_parameters() if not (k.startswith('experts.') or k.startswith('router.'))]
    pars=[v for k,v in net.named_parameters() if k in keys]
    opt=torch.optim.AdamW(pars,lr=plan['lr_a'],weight_decay=.004,foreach=False)
    path.mkdir(parents=True)
    write(path/'start.json',dict(seed=seed,units=units,weights=BASE,parameters=TOTAL,
        gpu=torch.cuda.get_device_name(0),torch=str(torch.__version__),numpy=np.__version__,
        files={n:sha(ROOT/n) for n in ['base.py','encode.py','inputs.json','protocol.json']}))
    begin=time.monotonic()
    g=torch.Generator().manual_seed(seed)
    best=1.e20;curve=[]
    for epoch in range(1,plan['epochs_a']+1):
        net.train()
        ids=[torch.randperm(len(v.seq),generator=g).to(dev).chunk(16) for v in tr]
        for j in range(16):
            opt.zero_grad(set_to_none=True)
            total=0.
            for k,v in enumerate(tr):
                q=ids[k][j]
                z=collect(net,v,k,q)
                total=total+taskloss(net.head(z),v.target[q],v.memory[q])
            total.backward()
            nn.utils.clip_grad_norm_(pars,1.,error_if_nonfinite=True)
            opt.step()
        loss=valid(net,va)
        score=float(np.mean(loss))
        curve.append(dict(epoch=epoch,valid=loss,mean=score))
        if score<best:
            picked=epoch
            best=score
            values={k:v.detach().cpu().numpy().copy() for k,v in net.named_parameters() if k in keys}
        if epoch in [1,3,6,12,plan['epochs_a']]:print(seed,epoch,np.round(loss,4),round(time.monotonic()-begin,2),'sec',flush=True)
    save(path/'memory.npz',values)
    write(path/'memory.json',dict(epoch=picked,curve=curve,seconds=time.monotonic()-begin,
        weights=sha(path/'memory.npz'),peak_bytes=torch.cuda.max_memory_allocated()))
    print('encoded',seed,picked,torch.cuda.max_memory_allocated(),flush=True)
if __name__=='__main__':train(int(sys.argv[1]))
