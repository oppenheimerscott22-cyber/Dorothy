"""Transfer D.2 mechanisms to the 40,189,964 parameter checkpoint, not a sidecar.
Pretrained D.1/D.2 miniature weights are NOT used to answer queries.
"""
import sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from base import *
from encode import collect,batches

class V43(Brain):
    # Normalize before interpolation. The exact learned body and rehearsal
    # heads are applied to the reaction, so the expert counterfactual is linear.
    def predict(self,h,mode,offset=None,audit=False):
        w,addr=self.gate(h,mode,offset)
        mix=torch.zeros_like(h)
        choices=None
        if audit:
            full=torch.stack([self.norm(h+m(h)) for m in self.experts],1)
            choices=self.body(full)
            mix=(full*w[:,:,None]).sum(1)
        else:
            for i,module in enumerate(self.experts):
                rows=torch.where(w[:,i]>0)[0]
                if len(rows):
                    z=self.norm(h[rows]+module(h[rows]))
                    mix.index_add_(0,rows,z*w[rows,i,None])
        return Out(self.body(mix),self.probe(mix),mix,w,choices,addr)
    def recombine(self,h,full,w):
        return self.body((self.norm(h[:,None]+full)*w[:,:,None]).sum(1))

def block(path):
    start=read(path/'start.json')
    for k,v in start['files'].items():ok(sha(ROOT/k)==v,'source differs '+k)
    result=read(path/'memory.json')
    ok(sha(path/'memory.npz')==result['weights'],'memory drift')
    return start
def reload(seed,dev):
    p=ROOT/'runs'/str(seed)
    cfg=block(p)
    final=read(p/'fit.json')
    ok(sha(ROOT/'experts.py')==final['code'] and sha(p/'geometry.npz')==final['geometry'],'source or geometry drift')
    net=V43().restore(p/'model.npz',final['weights']).to(dev)
    net.set_geometry(load(p/'geometry.npz'))
    return net.eval(),cfg

@torch.no_grad()
def feature_table(net,ds,mode,sparse,g=None):
    v=ds[mode]
    result=[]
    for ix in batches(v):
        h=collect(net,v,mode,ix)
        y,a=v.target[ix],v.memory[ix]
        if mode==0:
            if sparse:
                # Random training positions, no phase or transition annotation.
                t=torch.randint(0,h.size(1),(len(ix),12),generator=g,device=h.device)
                b=torch.arange(len(ix),device=h.device)[:,None]
                h,y,a=[z[b,t] for z in (h,y,a)]
            else:
                h,y,a=[z[:,::4] for z in (h,y,a)]
            h,y,a=[z.flatten(0,1) for z in (h,y,a)]
        result.append((h,y,a))
    return tuple(torch.cat(v) for v in zip(*result))
@torch.no_grad()
def geometry(net,train,g):
    means=[];axes=[];rows=[]
    for h,y,r in train:
        m=h.mean(0)
        eig,V=torch.linalg.eigh((h-m).T@(h-m)/len(h))
        pc=V[:,-3:]/eig[-3:].clamp_min(.0000001).sqrt()
        means.append(m)
        axes.append(pc)
        q=(h-m)@pc
        rows.append(q[torch.randint(0,len(h),(2048,),device=h.device,generator=g)])
    basis=torch.linalg.qr(net.router.weight.T[:,:3],mode='reduced').Q.T
    geo=dict(means=torch.stack(means),axes=torch.stack(axes),basis=basis)
    net.set_geometry(geo)
    x=torch.cat(rows)
    centers=x[torch.randperm(len(x),generator=g,device=x.device)[:8]]
    for _ in range(32):
        resp=(-(x[:,None]-centers).square().sum(-1)/.48).softmax(1)
        centers=resp.T@x/resp.sum(0).clamp_min(1.e-6)[:,None]
    return {k:v.cpu().numpy() for k,v in geo.items()},centers
@torch.no_grad()
def set_centers(net,centers):
    net.router.weight.copy_((2./.48)*centers@net.basis)
    net.router.bias.copy_(-centers.square().sum(1)/.48)
@torch.no_grad()
def validate(net,table):
    net.eval()
    result=[]
    for i,(h,y,m) in enumerate(table):
        out=net.predict(h,i)
        result.append(dict(loss=float(taskloss(out,y,m)),mse=float(F.mse_loss(out.forecast,y)),
            calls=(out.w>0).sum(0).tolist(),top1=out.w.argmax(1).bincount(minlength=8).tolist()))
    return result
def fit(seed):
    dev=device(seed)
    ok(dev.type=='cuda','GPU requested')
    plan=read(ROOT/'protocol.json')
    path=ROOT/'runs'/str(seed)
    cfg=block(path)
    ok(not (path/'geometry.npz').exists(),'training already launched')
    g=torch.Generator(device=dev).manual_seed(seed+100)
    begin=time.monotonic()
    net=V43().restore()
    mem=load(path/'memory.npz')
    missing,bad=net.load_state_dict({k:torch.from_numpy(v) for k,v in mem.items()},strict=False)
    ok(not bad and all(k.startswith(('experts.','router.')) for k in missing),'missing trunk')
    net.to(dev).eval()
    for k,p in net.named_parameters():p.requires_grad_(k.startswith('experts.'))
    tr=data('train',dev,cfg['units'])
    va=data('valid',dev,cfg['units'])
    train=[feature_table(net,tr,i,True,g) for i in range(3)]
    vtable=[feature_table(net,va,i,False) for i in range(3)]
    arr,centers=geometry(net,train,g)
    save(path/'geometry.npz',arr)
    set_centers(net,centers)
    optimizer=torch.optim.AdamW(net.experts.parameters(),lr=plan['lr_b'],weight_decay=.005,foreach=False)
    curve=[];best=float('inf')
    # Initial responsibilities come from proximity. Subsequent credit is
    # apportioned by the difference to the actually measured outcome.
    for epoch in range(1,plan['epochs_b']+1):
        net.train()
        summed=torch.zeros_like(centers)
        mass=torch.zeros(8,device=dev)
        for j in range(12):
            optimizer.zero_grad(set_to_none=True)
            loss=0.
            for mode,(h,y,a) in enumerate(train):
                ix=torch.randint(len(h),(128,),generator=g,device=dev)
                x,tgt,m=h[ix],y[ix],a[ix]
                o=net.predict(x,mode,audit=True)
                errors=(o.choices-tgt[:,None]).square().mean(2)
                with torch.no_grad():
                    dist=(o.addr[:,None]-centers).square().sum(-1)
                    resp=(-dist/.48-(errors+.035).log()).softmax(1)
                    summed+=resp.T@o.addr
                    mass+=resp.sum(0)
                loss=loss+taskloss(o,tgt,m)+.65*(resp*errors).sum(1).mean()
            loss.backward()
            nn.utils.clip_grad_norm_(net.experts.parameters(),.7,error_if_nonfinite=True)
            optimizer.step()
        with torch.no_grad():
            ok(float(mass.min())>0.,'empty training expert')
            centers=centers.lerp(summed/mass[:,None],.35)
            set_centers(net,centers)
        report=validate(net,vtable)
        score=float(np.mean([r['loss'] for r in report]))
        curve.append(dict(epoch=epoch,valid=report,mean=score,mass=mass.tolist()))
        if score<best:
            best=score
            picked=epoch
            chosen={k:v.detach().cpu().numpy().copy() for k,v in net.state_dict().items()}
        if epoch in (1,3,6,10):print('specialists',seed,epoch,np.round([z['mse'] for z in report],5),round(time.monotonic()-begin,1),flush=True)
    save(path/'model.npz',chosen)
    with np.load(PRE,allow_pickle=False) as old:
        changed={k:int(np.count_nonzero(old[k]!=w)) for k,w in chosen.items()}
    ok(len(changed)==len(net.state_dict()) and all(v>0 for v in changed.values()),'parameter tensor disconnected')
    write(path/'fit.json',dict(epoch=picked,curve=curve,score=best,
        weights=sha(path/'model.npz'),geometry=sha(path/'geometry.npz'),
        changed_entries=changed,seconds=time.monotonic()-begin,
        code=sha(Path(__file__)),peak_bytes=torch.cuda.max_memory_allocated()))
    print('done',seed,picked,sum(changed.values()),flush=True)
if __name__=='__main__':
    for s in map(int,sys.argv[1:]):fit(s)
