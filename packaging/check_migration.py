"""Exercise the exact portable ZIP against two isolated profiles and a backup."""
from pathlib import Path
import zipfile, json, os, shutil, subprocess, sys, tempfile
HERE=Path(__file__).resolve().parent

def need(cond):
    if not cond:raise ValueError('portable migration check failed')

def exercise(app,folder,phase):
    sys.path.insert(0,str(app/'engine'))
    import ipc
    from local_cpu import open_model
    from core import Desktop, checksum
    def offline(*args,**kwargs):raise AssertionError('unexpected network')
    d=Desktop(folder,open_model(),active=ipc.model_assets()['personal'],transport=offline)
    try:
        if phase=='seed':
            for num in [1,2]:
                if num==2:d.handle(dict(op='create',name='第二份测试档案'))
                for text in ['记住：这是第'+str(num)+'段虚构经历。','窗台上有一盆薄荷。','我走过了小桥。']:
                    turn=d.begin(text,uniform=.42)['draft']
                    d.confirm(turn['token'],checksum(turn['reply']))
                d.handle(dict(op='label',id=2,name='旧描述',domain='moment'))
                d.handle(dict(op='care',kind='sleep'))
            d.handle(dict(op='archive',action='save'))
        need(len(d.store.people())==2 and len(d.handle(dict(op='archive',action='list'))['copies'])==1)
        for entry in d.store.people():
            s=d.handle(dict(op='select',id=entry['id']))['state']
            need(s['turns']==3 and s['updates']==2 and s['pins']==1 and s['body']['asleep'])
            chats=d.handle(dict(op='history',filter='chat'))['items']
            need(chats[1]['labels'][0]['name']=='旧描述')
            need(len(chats)==3 and all(row['reply'] for row in chats))
    finally:d.close()

def validate(base,archive,previous):
    sys.path.insert(0,str(HERE))
    import updater as up
    with tempfile.TemporaryDirectory(prefix='Dorothy paired ') as temp:
        tmp=Path(temp).resolve()
        home=tmp/'home'
        home.mkdir()
        local=home/'local'
        def invoke(app,data,phase):
            subprocess.run([app/'runtime/python.exe','-I','-B','-X','utf8',Path(__file__).resolve(),
                            phase,app,data],check=True,timeout=240)
        invoke(base,local,'seed')
        prior={k:up.sha(local/k) for k in up.files(local)}
        cache=home/'.dorothy-updates'
        cache.mkdir()
        package=cache/'package.zip'
        try:os.link(archive,package)
        except OSError:shutil.copyfile(archive,package)
        with zipfile.ZipFile(archive) as z:
            tag=z.read('Dorothy/version.txt').decode('ascii').strip()
        up.save(cache/'pending.json',json.dumps({'tag':tag,'size':package.stat().st_size,'sha':up.sha(package)}))
        up.activate(home,previous)
        need((cache/'active').read_text()==tag and not (cache/tag/'local').exists())
        backup,=(cache/'backups').iterdir()
        for target in [local,backup]:
            need(prior=={k:up.sha(target/k) for k in up.files(target)})
        invoke(cache/tag,local,'read')
        print('Migration OK: 2 individuals, 6 turns, 4 personal updates, captions, pins, sleep, backup',flush=True)

if __name__=='__main__':
    if sys.argv[1] in ('seed','read'):
        exercise(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[1])
    else:
        validate(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),sys.argv[3])
