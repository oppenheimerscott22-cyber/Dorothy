"""Small standalone CPU loader: a single FP32 checkpoint, read one matrix at a time.
This module does not open chat histories, bot modules, training samples or sockets.
"""
from pathlib import Path
import sys,time,zipfile,ctypes,os,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from phys import HOME,Forecast,read,load,sha,torch,np,ok,set_arrays
from experts import V43
from memory import Consolidator
from v4e import Individual
from pathways import Mixer
from session import Local

class Inference:
    def __init__(self,meta):
        self.seed=meta['seed']
        self.cfg={'units':meta['units']}
        self.dev=torch.device('cpu')
        self.net=V43().eval()
        self.net.set_geometry(load(HOME/'geometry.npz'))
        self.head=set_arrays(Consolidator(),load(HOME/'head.npz')).eval().requires_grad_(False)
    def new(self):
        return Individual(self)

@torch.no_grad()
def open_model():
    torch.set_num_threads(3)
    meta=read(HOME/'inference.json')
    for f,digest in meta['files'].items():
        ok(f in ('full.npz','head.npz','geometry.npz','mix.npz','case.json') and
           sha(HOME/f)==digest, 'wrong numerical file: '+f)
    expected={'full.npz','head.npz','geometry.npz','mix.npz'}
    if meta.get('purpose')!='desktop':expected.add('case.json')
    ok(set(meta['files'])==expected and meta['weights']==meta['files']['full.npz'],'model metadata')
    bundle=Inference(meta)
    net=Forecast(bundle.net)
    path=HOME/'full.npz'
    ref=net.state_dict()
    with zipfile.ZipFile(path) as z:
        ok(sorted(z.namelist())==sorted(k+'.npy' for k in ref) and
           all(i.compress_type==zipfile.ZIP_STORED for i in z.infolist())
           and path.stat().st_size<180_000_000,'unsupported weights')
    with np.load(path,allow_pickle=False) as z:
        for k,param in ref.items():
            v=z[k]
            ok(v.shape==tuple(param.shape) and v.dtype==np.float32 and np.isfinite(v).all(),k)
            param.copy_(torch.from_numpy(v))
            del v
    net.eval().requires_grad_(False)
    mixer=set_arrays(Mixer(),load(HOME/'mix.npz')).eval().requires_grad_(False)
    return Local(net,bundle,meta,mixer)

def peak():
    if os.name!='nt': return None
    class Info(ctypes.Structure):
        _fields_=[('size',ctypes.c_uint32),('faults',ctypes.c_uint32),
                  ('peak',ctypes.c_size_t),('other',ctypes.c_size_t*7)]
    p=Info()
    p.size=ctypes.sizeof(p)
    handle=ctypes.c_void_p(ctypes.windll.kernel32.GetCurrentProcess())
    if ctypes.windll.psapi.GetProcessMemoryInfo(handle,ctypes.byref(p),p.size):
        return round(p.peak/2**20,2)

def demo():
    start=time.perf_counter()
    model=open_model()
    init=time.perf_counter()-start
    trial=read(HOME/'case.json')
    actor=model.new()
    elapsed=[]
    gaps=[]
    print('Dorothy V4G | CPU 数值回放 | 无账号操作')
    print('编号    预计精力变化   预计负荷变化     选项0概率    实际选择   已巩固块数')
    with tempfile.TemporaryDirectory(prefix='dorothy-offline-') as tmp:
        for j,row in enumerate(trial,1):
            t=time.perf_counter()
            ticket,info=actor.begin(j,row['cue'],row['body'],uniform=row['u'])
            elapsed.append((time.perf_counter()-t)*1000)
            # Never pretend an unchosen action produced the logged consequence.
            ok(info['chosen']==row['chosen'],'action mismatch at '+str(j))
            gaps.append(abs(info['prob'][0]-row['p0']))
            gaps.append(np.max(np.abs(np.asarray(info['expected'])-row['expected'])))
            if j<=3 or j%8==0:
                print(f"{j:4d} {info['expected'][0]:+13.6f} {info['expected'][1]:+14.6f} "
                      f"{info['prob'][0]:12.3%} {info['chosen']:9d} {info['retained']:11d}")
            actor.settle(ticket,row['post'])
            if j%4==0:
                actor.rest()
                if j==24:
                    p=Path(tmp)/'state.npz'
                    sig=actor.save(p)
                    actor=model.new().resume(p,sig)
                    ok(actor.asleep,'lost sleep lock')
                actor.wake()
    ok(len(trial)==48 and max(gaps)<5.e-5,'numeric drift')
    print('核对通过：共',len(trial),'次，最大误差',float(max(gaps)),
          '；启动读入秒',round(init,2),'决策中位与 P95 毫秒',np.round(np.percentile(elapsed,[50,95]),2),
          '进程工作集峰值 MiB',peak())

if __name__=='__main__':demo()
