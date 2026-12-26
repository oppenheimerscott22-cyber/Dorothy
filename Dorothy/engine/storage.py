"""One on-disk SQLite database per individual. Archive paths and labels never
come from a chat message. The registry contains only IDs and display labels.
"""
import hashlib,json,secrets,sqlite3,tempfile
from functools import lru_cache
from dataclasses import asdict
from pathlib import Path
from body import Body
from phys import HOME as _model_home  # establishes the model's read-only package roots
from affinity import Affinity as Personal
from domain_head import attach,read_weights
from adaptive_reliability import AdaptiveResonance as Resonance
import encounter
import checkpoint
from action_evidence import WHERE as POLICY_WHERE
from providers import Invalid,must,clean

CALIBRATION='8e468fc73307e84b7ae2c635d086c77d4df08d83fcaf4555cff98808ccb11f31'

@lru_cache(maxsize=1)
def calibration():
    head=read_weights(Path(__file__).with_name('residual.npz'),CALIBRATION)
    if sum(p.numel() for p in head.parameters())!=3100:raise ValueError('calibration size')
    return head

def individual(model,record=None,*,active):
    # local_state.bind includes the complete mixer, so attach before the
    # first save AND before resume; never mutate the shared 40M trunk.
    learner=Personal(model,record,active=active)
    if active:
        if model.bundle.seed!=7321:raise ValueError('wrong model for V4M')
        attach(learner,calibration())
    parts=(model.model,model.bundle.head,learner.session.shared.mixer)
    weights={id(p):p for module in parts for p in module.parameters()}
    learner.refinement=sum(p.numel() for p in calibration().parameters()) if active else 0
    learner.parameters=sum(p.numel() for p in weights.values())
    if any(p.requires_grad for p in weights.values()) or learner.parameters!=40199527+learner.refinement:
        raise ValueError('incomplete or unfrozen local model')
    return learner

SCHEMA="""
CREATE TABLE IF NOT EXISTS state (
 id INTEGER PRIMARY KEY CHECK(id=1), created REAL NOT NULL, turns INTEGER NOT NULL,
 version INTEGER NOT NULL, body TEXT NOT NULL, learned TEXT NOT NULL, brain BLOB NOT NULL,
 digest TEXT NOT NULL, binding TEXT NOT NULL, active INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, receipt TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
 ts REAL NOT NULL, utterance TEXT NOT NULL, response TEXT NOT NULL, cue INTEGER NOT NULL,
 meta TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1)),
 excluded INTEGER NOT NULL DEFAULT 0 CHECK(excluded IN (0,1)), cycles INTEGER NOT NULL DEFAULT 0,
 peer INTEGER NOT NULL DEFAULT 1 REFERENCES contacts(id),
 CHECK (pinned+excluded<=1), CHECK ((kind='turn' AND cue IN (0,1))
    OR (kind IN ('wake','feed','sleep') AND cue=-1)));
CREATE INDEX IF NOT EXISTS history ON events(kind,id);
CREATE INDEX IF NOT EXISTS policy_recent ON events(json_extract(meta,'$.chosen'),id) WHERE """+POLICY_WHERE+""";
CREATE INDEX IF NOT EXISTS policy_exposure ON events(cue,json_extract(meta,'$.chosen')) WHERE """+POLICY_WHERE+""";
CREATE INDEX IF NOT EXISTS marks ON events(pinned,id);
CREATE TABLE IF NOT EXISTS notes(k TEXT NOT NULL,v TEXT NOT NULL,src INTEGER UNIQUE REFERENCES events(id),
 peer INTEGER NOT NULL REFERENCES contacts(id), PRIMARY KEY(peer,k));
CREATE TABLE IF NOT EXISTS providers(provider TEXT PRIMARY KEY,endpoint TEXT,model TEXT,secret BLOB);
CREATE TABLE IF NOT EXISTS preferences(provider TEXT,enabled INTEGER,share INTEGER);
PRAGMA user_version=2;
"""+encounter.SCHEMA
def encode(x):return json.dumps(x,ensure_ascii=False,allow_nan=False,separators=(',',':'))

_APPEND='select id,receipt,kind,ts,utterance,response,cue,meta,peer from events'
def next_link(chain,row):
    return hashlib.sha256(bytes.fromhex(chain)+encode(list(row)).encode('utf8')).hexdigest()

def validate_journal(db,chain,turns,version,model):
    """Immutable delivered events only. Stars, exclusions and captions are editable.
    This detects accidental damage, not malicious replacement of the whole file.
    """
    actual='00'*32
    n=t=0
    counts={}
    for row in db.execute(_APPEND+' order by id'):
        actual=next_link(actual,row)
        n+=1
        if row[2]=='turn':
            t+=1
            counts[row[8]]=counts.get(row[8],0)+1
    must(n==version and t==turns and actual==chain,'经历日志与已结算状态不一致。')
    must(all(model.summary(str(k)).get('contacts')==v for k,v in counts.items()),
         '对话对象与预测记录不一致。')
    must(not db.execute('pragma foreign_key_check').fetchone(),'档案包含无来源的记录。')
    must(not db.execute("""select 1 from events e left join notes n on n.src=e.id where
            (e.pinned=1 and n.src is null) or (n.src is not null and
            (n.peer!=e.peer or e.pinned!=1 or e.excluded!=0 or e.kind!='turn')) limit 1""").fetchone(),
         '收藏索引与原始经历不一致。')
    encounter.active_id(db)

def db_open(path):
    db=sqlite3.connect(path,timeout=4,isolation_level='IMMEDIATE')
    db.execute('pragma foreign_keys=on')
    db.execute('pragma trusted_schema=off')
    db.execute('pragma temp_store=memory')
    db.execute('pragma secure_delete=on')
    db.execute('pragma synchronous=full')
    return db

def tie(uid,created,turns,version,phys,learn,digest,active):
    raw=encode([uid,created,turns,version,phys,learn,digest,active])
    return hashlib.sha256(raw.encode()).hexdigest()

class Store:
    def __init__(self,root,model,clock,default_active):
        self.root=Path(root).resolve()
        self.root.mkdir(parents=True,exist_ok=True)
        self.clock=clock
        self.model=model
        self.default_active=bool(default_active)
        self.index=db_open(self.root/'index.db')
        self.db=None
        try:self._start()
        except Exception:
            self.close()
            raise

    def _start(self):
        self.index.executescript("""
            CREATE TABLE IF NOT EXISTS people (id TEXT PRIMARY KEY,name TEXT UNIQUE,created REAL);
            CREATE TABLE IF NOT EXISTS current (id INTEGER PRIMARY KEY CHECK(id=1),uid TEXT);
        """)
        row=self.index.execute('select uid from current where id=1').fetchone()
        if not row:
            if self.index.execute('select count(*) from people').fetchone()[0]:raise Invalid('请先恢复个体索引。')
            self.create('初见')
        else:self.select(row[0])

    def people(self):
        return [dict(id=i,name=n,created=t) for i,n,t in self.index.execute('select id,name,created from people order by rowid')]

    def close(self):
        if self.db is not None:self.db.close()
        self.index.close()

    def _path(self,uid):
        must(isinstance(uid,str) and len(uid)==32 and all(c in '0123456789abcdef' for c in uid),'个体编号无效。')
        p=self.root/(uid+'.db')
        must(not p.is_symlink() and p.resolve().parent==self.root,'档案位置不符。')
        return p

    def create(self,name):
        name=clean(name,32)
        must(name and all(c.isprintable() for c in name),'请填写 1 至 32 字的档案名。')
        must(not self.index.execute('select 1 from people where name=?',(name,)).fetchone(),'这个档案名已经用过了。')
        uid=secrets.token_hex(16)
        path=self._path(uid)
        path.touch(exist_ok=False)
        t=float(self.clock())
        db=db_open(path)
        try:
            with db:
                db.executescript(SCHEMA)
                db.execute("insert into preferences values('deepseek',0,0)")
                start=Body(t)
                learner=individual(self.model,active=self.default_active)
                learner.social=Resonance()
                learner.chain='00'*32
                self._store(db,uid,t,0,0,start,learner,self.default_active,fresh=True)
            with self.index:
                self.index.execute('insert into people values(?,?,?)',(uid,name,t))
        finally:db.close()
        self.select(uid)

    def _restore(self,db,uid):
        if db.execute('pragma user_version').fetchone()[0]!=2:raise Invalid('不兼容的档案版本。')
        r=db.execute("select created,turns,version,body,learned,brain,digest,binding,active from state where id=1").fetchone()
        if not r:raise Invalid('档案状态不完整，已停止写入。')
        created,turns,version,phys,learn,brain,digest,binding,active=r
        must(binding==tie(uid,created,turns,version,phys,learn,digest,active) and hashlib.sha256(brain).hexdigest()==digest,
             '档案校验失败，已停止写入。')
        body=Body(**json.loads(phys))
        saved=json.loads(learn)
        person=individual(self.model,saved['adapter'],active=bool(active))
        person.social=Resonance.load(saved['resonance'])
        person.chain=saved['chain']
        with tempfile.TemporaryDirectory(dir=self.root,prefix='.read-') as tmp:
            p=Path(tmp)/'state.npz'
            p.write_bytes(brain)
            person.session.resume(p,digest)
        s=person.session
        must(s.asleep==body.asleep and (s.last is not None)==(person.adapter.last is not None)==(turns>0)
             and s.serial==turns-1 and person.adapter.count==max(0,turns-1)
             and sum(x[0] for x in s.life._motor.values())==turns
             and 0<=body.reviewed<=turns and 0<=turns<=version,'状态与经历计数不一致。')
        must(person.social.turns==turns and person.social.at==body.last_turn,'人际学习与结算时序不一致。')
        validate_journal(db,person.chain,turns,version,person.social)
        return created,turns,version,body,person,bool(active)

    def select(self,uid):
        path=self._path(uid)
        row=self.index.execute('select name from people where id=?',(uid,)).fetchone()
        must(row and path.is_file(),'这个档案不存在。')
        db=db_open(path)
        try:
            state=self._restore(db,uid)
            with self.index:self.index.execute('insert or replace into current values(1,?)',(uid,))
        except Exception:
            db.close()
            raise
        if self.db is not None:self.db.close()
        self.db,self.uid,self.name=db,uid,row[0]
        self.created,self.turns,self.version,self.body,self.person,self.active=state

    def reload(self):
        self.created,self.turns,self.version,self.body,self.person,self.active=self._restore(self.db,self.uid)

    def _store(self,db,uid,created,turns,version,body,person,active,fresh=False):
        with tempfile.TemporaryDirectory(dir=self.root,prefix='.write-') as tmp:
            p=Path(tmp)/'state.npz'
            digest=checkpoint.save(person,p)
            brain=p.read_bytes()
        phys=encode(asdict(body))
        if not fresh:
            last=db.execute(_APPEND+' order by id desc limit 1').fetchone()
            must(last is not None,'缺少本次经历。')
            person.chain=next_link(person.chain,last)
        learn=encode(dict(adapter=person.adapter.dump(),resonance=person.social.dump(),chain=person.chain))
        binding=tie(uid,created,turns,version,phys,learn,digest,int(active))
        values=(created,turns,version,phys,learn,brain,digest,binding,int(active))
        if fresh:db.execute('insert into state values(1,?,?,?,?,?,?,?,?,?)',values)
        else:
            changed=db.execute("""update state set created=?,turns=?,version=?,body=?,learned=?,
                                 brain=?,digest=?,binding=?,active=? where id=1 and version=?""",(*values,version-1))
            if changed.rowcount!=1:raise Invalid('另一个窗口更新了档案，请重新载入。')

    def commit(self,body,turns):
        self._store(self.db,self.uid,self.created,turns,self.version+1,body,self.person,self.active)

    def advance(self,body,turns):
        self.body=body
        self.turns=turns
        self.version+=1
