"""V5E: actual Desktop, synthetic contacts. No access to an installed individual."""
import argparse
from contextlib import nullcontext
import gzip,hashlib,json
from pathlib import Path
import random,sys,tempfile,time
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
APP=HERE.parent.parent/'Dorothy'
RELEASE='40b869f55fc4309be8f7d0849122540c5c70a442279021cf521c4328ce68be8a'
TERMS='爱情 友情 亲情 吸引 依恋 性欲 愤怒 愉快 压力 紧张 羞耻 悲伤'.split()
THINGS='纸鹤 瓷瓶 茶壶 书签 木尺 雨伞 邮筒 扇子 窗帘 拖鞋 枕头 花盆'.split()
ARMS=('empty','word','swap','thing','long','shortened')
TASKS=[(read,arm) for read in (False,True) for arm in ARMS[:5+int(read)]]
LINES=('这条路的树叶变黄了。','晚风吹过屋檐。','我看见了河边的小桥。','今天路过了老车站。','花园旁边有家小书店。',
       '小区门口的灯亮起来了。','水面上落下几滴雨。','桥下有条船靠了岸。','远处有人在练琴。','我把阳台打扫了一遍。',
       '这里的晚霞是橘色的。','校园里的钟声响了。','桌子上放着一杯热水。','树上停着一只鸟。','今天的云很低。','我走过了公园的小路。')
FIRST=16
CLEAR=32
N=48
START=1768586400
SEED=1817466

def need(ok,name):
    if not ok:raise ValueError(name)

def encode(x):
    return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False,ensure_ascii=False).encode('utf8')

def stamp(x):return hashlib.sha256(encode(x)).hexdigest()
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def inventory():
    manifest=APP/'evidence'/'release.json'
    need(sha(manifest)==RELEASE,'not 1.4.0')
    for k,v in json.loads(manifest.read_text('utf8'))['engine_and_model'].items():
        p=APP/k
        need(p.resolve()==p and p.is_relative_to(APP) and sha(p)==v,k)
    return dict(release=RELEASE,files={n:sha(HERE/n) for n in ['captions.py','compare.py','协议.md']})

def script(i):
    rng=random.Random(SEED+i*1009)
    now=START
    frames=[]
    for _ in range(3):
        order=rng.sample(LINES,len(LINES))
        for text in order:
            now+=rng.choice((42,90,168,250,740,1580,3700))
            frames.append((now,text,rng.random()))
            now+=2
    return frames

def captions(i):
    word=TERMS[i];thing=THINGS[i]
    shift=TERMS[6*(i//6)+(i+1)%6]
    long=thing+'旁边有一本封面浅蓝色的笔记本'
    need(len(word)==len(thing)==len(shift)==2 and 2<len(long)<=18,'unmatched words')
    return dict(empty='',word=word,swap=shift,thing=thing,long=long,shortened=long)

def phrase(i):return ('bond','/关系') if i<6 else ('moment','/感受')

def no_network(*args,**kwargs):raise AssertionError('network disabled')

def memory(d):
    n,v,body,data,brain=d.db.execute('select turns,version,body,learned,digest from state where id=1').fetchone()
    data=json.loads(data)
    need(n==v==d.store.turns==d.store.person.social.turns and n-1==d.store.person.adapter.count,'commit count')
    need(set(data)=={'adapter','resonance','chain'},'unknown state')
    return dict(physical=stamp(json.loads(body)),calibration=stamp(data['adapter']),
                people=stamp(data['resonance']),neural=brain,turns=n)

def title(d,ids,domain,name,remove=False):
    if name:
        old=memory(d)
        for k in ids:
            d.handle(dict(op='label',id=k,domain=domain,name=name,remove=remove))
            need(memory(d)==old,'individual changed during caption edit')

def present(d):return d.db.execute('select count(*) from words').fetchone()[0]

def identity(d):
    import encounter
    return (d.store.uid,encounter.active_id(d.db),
            d.db.execute('select event,domain,name from words order by event,domain,name').fetchall())

def stable(m):
    return stamp({k:v for k,v in m.items() if k not in ('latencyMs','post','beforeDisplay','inputAt')})

def ask(d,query,u):
    old=memory(d)
    labels=identity(d)
    a=d.begin(query,uniform=u)['draft']
    m=d.wait['meta']
    need(m['via']=='本地技能' and m['creditKind']=='fixed' and m['obligation'] and m['chosen']==1,'recall')
    out=(stable(m),a['reply'])
    d.cancel(a['token'])
    need(old==memory(d) and identity(d)==labels and d.wait is None,'cancel changed learner')
    return out

def setup(d,domain,query,u,name):
    state=memory(d)
    tr=d.handle(dict(op='trace'))['trace']
    ids=tr['similar'][domain][:2]
    need(len(set(ids))==2 and all(0<k<FIRST for k in ids) and present(d)==0,'insufficient support')
    a=ask(d,query,u)
    title(d,ids[:1],domain,name)
    b=ask(d,query,u)
    need(a==b,'single occurrence changed result')
    title(d,ids[1:],domain,name)
    mat=d.handle(dict(op='trace'))['trace']['matches'][domain]
    c=ask(d,query,u)
    if name:
        need(len(mat)==1 and mat[0]['name']==name and mat[0]['support']==2 and set(mat[0]['ids'])==set(ids),'caption evidence')
        need(c[1].count('「'+name+'」')==1 and all('#'+str(k) in c[1] for k in ids),'reference mismatch')
    else:need(a==c and not mat,'blank')
    need(a[0]==c[0],'draft policy changed')
    title(d,ids,domain,name,True)
    need(a==ask(d,query,u) and present(d)==0,'delete changed policy')
    title(d,ids,domain,name)
    need(memory(d)==state and present(d)==2*int(bool(name)),'label taught a state')
    return ids,c,len(tr['similar'][domain])

def play(net,i,read,arm,*,stop=N):
    from core import Desktop,checksum
    import encounter,providers
    clock=START
    domain,query=phrase(i); words=captions(i);name=words[arm]
    steps=[]
    def new():return Desktop(folder,net,active=True,clock=lambda:clock,transport=no_network)
    with tempfile.TemporaryDirectory(prefix='Dorothy V5E ') as folder,patch.object(providers,'_post',no_network):
        d=new()
        try:
            need(d.store.turns==0 and d.store.active and not d.status()['cloud'] and not d.status()['share'],'not local blank')
            for t,(at,text,u) in enumerate(script(i)[:stop]):
                if t==24:
                    before=memory(d)
                    links=identity(d)
                    d.close();d=new()
                    need(memory(d)==before and links==identity(d) and present(d)==2*int(bool(name)),'reopen')
                clock=at
                special=read and t==FIRST
                if t==FIRST:ids,trial,neighbors=setup(d,domain,query,u,name)
                if t==CLEAR:
                    prior=memory(d)
                    title(d,ids,domain,name,True)
                    need(present(d)==0 and not d.handle(dict(op='trace'))['trace']['matches'][domain],'clear')
                    ask(d,query,u)
                    need(memory(d)==prior,'deletion')
                if special:text=query
                orig=encounter.wording
                def substitute(db,s):
                    raw=orig(db,s)
                    need(raw==trial[1] and raw.count('「'+name+'」')==1,'unexpected diagnostic read')
                    return raw.replace('「'+name+'」','「'+words['thing']+'」')
                ctx=patch.object(encounter,'wording',substitute) if special and arm=='shortened' else nullcontext()
                with ctx:draft=d.begin(text,uniform=u)['draft']
                m=d.wait['meta']
                before=stable(m);reply=draft['reply']
                need(reply and m['chosen']==int(u>=m['prob'][0]),'draw')
                need(m['obligation']==special and m['via']==('本地技能' if special else '本地'),'unexpected route')
                if special:
                    need(m['creditKind']=='fixed' and m['chosen']==1 and before==trial[0],'not fixed')
                    need(reply==(trial[1].replace('「'+name+'」','「'+words['thing']+'」') if arm=='shortened' else trial[1]),'quote')
                else:need(m['creditKind'] in ('local','same'),'not ordinary')
                clock+=2
                pre=d.wait['body'].project(clock).energy
                d.confirm(draft['token'],checksum(reply))
                saved,printed,attrs=d.db.execute('select utterance,response,meta from events order by id desc limit 1').fetchone()
                m=json.loads(attrs)
                need((saved,printed)==(text,reply) and stable(m)==before and m['localUpdates']==t,'receipt')
                need(m['post']==[d.store.body.energy,d.store.body.load] and
                    abs(m['post'][0]-max(0.,pre-.006-.0001*min(len(reply),140)))<1.e-12,'energy law')
                steps.append(dict(input=stamp([text,at,u]),decision=before,assigned=special,
                    receipt=stamp({k:v for k,v in m.items() if k!='latencyMs'}),
                    reply=stamp(reply),size=len(reply),credit=m['creditKind'],p=m['prob'][0],choice=m['chosen'],
                    energy=m['post'][0],load=m['post'][1],sensors=stamp(m['sensors']),experts=stamp(m['active']),
                    forecast=stamp(m['expected']),social=stamp(m['social']),**memory(d)))
            need(not d.status()['cloud'] and not d.status()['share'] and (stop<=CLEAR or not present(d)),'isolation')
            return dict(ids=ids,neighbors=neighbors,cancelled=4+int(stop>CLEAR),domain=domain,
                        caption=name,read=read,arm=arm,steps=steps)
        finally:d.close()

def path(i):
    return HERE/'out'/('pair-%02d.json.gz'%i)

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('mode',choices=['smoke','collect','replay'])
    cli.add_argument('items',nargs='*',type=int)
    args=cli.parse_args()
    need(len(set(args.items))==len(args.items) and all(i in range(len(TERMS)) for i in args.items),'group indices')
    manifest=inventory()
    if args.mode!='smoke':need(manifest==json.loads((HERE/'lock.json').read_text('utf8')),'protocol drift')
    sys.path.insert(0,str(APP/'engine'))
    import ipc
    from local_cpu import torch,open_model
    torch.set_num_threads(1)
    need(ipc.model_assets()['personal'],'not calibrated')
    net=open_model()
    begin=time.monotonic()
    if args.mode=='smoke':
        for i,a in [(0,'word'),(6,'shortened')]:
            row=play(net,i,True,a)
            print('CHECK',i,a,row['ids'],len(row['steps']),flush=True)
        return
    from compare import check
    for i in (args.items or range(len(TERMS))):
        arms=[play(net,i,r,a) for r,a in TASKS]
        payload=dict(i=i,protocol=stamp(manifest),arms=arms)
        check(payload,i,manifest)
        blob=encode(payload)
        target=path(i)
        if args.mode=='collect':
            target.parent.mkdir(exist_ok=True)
            with target.open('xb') as f:f.write(gzip.compress(blob,compresslevel=6,mtime=0))
        else:need(gzip.decompress(target.read_bytes())==blob,'replay mismatch')
        print(args.mode,i,len(arms)*N,stamp(payload)[:16],round(time.monotonic()-begin,1),flush=True)
    need(inventory()==manifest,'source changed during replay')
if __name__=='__main__':main()
