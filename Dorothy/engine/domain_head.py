"""Residual calibration of the two measured body changes, never labels, words,
rewards or policy logits. Lives after the real personal update and before the
motor read. Applying it does not affect the separate long-horizon read.
"""
import math,hashlib,json
from pathlib import Path
import torch,numpy as np
from torch import nn
WIDTH=37

def design(a,paths,context,credit,mu,var):
    row=torch.cat([a,paths.flatten(-2),context,credit,mu,var.log1p()],-1)
    if row.shape[-1]!=WIDTH:raise ValueError('wrong number of local inputs')
    return row

class Refinement(nn.Module):
    def __init__(self):
        super().__init__()
        self.net=nn.Sequential(nn.Linear(WIDTH,48),nn.SiLU(),nn.Linear(48,24),nn.SiLU(),nn.Linear(24,4))
        self.register_buffer('center',torch.zeros(WIDTH))
        self.register_buffer('scale',torch.ones(WIDTH))
        self.register_buffer('blend',torch.ones(1))
        self.register_buffer('cal',torch.ones(2))
        nn.init.zeros_(self.net[-1].weight)
        nn.init.zeros_(self.net[-1].bias)
    def forward(self,rows,prior):
        u=((rows-self.center)/self.scale).clamp(-5.,5.)
        # Two independent, learned retentions can discount the prior locally
        # without requiring a second network to reproduce its entire scale.
        correction,conserve=self.net(u).chunk(2,-1)
        padded=prior*torch.sigmoid(conserve+2.)
        return prior+self.blend*(padded+correction-prior)

def array_state(m):
    return {k:v.detach().cpu().contiguous().numpy().copy() for k,v in m.state_dict().items()}

def from_arrays(arr):
    head=Refinement()
    ref=head.state_dict()
    if set(ref)!=set(arr):raise ValueError('incomplete calibration')
    for k,v in ref.items():
        got=arr[k]
        if got.dtype!=np.float32 or got.shape!=v.shape or not np.isfinite(got).all():
            raise ValueError('unexpected tensor type or shape')
    head.load_state_dict({k:torch.from_numpy(v) for k,v in arr.items()},strict=True)
    if not (torch.all(head.scale>0) and 0.<float(head.blend.item())<=1. and torch.all(head.cal>0)):
        raise ValueError('invalid normalization')
    return head.eval().requires_grad_(False)

def read_weights(path,expected):
    path=Path(path)
    raw=path.read_bytes()
    if len(raw)>100000 or hashlib.sha256(raw).hexdigest()!=expected:raise ValueError('calibration digest')
    import io
    with np.load(io.BytesIO(raw),allow_pickle=False) as z:
        return from_arrays({k:z[k] for k in z.files})

class Calibrated(nn.Module):
    def __init__(self,parent,head):
        super().__init__()
        self.parent=parent
        self.head=head
    def forward(self,a,paths,context,credit):
        mean,var,mixture=self.parent(a,paths,context,credit)
        x=design(a,paths,context,credit,mean,var)
        corrected=self.head(x,mean)
        updated=var*self.head.cal
        if not (torch.isfinite(corrected).all() and torch.isfinite(updated).all()
                and (updated>0).all()):raise ValueError('invalid correction')
        return corrected,updated,mixture

def attach(person,head):
    if person.session.shared.mixer is not person.gate or not person.gate.apply_update:
        raise ValueError('calibration needs one active personal update')
    person.session.shared.mixer=Calibrated(person.gate,head)
    return person
