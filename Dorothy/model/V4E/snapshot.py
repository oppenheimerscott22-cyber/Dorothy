"""Explicit numerical checkpoint. No pickle, cue strings, action names or RNG secrets.
A caller retains the ordered anonymous keys and the digest outside this artifact.
"""
import hashlib, json, sys, zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from common import BLOCK, CAP, torch, np, ok, save, load, sha, HERE, state_arrays
from v4e import MAX_KEYS, key
from memory import BANKS
from motor import MAX_VISITS, LIMIT

def labels(cues,actions):
    for a in (cues,actions):
        ok(isinstance(a,(list,tuple)) and len(a)<=MAX_KEYS and len(set(map(key,a)))==len(a),
           'provide ordered unique cues and actions')
    ok(len(cues)+len(actions)>0,'no memories')

def binding(life,cues,actions):
    h = hashlib.sha256()
    h.update(b'Dorothy.V4E.snapshot.1')
    h.update(life._fast._binding(cues).tobytes())
    h.update(json.dumps(list(actions)).encode())
    for name,v in state_arrays(life.bundle.head).items():
        h.update(name.encode())
        h.update(v.tobytes())
    for name in ['protocol.json','v4e.py','snapshot.py','motor.py','memory.py','core43/runtime.py']:
        h.update(sha(HERE/name).encode())
    return np.frombuffer(h.digest(),dtype=np.uint8)

def schema(n,k,a=None,p=None):
    return dict(binding=((32,),np.uint8),exposures=((n,),np.int64),hidden=((2,n,512),np.float32),
                addresses=((a,3),np.float32),credit=((a,8),np.float32),
                blocks=((n,),np.int64),bank=((n,BANKS,4),np.float32),partial=((p,2),np.float32),
                attempts=((k,),np.int64),effects=((k,LIMIT,2),np.float64))

def store(life,path,cues,actions):
    life._idle()
    labels(cues,actions)
    ok(set(cues)==set(life._fast.known)==set(life._slow) and set(actions)==set(life._motor),
       'provide all contexts and all actions')
    f = [life._fast.known[c] for c in cues]
    m = [life._slow[c] for c in cues]
    b = [life._motor[c] for c in actions]
    def cat(values,idx,shape,axis=0):
        return (torch.cat([r[idx] for r in values],axis).detach().cpu().numpy()
                if values else np.empty(shape,'f'))
    a = dict(binding=binding(life,cues,actions),
             exposures=np.array([r[0] for r in f],np.int64),
             hidden=cat(f,1,(2,0,512),1),addresses=cat(f,2,(0,3)),credit=cat(f,3,(0,8)),
             blocks=np.array([r[0] for r in m],np.int64),bank=cat(m,1,(0,4)).reshape(len(m),BANKS,4),
             partial=cat(m,2,(0,2)), attempts=np.array([r[0] for r in b],np.int64),
             effects=np.asarray([r[1] for r in b],np.float64).reshape(len(b),LIMIT,2))
    validate(a,len(cues),len(actions))
    save(path,a)   # exclusive create; caller cannot overwrite an older life
    return sha(path)

def validate(a,n,k):
    def field(name,shape,dtype):
        x = a[name]
        ok(x.dtype==dtype and x.shape==shape and np.isfinite(x).all(), 'bad snapshot field: '+name)
    field('exposures',(n,),np.int64)
    e = a['exposures']
    ok(((e>0)&(e<=MAX_VISITS)).all(), 'bad exposure counter')
    sizes = np.minimum(CAP,e-1)
    partial = e%BLOCK
    for name,(shape,dtype) in schema(n,k,int(sizes.sum()),int(partial.sum())).items():
        field(name,shape,dtype)
    b = a['blocks']
    ok(((b>=0)&(b<=e//BLOCK)).all(), 'bad consolidation count')
    ok(((a['attempts']>0)&(a['attempts']<=MAX_VISITS)).all(), 'bad action count')
    ok((np.abs(a['effects'])<=1.).all(),'bad measured outcome')
    unused = np.arange(LIMIT)[None,:]>=a['attempts'][:,None]
    ok((a['effects'][unused]==0.).all(),'unexpected unused effects')
    m = a['bank'].astype('d')
    ok((m[b==0]==0.).all() and (m[...,2:]>=0.).all() and (m[b>0,:,3]>0.).all()
       and (m[...,3]<=b[:,None]+1.e-4).all(), 'bad evidence mass')
    ok(((m[...,:2]**2).sum(-1) <= m[...,2]*m[...,3]*1.0001+1.e-5).all(),'inconsistent moments')
    ok((np.abs(a['hidden'])<1.001).all(),'invalid GRU state')
    for name in ['addresses','credit','partial','bank']:
        ok((np.abs(a[name])<=1.e6).all(),'invalid numeric range')
    return sizes,partial

def restore(life,path,cues,actions,expected):
    life._idle()
    labels(cues,actions)
    ok(not (life._slow or life._motor or life._fast.known),'restore into an empty individual')
    ok(path.is_file() and not path.is_symlink() and path.stat().st_size<=32*2**20
       and sha(path)==expected,'checkpoint mismatch')
    n,k = len(cues),len(actions)
    with zipfile.ZipFile(path) as z:
        ok(sorted(z.namelist())==sorted(s+'.npy' for s in schema(n,k)) and
           all(i.compress_type==zipfile.ZIP_STORED for i in z.infolist()), 'unsupported archive')
    a = load(path)
    sizes,partial = validate(a,n,k)
    ok(np.array_equal(a['binding'],binding(life,cues,actions)),'incompatible model or keys')
    f,m,actions_seen = {},{},{}
    def tensor(x):
        return torch.tensor(x,device=life.bundle.dev).contiguous()
    j=h=0
    for i,name in enumerate(cues):
        end = j+int(sizes[i])
        finish = h+int(partial[i])
        f[name] = (int(a['exposures'][i]),tensor(a['hidden'][:,i:i+1]),
                   tensor(a['addresses'][j:end]),tensor(a['credit'][j:end]))
        m[name] = (int(a['blocks'][i]),tensor(a['bank'][i]),tensor(a['partial'][h:finish]))
        j,h = end,finish
    for i,name in enumerate(actions):
        actions_seen[name] = int(a['attempts'][i]),a['effects'][i].copy()
    life._fast.known,life._slow,life._motor = f,m,actions_seen
