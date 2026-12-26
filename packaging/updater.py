"""Offline switcher and anonymous GitHub Releases client for Dorothy portable."""
import hashlib, json, os, re, shutil, sqlite3, stat, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

REPO = 'oppenheimerscott22-cyber/Dorothy'
API = 'https://api.github.com/repos/'+REPO+'/releases/latest'
WEB = 'https://github.com/'+REPO+'/releases/download/'
LIMIT = 900 * 1024**2
TAG = re.compile(r'v(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})\.(0|[1-9][0-9]{0,4})')
CURRENT = Path(__file__).resolve().parent
HOME = CURRENT.parent.parent if CURRENT.parent.name=='.dorothy-updates' else CURRENT
CACHE = HOME/'.dorothy-updates'

def need(ok, reason='invalid'):
    if not ok:
        raise ValueError(reason)

def version(tag):
    m=TAG.fullmatch(tag)
    need(m)
    return tuple(map(int,m.groups()))

def emit(text):
    print(text,flush=True)

def save(path,text):
    with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=path.parent,delete=False) as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name,path)

def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def trusted(url):
    u=urlsplit(url)
    need(u.scheme=='https' and u.netloc in ('github.com','api.github.com',
         'release-assets.githubusercontent.com','objects.githubusercontent.com',
         'github-releases.githubusercontent.com'))
    return url

class Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req,fp,code,msg,headers,trusted(newurl))

def open_url(url):
    request=Request(trusted(url),headers={'User-Agent':'Dorothy-Desktop-Update','Accept':'*/*'})
    response=build_opener(Redirect()).open(request,timeout=30)
    trusted(response.geturl())
    need(response.status==200)
    return response

def release(data,current):
    need(data['draft'] is False and data['prerelease'] is False)
    tag=data['tag_name']
    if version(tag)<=version(current):
        return None
    name=f'Dorothy-{tag[1:]}-windows-x64.zip'
    url=WEB+tag+'/'+name
    def asset(filename):
        a,=[a for a in data['assets'] if a['name']==filename]
        need(a['browser_download_url']==WEB+tag+'/'+filename and a['state']=='uploaded')
        return a
    z=asset(name)
    need(0<z['size']<=LIMIT and re.fullmatch('sha256:[a-f0-9]{64}',z['digest']))
    need(asset(name+'.sha256')['size']<=512)
    return dict(tag=tag,sha=z['digest'][7:],size=z['size'],url=url)

def check(current,auto):
    cache=CACHE
    need(cache.resolve()==cache)
    cache.mkdir(exist_ok=True)
    if (cache/'pending.json').exists():
        emit('ready')
        return
    if auto and (cache/'disabled').exists():
        emit('off')
        return
    last=cache/'checked'
    if auto and last.exists() and last.read_text('utf8')==current and 0<=time.time()-last.stat().st_mtime<86400:
        emit('idle')
        return
    with open_url(API) as r:
        update=release(json.loads(r.read(1024**2)),current)
    if update is None:
        save(last,current)
        emit('current')
        return
    url=update['url']
    with open_url(url+'.sha256') as r:
        need(r.read(513).decode('ascii').split()==[update['sha'],url.split('/')[-1]])
    need(shutil.disk_usage(cache).free>update['size']+1024**3,'space')
    part=cache/'download.part'
    need(part.resolve()==part)
    part.unlink(missing_ok=True)
    try:
        emit('progress 0')
        with open_url(url) as r,part.open('xb') as out:
            h=hashlib.sha256()
            pct=0
            while chunk:=r.read(1024*512):
                need(out.tell()+len(chunk)<=update['size'])
                out.write(chunk)
                h.update(chunk)
                n=out.tell()*100//update['size']
                if n!=pct:
                    emit('progress '+str(n))
                    pct=n
            need(out.tell()==update['size'] and h.hexdigest()==update['sha'])
            out.flush()
            os.fsync(out.fileno())
        if auto and (cache/'disabled').exists():
            emit('off')
            return
        os.replace(part,cache/'package.zip')
        save(cache/'pending.json',json.dumps(update))
        emit('ready')
    finally:
        part.unlink(missing_ok=True)

def unpack(stream,target,base=None):
    import zipfile
    with zipfile.ZipFile(stream) as z:
        entries=z.infolist()
        need(0<len(entries)<24000 and 0<sum(a.file_size for a in entries)<2*1024**3)
        for a in entries:
            need(a.orig_filename==a.filename)
            parts=a.filename.split('/')
            need(parts[0]=='Dorothy' and len(parts)>1 and
                 all(x and x==x.rstrip('. ') and not any(c in x for c in '\\:') and
                     not os.path.isreserved(x) for x in parts))
            need(not stat.S_ISLNK(a.external_attr>>16) and not a.is_dir())
            if len(parts)==2:
                need(parts[1] in {'Dorothy.exe','updater.py','version.txt','NOTICE.md','LICENSE','使用说明.txt'})
            else:
                need(parts[1] in {'runtime','engine','model','notices'})
            p=target.joinpath(*parts[1:])
            need(p.resolve()==p and p.is_relative_to(target))
            p.parent.mkdir(parents=True,exist_ok=True)
            # Share byte-identical, read-only-by-convention runtime/model
            # assets with the base installation. No personal files, no
            # writes through a link; a changed asset always gets a new file.
            if base and parts[1] in ('runtime','model') and a.file_size>=65536:
                old=base.joinpath(*parts[1:])
                if old.is_file() and old.resolve()==old and old.stat().st_size==a.file_size:
                    with z.open(a) as src:
                        same=hashlib.file_digest(src,'sha256').hexdigest()==sha(old)
                    if same:
                        try:
                            os.link(old,p)
                            continue
                        except OSError:
                            pass
            with z.open(a) as src,p.open('xb') as dest:
                shutil.copyfileobj(src,dest)
    for k in ('Dorothy.exe','version.txt','updater.py','engine/ipc.py','runtime/python.exe','model/V4F/full.npz'):
        need((target/k).is_file())

def files(root):
    for p in root.rglob('*'):
        if p.relative_to(root).parts[0]=='scratch':
            continue
        need(not p.is_symlink() and not p.is_junction() and p.resolve()==p,'backup')
        if p.is_file():
            yield p.relative_to(root)

def snapshot(source,target):
    need(source.resolve()==source and source.is_dir() and (source/'index.db').is_file(),'backup')
    target.mkdir()
    for rel in files(source):
        dst=target/rel
        dst.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(source/rel,dst)
        need(sha(source/rel)==sha(dst),'backup')
    need(set(files(source))==set(files(target)),'backup')

def validate_profiles(copy):
    # This is always a disposable COPY, never the original or its backup.
    need((copy/'index.db').is_file())
    def integrity(p):
        need(p.is_file())
        conn=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)
        try:
            need(conn.execute('pragma quick_check').fetchall()==[('ok',)])
            if p.name=='index.db':
                return [a for a, in conn.execute('select id from people')]
            return conn.execute('select turns from state where id=1').fetchone()[0]
        finally:
            conn.close()
    ids=integrity(copy/'index.db')
    need(ids and all(re.fullmatch('[0-9a-f]{32}',x) for x in ids))
    counts={i:integrity(copy/(i+'.db')) for i in ids}
    sys.path.insert(0,str(CURRENT/'engine'))
    import ipc
    from local_cpu import open_model
    from core import Desktop
    active=ipc.model_assets()['personal']
    app=Desktop(copy,open_model(),active=active)
    try:
        for i,n in counts.items():
            app.store.select(i)
            need(app.store.turns==n and app.db.execute(
                "select count(*) from events where kind='turn'").fetchone()[0]==n)
    finally:
        app.close()

def probe(folder,copy):
    subprocess.run([folder/'runtime/python.exe','-I','-B','-X','utf8',
                    folder/'updater.py','probe',copy],cwd=folder,timeout=360,
                   check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def activate(home,current,verify=probe):
    cache=home/'.dorothy-updates'
    need(cache.resolve()==cache)
    pending=cache/'pending.json'
    package=cache/'package.zip'
    item=json.loads(pending.read_text('utf8'))
    tag=item['tag']
    need(version(tag)>version(current) and package.resolve()==package)
    need(package.stat().st_size==item['size']<=LIMIT)
    local=home/'local'
    need(local.resolve()==local and local.is_dir(),'backup')
    space=sum((local/r).stat().st_size for r in files(local))
    need(shutil.disk_usage(cache).free>1024**3+2*space,'space')
    with tempfile.TemporaryDirectory(dir=cache,prefix='stage-') as d:
        work=Path(d)
        staged=work/'app'
        staged.mkdir()
        with package.open('rb') as src:
            need(hashlib.file_digest(src,'sha256').hexdigest()==item['sha'])
            src.seek(0)
            unpack(src,staged,home)
        need((staged/'version.txt').read_text('ascii').strip()==tag)
        snapshot(local,work/'backup')
        snapshot(work/'backup',work/'trial')
        verify(staged,work/'trial')
        for r in files(local):
            need(sha(local/r)==sha(work/'backup'/r),'changed')
        need(set(files(local))==set(files(work/'backup')),'changed')
        backup=cache/'backups'
        need(backup.resolve()==backup)
        backup.mkdir(exist_ok=True)
        os.rename(work/'backup',backup/(current+'-'+str(time.time_ns())))
        dest=cache/tag
        need(not dest.exists())
        os.rename(staged,dest)
        try:
            save(cache/'active',tag)
        except Exception:
            os.rename(dest,staged)
            raise
    # All committed data remain in the same local directory.
    for path in (pending,package,cache/'failed.json'):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    emit('installed')

def main():
    command=sys.argv[1]
    if command=='probe':
        trial=Path(sys.argv[2]).resolve()
        need(trial.name=='trial' and trial.parent.name.startswith('stage-'))
        validate_profiles(trial)
        return
    current=(CURRENT/'version.txt').read_text('ascii').strip()
    version(current)
    if command=='activate':
        pointer=CACHE/'active'
        if pointer.exists():
            current=pointer.read_text('ascii').strip()
        try:
            activate(HOME,current)
        except Exception:
            if CACHE.resolve()==CACHE and (CACHE/'pending.json').is_file():
                os.replace(CACHE/'pending.json',CACHE/'failed.json')
            raise
    else:
        need(command in ('check','auto'))
        check(current,command=='auto')

if __name__=='__main__':
    try:
        main()
    except Exception as error:
        emit('space' if str(error)=='space' else 'failed')
        sys.exit(1)
