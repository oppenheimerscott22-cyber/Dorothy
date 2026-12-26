"""User-initiated, local-only Dorothy profile copies.

A .dory is a checked stream of canonical UTF-8 JSON lines, never a SQLite
image. File contents are data only; no SQL, filenames, imports or settings
come from the stream. A digest detects damage, not authorship. Only use
backups you trust. This module is intentionally NOT named snapshot: the
numerical V4E runtime has its own snapshot module.
"""
from contextlib import closing, contextmanager
from dataclasses import fields
from datetime import datetime
from functools import wraps, lru_cache
from pathlib import Path
import base64
import hashlib
import io
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import stat
import tempfile
import zipfile

from body import Body
from providers import Invalid, clean, must
import episodes
import storage


_MAGIC = 'Dorothy/profile/1'
_ID = re.compile(r'[0-9a-f]{32}')
_FILENAME = re.compile(r'([0-9a-f]{32})\.dory')
_MAX_BYTES = 512 * 1024**2
_MAX_EVENTS = 500_000
_MAX_FILES = 512
_MAX_TOTAL = 8 * 1024**3
_RESERVE = 64 * 1024**2
_MAX_STATE = 24 * 1024**2
_MAX_BRAIN = 4 * 1024**2
_MAX_HEADER = 2048
_BAD = '备份不完整、内容损坏或版本不兼容，原档未改动。'
_PATH_ERROR = '备份目录或文件位置异常。请使用本机应用目录中的普通文件。'
_FULL = '本机备份上限为 512 份、合计 8 GiB。请先将较早的备份移出 snapshots。'

# Fixed record order and column lists. Never infer them from another database.
_STATE = 'created,turns,version,body,learned,brain,digest,binding,active'
_TABLES = (
    ('contacts', 'id,label,active', 'id', 1024),
    ('events', 'id,receipt,kind,ts,utterance,response,cue,meta,pinned,excluded,cycles,peer', 'id', 131072),
    ('notes', 'k,v,src,peer', 'src', 4096),
    ('words', 'event,domain,name', 'rowid', 1024),
)


def _public(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Invalid:
            raise
        except (OSError, sqlite3.OperationalError):
            raise Invalid('本地存储操作失败。请检查文件、可用空间和档案占用情况。') from None
        except Exception:
            # Do not return archive content, SQLite diagnostics or private paths to IPC.
            raise Invalid(_BAD) from None
    return wrapped


def _check(ok):
    must(ok, _BAD)


def _integer(x, low, high):
    return type(x) is int and low <= x <= high


def _name(value, limit=32):
    name = clean(value, limit)
    must(name and name.isprintable(), f'请填写 1 至 {limit} 字的名称。')
    return name


def _file_info(path, *, folder=False):
    info = path.lstat()
    plain = stat.S_ISDIR(info.st_mode) if folder else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    must(plain and not (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
         _PATH_ERROR)
    return info


def _paths(root, *, create=False):
    base = Path(root).absolute()
    _file_info(base, folder=True)
    base = base.resolve(strict=True)
    directory = base / 'snapshots'
    if create:
        directory.mkdir(mode=0o700, exist_ok=True)
    if os.path.lexists(directory):
        _file_info(directory, folder=True)
        must(directory.resolve(strict=True).parent == base, _PATH_ERROR)
    return base, directory


def _source(directory, sid):
    must(type(sid) is str and _ID.fullmatch(sid), '请选择有效的备份。')
    path = directory / (sid + '.dory')
    st = _file_info(path)
    _check(0 < st.st_size <= _MAX_BYTES)
    return path, st


def _db_path(root, name, *, new=False, missing_ok=False):
    path = root / (name + '.db')
    exists = os.path.lexists(path)
    for ending in ('', '-journal', '-wal', '-shm'):
        candidate = Path(str(path) + ending)
        if os.path.lexists(candidate):
            must(not new and exists, _PATH_ERROR)
            _file_info(candidate)
        elif not ending:
            must(new or missing_ok, '找不到副本或本地索引。')
    return path


def _publish(temp, target):
    # Exclusive final name even on Unix, where rename() would silently replace it.
    if os.name == 'nt':
        os.rename(temp, target)
    else:
        os.link(temp, target)
        temp.unlink()


def _line(data):
    return storage.encode(data).encode('utf8') + b'\n'


def _read(f, limit, digest=None):
    raw = f.readline(limit + 1)
    _check(raw.endswith(b'\n') and len(raw) <= limit)
    data = json.loads(raw.decode('utf8'))
    _check(type(data) is list and _line(data) == raw)
    if digest is not None:
        digest.update(raw)
    return data


def _footer(digest):
    return _line(['end', digest.hexdigest()])


def _header(row, sid, size):
    magic, key, ts, old, name, turns, version, contacts, notes, words = row
    _check(magic == _MAGIC and key == sid and _ID.fullmatch(old) and _name(name) == name)
    _check(_integer(ts, 0, 253402300798) and _integer(version, 0, _MAX_EVENTS)
           and _integer(turns, 0, version) and _integer(contacts, 1, 64)
           and _integer(notes, 0, turns) and _integer(words, 0, 8 * turns))
    return dict(id=sid, name=name, created=datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S'),
                turns=turns, version=version, bytes=size)


@lru_cache(maxsize=_MAX_FILES)
def _summary(path, sid, file_key):
    # Listing verifies the whole stream once per file revision. Restoration never uses this cache.
    with path.open('rb') as stream:
        _check(_revision(os.fstat(stream.fileno())) == file_key)
        header = _read(stream, _MAX_HEADER)
        summary = _header(header, sid, file_key[0])
        stream.seek(0)
        sha = hashlib.sha256()
        left = file_key[0] - len(_footer(sha))
        _check(left > 0)
        while left:
            part = stream.read(min(256 * 1024, left))
            _check(part)
            sha.update(part)
            left -= len(part)
        _check(stream.read(128) == _footer(sha))
    return summary


def _revision(st):
    # Windows lstat and fstat may disagree on ctime after a same-volume rename.
    return st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino


def _inventory(directory):
    files = []
    total = 0
    with os.scandir(directory) as rows:
        for item in rows:
            match = _FILENAME.fullmatch(item.name)
            if match:
                sid = match[1]
                try:
                    path, st = _source(directory, sid)
                except (Invalid, OSError):
                    continue
                total += st.st_size
                must(len(files) < _MAX_FILES and total <= _MAX_TOTAL, _FULL)
                files.append((sid, path, st))
    return files, total


def _space(directory, budget):
    must(shutil.disk_usage(directory).free >= _RESERVE + budget,
         '当前磁盘空间不足。请释放空间后重试，原档与已有备份均已保留。')


def _estimate(db):
    # UTF-8 with escaping, record framing and Base64. No reads of provider,
    # queue or arbitrary private-table columns, not even when sizing a backup.
    size = _MAX_HEADER + 128
    for table, fields_ in [('state', _STATE), *((t, cols) for t, cols, _, _ in _TABLES)]:
        sizes = '+'.join(f'length(CAST({c} AS BLOB))' for c in fields_.split(','))
        size += db.execute(f'SELECT coalesce(sum(160+2*({sizes})),0) FROM {table}').fetchone()[0]
    return min(size, _MAX_BYTES)


@_public
def listing(root):
    """Complete, matching backups only. No model load, SQLite open or directory creation."""
    _, directory = _paths(root)
    if not directory.exists():
        return []
    rows = []
    files, _ = _inventory(directory)
    for sid, path, st in files:
        try:
            rows.append((_summary(path, sid, _revision(st)).copy(), st.st_mtime_ns))
        except (ValueError, TypeError, OSError, OverflowError, RecursionError):
            continue
    rows.sort(key=lambda r: (r[0]['created'], r[1], r[0]['id']), reverse=True)
    return [data for data, _ in rows]


def _npz(raw, *, nested=False):
    """Bound the declared NPY allocation before handing bytes to the normal model loader."""
    import numpy as np
    fmt = np.lib.format
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        files = archive.infolist()
        _check(len(files) == (10 if nested else 9) and sum(i.file_size for i in files) <= len(raw))
        for entry in files:
            _check(entry.compress_type == zipfile.ZIP_STORED and entry.compress_size == entry.file_size)
            with archive.open(entry) as stream:
                _check(fmt.read_magic(stream) == (1, 0))
                shape, _, dtype = fmt.read_array_header_1_0(stream, max_header_size=1024)
                _check(1 <= len(shape) <= 3 and all(0 <= x < _MAX_BRAIN for x in shape)
                       and dtype.kind in 'fiu' and dtype.itemsize in (1, 4, 8)
                       and math.prod(shape) * dtype.itemsize == entry.file_size - stream.tell())
                if not nested and entry.filename == 'memory.npy' and math.prod(shape):
                    _npz(stream.read(_MAX_BRAIN), nested=True)


def _state(row, owner, summary):
    created, turns, version, phys, learned, brain, digest, binding, active = row
    _check(type(created) is float and 0 <= created < 253402300799 and _integer(active, 0, 1))
    _check(type(turns) is int and type(version) is int and (turns, version) == (
        summary['turns'], summary['version']))
    _check(type(brain) is bytes and 0 < len(brain) < _MAX_BRAIN and hashlib.sha256(brain).hexdigest() == digest)
    _check(type(phys) is str and len(phys) <= 4096 and type(learned) is str and len(learned) <= 16 * 1024**2)
    _check(binding == storage.tie(owner, created, turns, version, phys, learned, digest, active))
    body, memory = json.loads(phys), json.loads(learned)
    _check(storage.encode(body) == phys and set(body) == {f.name for f in fields(Body)})
    _check(storage.encode(memory) == learned and set(memory) == {'adapter', 'resonance', 'chain'}
           and type(memory['adapter']) is dict and type(memory['resonance']) is dict)
    _npz(brain)


def _vector(values, size):
    return (type(values) is list and len(values) == size
            and all(type(v) in (int, float) and math.isfinite(v) for v in values))


def _record(table, row):
    if table == 'contacts':
        i, label, active = row
        _check(_integer(i, 1, 2**48 - 1) and _name(label, 24) == label and _integer(active, 0, 1))
    elif table == 'events':
        i, receipt, kind, at, text, response, cue, meta, pin, hidden, cycles, peer = row
        _check(_integer(i, 1, _MAX_EVENTS) and _integer(peer, 1, 2**48 - 1)
               and type(at) is float and 0 <= at < 253402300799 and type(cue) is int
               and all(_integer(x, 0, 1) for x in (pin, hidden, cycles)))
        _check(type(response) is str and 0 < len(response) <= 9000 and response.strip() == response
               and not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', response))
        if kind != 'turn':
            _check(kind in ('sleep', 'wake', 'feed') and _ID.fullmatch(receipt)
                   and (text, cue, meta, pin, hidden, cycles) == ('', -1, '{}', 0, 0, 0))
            return
        _check(re.fullmatch(r'[a-f0-9]{48}', receipt) and text and clean(text, 4000) == text and cue in (0, 1))
        m = json.loads(meta)
        if 'inputAt' in m or 'beforeDisplay' in m:
            _check(type(m.get('inputAt')) is float and 0<=m['inputAt']<=at
                   and _vector(m.get('beforeDisplay'),2)
                   and all(0<=v<=1 for v in m['beforeDisplay']))
        if 'creditKind' in m:
            from action_evidence import KINDS
            _check(type(m['creditKind']) is str and m['creditKind'] in KINDS
                   and (m['creditKind']=='fixed')==m.get('obligation'))
        if 'verifiedPair' in m:
            _check(m.get('creditKind')=='pair' and type(m['verifiedPair']) is bool)
        if {'binding','noBindingP0','noBindingChoice'} & m.keys():
            def number(x,lo,hi):
                return type(x) in (int,float) and lo<=x<=hi and math.isfinite(x)
            _check(number(m.get('noBindingP0'),0.,1.) and _integer(m.get('noBindingChoice'),0,1))
            r=m.get('binding')
            fixed={'bound','count','minimum','weights','prediction','support','holdout'}
            _check(type(r) is dict and set(r) in (fixed,fixed|{'contrast','candidate'})
                   and r['bound'] is True and r['minimum']==30 and _integer(r['count'],0,96)
                   and _integer(r['holdout'],0,min(32,r['count']))
                   and type(r['support']) is list and len(r['support'])==2
                   and all(_integer(x,0,r['count']) for x in r['support'])
                   and sum(r['support'])<=r['count'])
            for key in ('weights','prediction','candidate','contrast'):
                if key not in r:continue
                v=r[key]
                _check(type(v) is list and len(v)==4)
                for j,x in enumerate(v):
                    lo,hi=(-1. if j==3 else 0.,1.)
                    if key=='contrast':lo,hi=-10000.,1.
                    if key=='weights':lo,hi=0.,.85
                    _check(number(x,lo,hi))
            _check(not any(r['weights']) or ('candidate' in r and r['count']>=30 and
                   min(r['support'])>=3 and r['holdout']>=20))
        if 'formRead' in m:
            from turn_shape import LIMIT,asked
            r=m['formRead']
            _check(type(r) is dict and set(r)=={'prefer','count','held','ready','asked','initial','changed','rest'}
                   and m.get('creditKind')=='local' and _integer(r['count'],0,LIMIT)
                   and _integer(r['held'],0,r['count'])
                   and all(type(r[k]) is bool for k in ('ready','asked','initial','changed','rest'))
                   and (r['prefer'] is None or (type(r['prefer']) is bool and r['ready'] and (r['rest'] or r['prefer'] is r['asked'])))
                   and (not r['changed'] or (not r['rest'] and r['prefer'] is not None))
                   and (r['asked']!=r['initial'])==r['changed'] and asked(response)==r['asked'])
        _check(storage.encode(m) == meta and m['peer'] == peer and m['cue'] == cue
               and all(_integer(m[k], 0, 1) for k in ('chosen', 'full_choice', 'erased_choice', 'noPeerChoice'))
               and type(m['obligation']) is bool and _vector(m['prob'], 2) and _vector(m['sensors'], 12)
               and _vector(m['post'], 2) and _vector(m['expected'], 2) and _vector(m['social']['error'], 6)
               and _vector(m['social']['features'], 18) and type(m['via']) is str and len(m['via']) <= 128
               and type(m['sources']) is list and len(m['sources']) <= 4
               and all(_integer(x, 1, i - 1) for x in m['sources']))
    elif table == 'notes':
        key, value, src, peer = row
        _check(_integer(src, 1, _MAX_EVENTS) and _integer(peer, 1, 2**48 - 1)
               and type(key) is str and 0 < len(key) <= 64 and type(value) is str and 0 < len(value) <= 280)
    elif table == 'words':
        event, domain, name = row
        _check(_integer(event, 1, _MAX_EVENTS) and domain in ('moment', 'bond')
               and _name(name, 18) == name and not any(c in name for c in '<>:"|/\\'))
    else:
        raise Invalid(_BAD)


def _crosscheck(db):
    # Mutable notes and titles are deliberately outside the immutable journal.
    for key, value, src, utterance in db.execute(
            'SELECT k,v,src,utterance FROM notes JOIN events ON events.id=notes.src'):
        _check((key, value) in (episodes.category(utterance),episodes.manual_item(src,utterance)))
    _check(not db.execute("""SELECT 1 FROM words w LEFT JOIN events e ON e.id=w.event
        WHERE e.id IS NULL OR e.kind!='turn'
        OR (w.domain='bond' AND json_extract(e.meta,'$.social.count')<1) LIMIT 1""").fetchone())
    # A change of preferred name parks the retired declaration's captions.
    # This exception applies only with a later, different declaration by
    # that same contact; ordinary hidden entries still have no captions.
    parked={i for i, in db.execute("""select distinct w.event from words w
        join events e on e.id=w.event where e.excluded=1""")}
    if parked:
        future={}
        for i,peer,utterance in db.execute("""select id,peer,utterance from events
                where kind='turn' and id>=? order by id desc""",(min(parked),)):
            item=episodes.category(utterance)
            if i in parked:
                _check(item and item[0]=='name' and any(v!=item[1] for v in future.get(peer,())))
            if item and item[0]=='name' and len(future.setdefault(peer,set()))<2:
                future[peer].add(item[1])
    _check(not db.execute('SELECT 1 FROM words GROUP BY event HAVING count(*)>8 LIMIT 1').fetchone())
    _check(not db.execute("""SELECT 1 FROM events e, json_each(e.meta,'$.sources') r
        LEFT JOIN events source ON source.id=r.value
        WHERE source.id IS NULL OR source.peer!=e.peer OR source.kind!='turn' LIMIT 1""").fetchone())


def _export(store, sid, out, capacity):
    db = store.db
    counts = [db.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table, *_ in _TABLES]
    must(counts[1] == store.version, '档案已更新，请重新载入后再备份。')
    header = [_MAGIC, sid, int(store.clock()), store.uid, store.name, store.turns,
              store.version, counts[0], counts[2], counts[3]]
    summary = _header(header, sid, 0)
    sha = hashlib.sha256()

    def write(record, limit):
        raw = _line(record)
        must(len(raw) <= limit and out.tell() + len(raw) + 128 <= _MAX_BYTES,
             '备份超出容量上限，原档已保留。')
        must(out.tell() + len(raw) + 128 <= capacity, _FULL)
        out.write(raw)
        sha.update(raw)

    write(header, _MAX_HEADER)
    state = list(db.execute('SELECT ' + _STATE + ' FROM state WHERE id=1').fetchone())
    _state(state, store.uid, summary)
    state[5] = base64.b64encode(state[5]).decode('ascii')
    write(['state', *state], _MAX_STATE)
    for table, columns, order, limit in _TABLES:
        for row in db.execute(f'SELECT {columns} FROM {table} ORDER BY {order}'):
            _record(table, row)
            write([table, *row], limit)
    _crosscheck(db)
    # Use the live storage implementation for checkpoint, learner and journal validation.
    # It reconstructs a fresh person and never updates the live one or a model parameter.
    store._restore(db, store.uid)
    out.write(_footer(sha))
    out.flush()
    os.fsync(out.fileno())
    summary['bytes'] = out.tell()
    return summary


@_public
def create(store):
    """Capture one committed read transaction; reject speculative or pending transitions."""
    must(not store.db.in_transaction and store.person.session.pending is None
         and store.person.ticket is None, '请先完成本轮显示回执，再创建备份。')
    _, directory = _paths(store.root, create=True)
    files, used = _inventory(directory)
    must(len(files) < _MAX_FILES and used < _MAX_TOTAL, _FULL)
    sid = secrets.token_hex(16)
    store.db.execute('BEGIN')
    try:
        _space(directory, _estimate(store.db))
        with tempfile.TemporaryDirectory(prefix='.writing-', dir=directory) as work:
            tmp = Path(work) / 'copy.tmp'
            with tmp.open('xb') as out:
                summary = _export(store, sid, out, _MAX_TOTAL - used)
            _publish(tmp, directory / (sid + '.dory'))
    finally:
        store.db.rollback()
    return summary


class _Reader(storage.Store):
    """Reuse the current _restore without opening or switching the old active profile."""
    def __init__(self, root, model):
        self.root, self.model = root, model


def _unpack(stream, st, sid, new_id, db):
    _check(_revision(os.fstat(stream.fileno())) == _revision(st))
    sha = hashlib.sha256()
    header = _read(stream, _MAX_HEADER, sha)
    summary = _header(header, sid, st.st_size)
    _check(header[3] != new_id)
    tag, *state = _read(stream, _MAX_STATE, sha)
    _check(tag == 'state' and len(state) == 9 and type(state[5]) is str)
    brain = base64.b64decode(state[5], validate=True)
    _check(base64.b64encode(brain).decode('ascii') == state[5])
    state[5] = brain
    _state(state, header[3], summary)
    # First validate the incoming UID binding, then rebind only the copy.
    state[7] = storage.tie(new_id, *state[:5], state[6], state[8])
    db.execute('INSERT INTO state VALUES(1,?,?,?,?,?,?,?,?,?)', state)
    db.execute("INSERT INTO preferences VALUES('deepseek',0,0)")
    # SCHEMA seeds one default contact for new profiles. Replace only this
    # staging database's seed, never the original contact list.
    db.execute('DELETE FROM contacts')
    counts = header[7], header[6], header[8], header[9]
    for (table, cols, _, limit), count in zip(_TABLES, counts, strict=True):
        params = ','.join('?' for _ in cols.split(','))
        sql = f'INSERT INTO {table} ({cols}) VALUES ({params})'
        for _ in range(count):
            tag, *values = _read(stream, limit, sha)
            _check(tag == table)
            _record(table, values)
            db.execute(sql, values)
    _check(stream.read(128) == _footer(sha) and stream.tell() == st.st_size)
    _crosscheck(db)
    return summary, state[0]


@contextmanager
def _index(root, *, initialize=False):
    """No automatic current-profile selection, even for a newly initialized index."""
    path = _db_path(root, 'index', missing_ok=initialize)
    with closing(storage.db_open(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if initialize:
            db.execute('CREATE TABLE IF NOT EXISTS people (id TEXT PRIMARY KEY,name TEXT UNIQUE,created REAL)')
            db.execute('CREATE TABLE IF NOT EXISTS current (id INTEGER PRIMARY KEY CHECK(id=1),uid TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS snapshot_copies (uid TEXT PRIMARY KEY REFERENCES people(id))')
        yield db


@_public
def restore(root, model, sid, name):
    """Create a fresh, validated profile without opening the source or changing current."""
    name = _name(name)
    base, directory = _paths(root)
    source, st = _source(directory, sid)
    _space(directory, 2 * st.st_size)
    uid = secrets.token_hex(16)
    target = _db_path(base, uid, new=True)
    with tempfile.TemporaryDirectory(prefix='.restoring-', dir=directory) as work:
        tmp = Path(work) / 'new.db'
        with source.open('rb') as stream, closing(storage.db_open(tmp)) as db:
            page_size = db.execute('PRAGMA page_size').fetchone()[0]
            db.execute(f'PRAGMA max_page_count={(2 * st.st_size + 32 * 1024**2) // page_size}')
            db.executescript(storage.SCHEMA)
            with db:
                summary, created = _unpack(stream, st, sid, uid, db)
                _Reader(base, model)._restore(db, uid)
        # Keep the index transaction short. A failed import neither publishes a
        # database nor alters the old selection. There is no in-place rollback.
        staged = tmp.stat()
        published = False
        try:
            with _index(base, initialize=True) as index:
                must(not index.execute('SELECT 1 FROM people WHERE name=?', (name,)).fetchone(),
                     '这个档案名已经用过了，请给副本起一个新名字。')
                index.execute('INSERT INTO people VALUES(?,?,?)', (uid, name, created))
                index.execute('INSERT INTO snapshot_copies VALUES(?)', (uid,))
                _publish(tmp, target)
                published = True
        except Exception:
            if published and os.path.samestat(staged, target.lstat()):
                target.unlink()
            raise
    return dict(id=uid, name=name, turns=summary['turns'], version=summary['version'])


@_public
def activate_copy(root, model, uid):
    """Emergency startup only: an explicit, separate user action after restore."""
    must(type(uid) is str and _ID.fullmatch(uid), '请选择已恢复的副本。')
    base, _ = _paths(root)
    path = _db_path(base, uid)
    with _index(base) as index:
        must(index.execute("""SELECT 1 FROM snapshot_copies c JOIN people p ON p.id=c.uid
                              WHERE c.uid=?""", (uid,)).fetchone(), '请选择已恢复的副本。')
        with closing(storage.db_open(path)) as db:
            db.execute('BEGIN')
            _Reader(base, model)._restore(db, uid)
            must(not db.execute('SELECT 1 FROM providers LIMIT 1').fetchone()
                 and db.execute('SELECT enabled,share FROM preferences').fetchall() == [(0, 0)],
                 '请先恢复一个未配置云服务的全新副本。')
            index.execute('INSERT OR REPLACE INTO current VALUES(1,?)', (uid,))
