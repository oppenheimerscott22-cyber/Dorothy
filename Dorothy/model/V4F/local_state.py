"""A single explicit, numeric-only archive for a V4G simulation.
No clocks, account data, prompts, pickle or implicit state directory.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib,sys,zipfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from phys import np,torch,ok,sha,save,load,HOME,V4E
from session import observation,body_post

SCHEMA = {'binding':((32,),np.uint8),'status':((6,),np.int64),'fast':((2,1,512),np.float32),
          'credit':((5,),np.float32),'before':((12,),np.float32),'post':((2,),np.float32),
          'options':((5,2),np.float32),'seen':((2,2),np.int8)}
TAGS=['0','1']

def bind(s):
    h = hashlib.sha256(b'V4G lifetime 1')
    h.update(s.shared.cfg['weights'].encode())
    h.update(str(s.shared.bundle.seed).encode())
    for f in (HOME/'session.py',HOME/'local_state.py',HOME/'plan.json',HOME/'pathways.py',
              V4E/'v4e.py',V4E/'memory.py',V4E/'motor.py'):
        h.update(sha(f).encode())
    for layer in (s.shared.mixer,s.shared.bundle.head,s.shared.model.gate,s.shared.model.readout):
        for v in layer.state_dict().values():
            h.update(v.detach().cpu().numpy().tobytes())
    return np.frombuffer(h.digest(),dtype=np.uint8)

def validate(a,s):
    ok(set(a)==set(SCHEMA)|{'memory'},'invalid fields')
    for k,(shape,dtype) in SCHEMA.items():
        x=a[k]
        ok(x.shape==shape and x.dtype==dtype and np.isfinite(x).all(), 'bad field '+k)
    ok(a['memory'].ndim==1 and a['memory'].dtype==np.uint8,'invalid inner values')
    ok(np.array_equal(a['binding'],bind(s)), 'different checkpoint or code')
    serial,rest,masked,has,waiting,cue = map(int,a['status'])
    ok(-1<=serial<2**48 and all(i in (0,1) for i in (rest,masked,has,waiting,cue))
       and masked==int(s.mask_slow) and has==(serial>=0) and waiting<=has,'invalid status')
    ok((np.abs(a['fast'])<=1.001).all() and (a['credit']>=0.).all() and (a['credit']<1.e5).all()
       and (np.abs(a['options'])<1.e5).all(),'state outside domain')
    ok(((a['seen']==0)|(a['seen']==1)).all() and a['seen'].any()==bool(len(a['memory'])),
       'invalid memory map')
    if not has:
        ok(not (a['seen'].any() or a['fast'].any() or a['credit'].any()),'inconsistent blank state')
    if waiting:
        observation(a['before'])
        body_post(a['post'])
        ok(a['seen'][1].any(),'unattributed delivery')
    else:
        ok(not (a['before'].any() or a['post'].any() or a['options'].any() or cue),'unexpected pending data')

def store(s,path):
    ok(s.pending is None,'unresolved action')
    groups = (s.life._slow,s.life._motor)
    seen = np.asarray([[k in g for k in TAGS] for g in groups],np.int8)
    empty = b''
    if seen.any():
        with TemporaryDirectory(prefix='v4g-',dir=path.parent) as tmp:
            p=Path(tmp)/'lifetime.npz'
            s.life.save(p,sorted(groups[0]),sorted(groups[1]))
            empty = p.read_bytes()
    cue,b,q,z = s.last if s.last is not None else (0,np.zeros(12,'f'),np.zeros(2,'f'),np.zeros((5,2),'f'))
    a = dict(binding=bind(s),status=np.array([s.serial,s.asleep,s.mask_slow,s.state is not None,
                 s.last is not None,cue],np.int64),credit=s.credit,
             fast=np.zeros((2,1,512),'f') if s.state is None else s.state.cpu().numpy(),
             before=b,post=q,options=z,seen=seen,memory=np.frombuffer(empty,dtype=np.uint8))
    validate(a,s)
    save(path,a)
    return sha(path)

def resume(s,path,digest):
    ok(s.pending is None and s.serial<0 and s.state is None and not s.asleep and
       not (s.life._fast.known or s.life._motor),'fresh session only')
    ok(path.is_file() and not path.is_symlink() and path.stat().st_size<4*1024*1024 and
       sha(path)==digest,'archive or SHA-256 mismatch')
    with zipfile.ZipFile(path) as z:
        ok(sorted(z.namelist())==sorted(k+'.npy' for k in [*SCHEMA,'memory'])
           and all(i.compress_type==zipfile.ZIP_STORED for i in z.infolist()),'unsupported archive')
    a=load(path)
    validate(a,s)
    fresh = s.shared.bundle.new()
    if len(a['memory']):
        keys = [[k for i,k in enumerate(TAGS) if row[i]] for row in a['seen']]
        with TemporaryDirectory(prefix='v4g-') as tmp:
            p=Path(tmp)/'lifetime.npz'
            p.write_bytes(a['memory'].tobytes())
            fresh.resume(p,*keys,sha(p))
    serial,rest,masked,has,waiting,cue = map(int,a['status'])
    h=torch.tensor(a['fast'],device=s.shared.bundle.dev) if has else None
    last=(cue,a['before'],a['post'],a['options']) if waiting else None
    s.life,s.state,s.last,s.credit,s.serial,s.asleep = fresh,h,last,a['credit'],serial,bool(rest)
