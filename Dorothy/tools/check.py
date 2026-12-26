"""Verify this offline distribution and load fresh CPU tensors.
No personal directories or credentials are opened.
"""
import hashlib, os, platform, re, sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def require(ok,message):
    if not ok:raise ValueError(message)

def verify():
    found=set()
    for line in (ROOT/'SHA256SUMS').read_text('utf8').splitlines():
        digest,relative=line.split('  ',1)
        require(re.fullmatch('[a-f0-9]{64}',digest),'invalid manifest')
        path=Path(relative)
        require(relative not in found and path.as_posix()==relative and
                not path.is_absolute() and '..' not in path.parts and path.parts[0] in
                ('engine','model','release','tests','src','evidence','tools','docs',
                 'README.md','NuGet.Config','创建桌面入口.ps1','检查环境.ps1'),'unexpected manifest entry')
        found.add(relative)
        target=(ROOT/path).resolve(strict=True)
        require(target.is_relative_to(ROOT) and target==ROOT/path,'outside project')
        with target.open('rb') as stream:
            require(hashlib.file_digest(stream,'sha256').hexdigest()==digest,'file mismatch: '+relative)
    for folder,exts in [('engine',{'.py','.npz'}),('release',{'.exe','.dll','.json'}),
                        ('model',{'.py','.npz','.json'}),('tests',{'.py'})]:
        for p in (ROOT/folder).rglob('*'):
            if p.suffix not in exts or not p.is_file():continue
            rel=p.relative_to(ROOT).as_posix()
            if rel in ('tests/select_model.py','tests/dual_calibration.py'):continue
            require(rel in found,'unlisted file: '+rel)
    for f in ['engine/ipc.py','model/SHA256SUMS','model/V4F/full.npz','engine/residual.npz',
              'release/Dorothy.dll','release/Dorothy.exe','tools/check.py','tests/run_all.py']:
        require(f in found,'incomplete manifest: '+f)
    return len(found)

def main():
    print('Windows / Offline check',flush=True)
    require(os.name=='nt' and sys.maxsize>2**32,'Windows x64 required')
    require(sys.version_info[:2]==(3,14),'CPython 3.14 x64 expected')
    require(sys.flags.isolated and sys.dont_write_bytecode,'run with -I -B')
    print('Python',platform.python_version(),flush=True)
    count=verify()
    print('SHA-256 OK:',count,'files',flush=True)
    folder=Path(os.environ.get('ProgramW6432',os.environ['ProgramFiles']))/'dotnet'/'shared'/'Microsoft.WindowsDesktop.App'
    runtimes=sorted((x.name for x in folder.glob('10.0.*') if (x/'PresentationFramework.dll').is_file()
                     and re.fullmatch(r'10\.0\.\d+',x.name)),key=lambda x:int(x.split('.')[-1]))
    require(runtimes,'Install Microsoft Windows Desktop Runtime 10 x64')
    print('WindowsDesktop',runtimes[-1],flush=True)
    os.environ.update(OMP_NUM_THREADS='3',OPENBLAS_NUM_THREADS='2')
    sys.path.insert(0,str(ROOT/'engine'))
    import ipc
    meta=ipc.model_assets()
    from local_cpu import open_model,torch
    import numpy as np
    from storage import individual
    from providers import CATALOG
    print('PyTorch',torch.__version__,'/ NumPy',np.__version__,flush=True)
    net=open_model()
    fresh=individual(net,active=meta['personal'])
    require(len(CATALOG)==17 and net.bundle.seed==7321 and fresh.parameters==40202627
            and fresh.refinement==3100 and net.bundle.dev.type=='cpu' and fresh.adapter.count==0,
            'Unexpected production model or initial state')
    print('CPU ready / seed',net.bundle.seed,'/ parameters',fresh.parameters,'/ providers',len(CATALOG))
    print('OK. No user profile opened. No network requests.')

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print('FAIL:',type(exc).__name__,str(exc),file=sys.stderr)
        raise SystemExit(1)
