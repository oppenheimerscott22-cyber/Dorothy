"""Re-run the desktop tests on local CPU. No developer paths or saved profile needed."""
import argparse,hashlib,json,os,re,sys,subprocess,tempfile,platform,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent

def sha(p):
    with p.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def digest():
    return {f.relative_to(ROOT).as_posix():sha(f) for f in [
        ROOT/'model'/'SHA256SUMS', *sorted((ROOT/'engine').glob('*.py')),
        ROOT/'engine'/'residual.npz',*sorted(HERE.glob('test_*.py')),Path(__file__)]}

def main():
    c=argparse.ArgumentParser()
    c.add_argument('--report',type=Path,help='optional, new file only')
    a=c.parse_args()
    target=a.report
    if target and (target.suffix!='.json' or not target.parent.is_dir() or target.exists()):raise ValueError('choose a new JSON file')
    inventory=digest()
    env={k:v for k,v in os.environ.items() if k.upper() in {
        'SYSTEMROOT','WINDIR','USERPROFILE','USERDOMAIN','USERNAME','LOCALAPPDATA','APPDATA','PROGRAMDATA',
        'PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMW6432','SYSTEMDRIVE','PATH','PATHEXT','PROCESSOR_ARCHITECTURE',
        'NUMBER_OF_PROCESSORS','HOMEDRIVE','HOMEPATH','LANG','COMSPEC','PUBLIC','COMMONPROGRAMFILES','OS'}}
    out=[];start=time.monotonic()
    files=sorted(HERE.glob('test_*.py'))
    if len(files)<16:raise RuntimeError('missing desktop tests')
    with tempfile.TemporaryDirectory(prefix='dorothy-suite-') as scratch:
        env.update(OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='1',TORCH_HOME=scratch,TEMP=scratch,TMP=scratch)
        for f in files:
            # Separate module roots keep the four offline protocol doubles,
            # CPU sessions, mock clocks and lifetime registries independent.
            command=[sys.executable,'-I','-B','-X','utf8','-W','error',str(f),'-q']
            process=subprocess.run(command,env=env,cwd=ROOT,capture_output=True,text=True,encoding='utf8',timeout=500)
            trace=process.stdout+'\n'+process.stderr
            n=re.search(r'Ran (\d+) tests? in [\d.]+s',trace)
            count=int(n[1]) if n else 0
            ok=(process.returncode==0 and count>0 and trace.strip().endswith('OK')
                and 'ResourceWarning' not in trace and 'unraisable exception' not in trace.lower())
            out.append(dict(suite=f.name,tests=count,passed=ok))
            print(f.name,count,'PASS' if ok else 'FAIL',round(time.monotonic()-start,1),'s',flush=True)
            if not ok:print(trace[-2300:],flush=True)
    clean=digest()==inventory
    status=bool(out) and clean and all(v['passed'] for v in out)
    doc=dict(ok=status,tests=sum(v['tests'] for v in out),suites=out,unchanged=clean,
        inventory=inventory,python=platform.python_version(),platform=sys.platform,
        note='Fresh test profiles, Windows CPU. External language responses are test doubles. No real user chat or paid requests.')
    if target:
        with target.open('x',encoding='utf8') as stream:json.dump(doc,stream,indent=2,ensure_ascii=False)
    print('checks',doc['tests'],'suites',len(out),'passed',status,flush=True)
    if not status:raise SystemExit(1)
if __name__=='__main__':main()
