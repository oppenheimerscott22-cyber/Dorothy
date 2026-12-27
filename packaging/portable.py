"""Build and verify an isolated Windows x64 distribution. Never copy installed profiles."""
import hashlib, json, os, shutil, subprocess, sys, tempfile, urllib.request, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
APP = ROOT/'Dorothy'
CACHE = ROOT/'.portable-cache'
VERSION = '1.4.2'
DOTNET = '10.0.11'
NAME = f'Dorothy-{VERSION}-windows-x64'
OUT = ROOT/'dist'
PY_SHA = 'd297e5ff019966817ad8502465176139f2d3d840fa4ed84b13bed399a6ab1f15'

def require(cond, message):
    if not cond:
        raise RuntimeError(message)

def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def run(*args, **kwargs):
    return subprocess.run(args,check=True,timeout=1200,**kwargs)

def build_shell():
    # Preserve the signed-off 1.4.0 source baseline. Only change interpreter
    # selection in the portable build; never fall back to an installed Python.
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        src = Path(tmp)/'src'
        shutil.copytree(APP/'src',src,ignore=shutil.ignore_patterns('obj','bin','.vs','*.user'))
        cs = src/'Engine.cs'
        code = cs.read_text('utf8')
        start = code.index('        var py=Environment.GetEnvironmentVariable("DOROTHY_PYTHON");')
        end = code.index('        string scratch=',start)
        code = code[:start]+'''        var py=Path.Combine(working,"runtime","python.exe");
        if(!File.Exists(py)) throw new IOException("运行库缺失，请完整解压 ZIP。");
        bool direct=true;
'''+code[end:]
        cs.write_text(code,'utf8')
        sys.path.insert(0,str(HERE))
        from shell import wire
        wire(src)
        run('dotnet','publish',src/'Dorothy.csproj','-r','win-x64','-c','Release','--self-contained','true',
            '-p:RuntimeFrameworkVersion='+DOTNET,'-p:Version='+VERSION,'-p:PublishSingleFile=true',
            '-p:IncludeNativeLibrariesForSelfExtract=true','-p:EnableCompressionInSingleFile=true',
            '-p:NuGetAudit=false','-o',CACHE/'dotnet','-m:1','--configfile',APP/'NuGet.Config',
            '--source','https://api.nuget.org/v3/index.json')

def assemble(folder):
    require(sha(APP/'model/V4F/full.npz')=='7d367c579132aaaa3697384b0767d0a80dc9997e8e67025e51431bfb186c42de','git lfs pull required')
    folder.mkdir()
    for line in (APP/'SHA256SUMS').read_text('utf8').splitlines():
        digest,rel=line.split('  ',1)
        if rel.startswith(('engine/','model/')):
            p=APP/rel
            require(p.resolve()==p and p.is_relative_to(APP) and sha(p)==digest,rel)
            (folder/rel).parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(p,folder/rel)
    shutil.copyfile(CACHE/'dotnet/Dorothy.exe',folder/'Dorothy.exe')
    shutil.copyfile(HERE/'updater.py',folder/'updater.py')
    (folder/'version.txt').write_text('v'+VERSION,'ascii')
    for p in [ROOT/'LICENSE',ROOT/'NOTICE.md',HERE/'使用说明.txt']:
        shutil.copyfile(p,folder/p.name)
    nuget=Path(os.environ.get('NUGET_PACKAGES',Path.home()/'.nuget/packages'))
    notices=folder/'notices'
    notices.mkdir()
    for package in ['microsoft.netcore.app.runtime.win-x64','microsoft.windowsdesktop.app.runtime.win-x64']:
        for p in (nuget/package/DOTNET).iterdir():
            if p.name.lower().startswith(('license','third-party-notices')):
                shutil.copyfile(p,notices/(package+'-'+p.name))
    py=CACHE/'python.zip'
    if not py.exists():
        urllib.request.urlretrieve('https://www.python.org/ftp/python/3.14.7/python-3.14.7-embed-amd64.zip',py)
    require(sha(py)==PY_SHA,'embedded CPython checksum')
    rt=folder/'runtime'
    with zipfile.ZipFile(py) as z:
        z.extractall(rt)
    (rt/'python314._pth').write_text('python314.zip\n.\npackages\n','ascii')
    wheels=CACHE/'wheels'
    entries=[line.split('  ',1) for line in (HERE/'wheels.sha256').read_text('ascii').splitlines()]
    if not all((wheels/k).exists() for _,k in entries):
        run(sys.executable,'-m','pip','download','--only-binary=:all:','--no-cache-dir','-d',wheels,'-r',HERE/'runtime.txt','--index-url','https://pypi.org/simple')
    for h,name in entries:
        p=wheels/name
        require(sha(p)==h,name)
        with zipfile.ZipFile(p) as z:
            for k in z.namelist():
                if k.startswith('torch/include/') or k.endswith('.lib') or '.data/data/share/' in k:
                    continue
                require('..' not in Path(k).parts and not Path(k).is_absolute(),k)
                z.extract(k,rt/'packages')
    # App-local Visual C++ redistributables, not the machine's System32.
    crt=[p for base in ('ProgramFiles','ProgramFiles(x86)') for p in
         Path(os.environ[base]).glob('Microsoft Visual Studio/*/*/VC/Redist/MSVC/*/x64/Microsoft.VC*.CRT')
         if (p/'msvcp140.dll').is_file()]
    require(crt,'Visual Studio x64 CRT redistributables missing')
    chosen=max(crt,key=lambda p:tuple(int(x) for x in p.parents[1].name.split('.')))
    for p in chosen.glob('*.dll'):
        shutil.copyfile(p,rt/p.name)
    require(not (folder/'local').exists(),'private profile')
    print('Assembled',folder,flush=True)

def test(folder,ui,*,min_checks=149):
    with tempfile.TemporaryDirectory(prefix='Dorothy-check-') as tmp:
        env={**os.environ,'DOROTHY_PYTHON':str(Path(tmp)/'missing.exe'),
             'PATH':os.environ['SystemRoot']+r'\System32','DOTNET_ROOT':tmp,
             'DOTNET_BUNDLE_EXTRACT_BASE_DIR':str(Path(tmp)/'bundle'),'DOTNET_MULTILEVEL_LOOKUP':'0'}
        env.pop('PYTHONHOME',None)
        env.pop('PYTHONPATH',None)
        r=run(folder/'runtime/python.exe','-I','-B','-X','utf8',folder/'engine/ipc.py','--data',Path(tmp)/'test',
              input=b'{"op":"hello"}\n',stdout=subprocess.PIPE,cwd=folder,env=env)
        row=json.loads(r.stdout)
        require(row.get('ok'),str(row)[:260])
        s=row['state']
        require(s['turns']==0 and not s['cloud'] and s['parameters']==40202627,'nonblank model')
        print('Offline IPC OK',s['parameters'],flush=True)
        if ui:
            path=Path(tmp)/'qa'
            try:
                run(folder/'Dorothy.exe','--verify-ui',path,env=env,cwd=folder,creationflags=subprocess.CREATE_NO_WINDOW)
            except subprocess.CalledProcessError:
                if (path/'ui.error').exists():
                    print((path/'ui.error').read_text('utf8')[-1400:])
                raise
            report=json.loads((path/'ui.json').read_text('utf-8-sig'))
            require(report['ok'] and report['passed']>=min_checks,'UI test')
            print('Desktop checks',report['passed'],flush=True)
        require(not (folder/'local').exists(),'test profile leaked')

def package():
    CACHE.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    build_shell()
    archive=OUT/(NAME+'.zip')
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        folder=Path(tmp)/'Dorothy'
        assemble(folder)
        test(folder,False)
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
            for p in sorted(folder.rglob('*')):
                if p.is_file():
                    require(p.resolve()==p and p.suffix not in ('.db','.dory','.log','.pyc'),'unexpected data')
                    z.write(p,'Dorothy/'+p.relative_to(folder).as_posix())
    with tempfile.TemporaryDirectory(prefix='Dorothy 解压 ',dir=CACHE) as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        test(Path(tmp)/'Dorothy',True)
        run(sys.executable,'-I','-B','-X','utf8',HERE/'check_migration.py',Path(tmp)/'Dorothy',archive,'v1.4.1')
    checksum=sha(archive)+'  '+archive.name
    archive.with_suffix('.zip.sha256').write_text(checksum+'\n','ascii')
    print('Verified',checksum,archive.stat().st_size,flush=True)

if __name__=='__main__':
    require(sys.version_info[:2]==(3,14) and os.name=='nt' and sys.maxsize>2**32,'Windows x64, CPython 3.14')
    package()
