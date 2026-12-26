"""Local, numeric-only V4E. All checkpoint loading stays inside core43/."""
from pathlib import Path
import hashlib, json, sys
import numpy as np
HERE = Path(__file__).resolve().parent
CORE = HERE / 'core43'
sys.path.insert(0, str(CORE))
from runtime import Life, reload, device, sensor, temporal, reliability, CAP, torch
from base import ok, read, write, save, load, sha
PLAN = read(HERE / 'protocol.json')
BLOCK, UNIT, SEEDS = PLAN['exposure_block'], PLAN['unit'], PLAN['seeds']
RUNS = HERE / 'runs'

def core(seed, cuda=False):
    ok(seed in SEEDS, 'unrecognized V4D.3 seed')
    model, cfg = reload(seed, device(seed, cuda))
    model.requires_grad_(False)
    ok(cfg['seed'] == seed and sum(p.numel() for p in model.parameters()) == 40189964,
       'backbone does not match experiment')
    return model, cfg

def digest(*arrays):
    h = hashlib.sha256()
    for a in arrays:
        a = np.ascontiguousarray(a)
        h.update(str((a.shape, a.dtype.str)).encode())
        h.update(a.tobytes())
    return h.hexdigest()

def check_data(x, shape, limit=1):
    x = np.asarray(x, dtype=np.float32)
    ok(x.shape == shape and np.isfinite(x).all() and np.max(np.abs(x), initial=0) <= limit,
       'invalid numeric observation')
    return x

def state_arrays(model):
    return {k:v.detach().cpu().numpy().copy() for k,v in model.state_dict().items()}

def set_arrays(model, arrays):
    ref = model.state_dict()
    ok(set(arrays) == set(ref), 'head keys')
    for k,v in arrays.items():
        ok(v.shape == tuple(ref[k].shape) and v.dtype == np.float32 and np.isfinite(v).all(),
           'bad head weight '+k)
    model.load_state_dict({k:torch.from_numpy(v) for k,v in arrays.items()})
    return model

def source_map(files):
    return {k:sha(HERE / k) for k in files}

def check_files(mapping):
    for k,v in mapping.items():
        ok(sha(HERE / k) == v, 'file changed: '+k)
