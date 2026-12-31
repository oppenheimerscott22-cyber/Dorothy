"""Disposable numerical checkpoints for personal readouts, inside the profile DB.

The event journal is authoritative. Restore checks the exact visible prefix,
including eligibility determined by later revisions/templates. No executable
serialization, foreign snapshot import, credentials or transcript copies.
"""
import base64
import hashlib
import json
import math
import sqlite3
import struct

import numpy as np
from experience_net import ExperienceNet
from self_study import Study
from consolidation import Consolidation
from situated import valid_extras

FORMAT = "v2.4/2404.1"
FIRST, STRIDE, MAX_ROWS, MAX_BYTES = 16, 128, 500_000, 800_000
ARRAYS = ("gram", "cross", "weights", "skip", "hidden", "loss", "mass", "means", "m2")
FIELDS = ("count", "counts", "days", "last_day", "segment", "breaks", "contrary", "watch", "trace")
SCHEMA = """create table if not exists v2_weights (
    peer integer primary key references contacts(id), cutoff integer not null,
    body blob not null, fingerprint text not null)"""


def exists(db):
    return db.execute("select 1 from sqlite_master where type='table' and name='v2_weights'").fetchone() is not None


def drop(db, peer):
    if exists(db):
        db.execute("delete from v2_weights where peer=?", (peer,))


def stamp(digest, row, visible):
    i, t, text, raw = row
    text, raw = text.encode('utf8'), (b"\0wake" if raw is None else raw.encode('utf8'))
    digest.update(struct.pack("<Qd?II",i,t,visible,len(text),len(raw)))
    digest.update(text)
    digest.update(raw)


def _binary(raw):
    return base64.b64encode(raw).decode('ascii')


def _bytes(value):
    return base64.b64decode(value, validate=True)


def encode(value):
    return json.dumps(value,ensure_ascii=True,allow_nan=False,separators=(',',':')).encode('ascii')


def _finger(scope, n, prefix, raw):
    return hashlib.sha256(encode([FORMAT,scope,n,prefix.hexdigest()])+raw).hexdigest()


def payload(book):
    h=book.heads
    arrays={k:_binary(getattr(h,k).astype('<f8',copy=False).tobytes()) for k in ARRAYS}
    data=dict(fields={k:getattr(h,k) for k in FIELDS}, arrays=arrays,
              flags=_binary(np.packbits(np.frombuffer(book.flags, dtype=np.uint8)).tobytes()),
              rows=book.scanned, daily=book.daily, latest=book.latest, legacy=book.legacy,
              runs=list(book.runs), errors=list(book.errors), net=book.net.dump(),
              study=book.study.dump(), rest=book.sleep.dump(), unordered=book.out_of_order)
    return encode(data)


def write(db, book, scope):
    """Called only inside the receipt transaction. Captures the prefix BEFORE the new event."""
    n=book.heads.count
    if (n<FIRST or (book.saved and n<book.saved+STRIDE) or
            not book.cursor or book.scanned>MAX_ROWS):
        return False
    if not db.in_transaction:
        raise ValueError("a growth checkpoint needs the original transaction")
    body=payload(book)
    if len(body)>MAX_BYTES:
        return False
    signature=_finger(scope,book.cursor,book.digest,body)
    db.execute("savepoint own_weights")
    try:
        db.execute(SCHEMA)
        db.execute("insert or replace into v2_weights(peer,cutoff,body,fingerprint) values(?,?,?,?)",
                   (scope[1],book.cursor,body,signature))
        db.execute("release own_weights")
    except sqlite3.Error:
        if not db.in_transaction:
            raise  # the journal transaction itself failed; never hide it
        db.execute("rollback to own_weights")
        db.execute("release own_weights")
        return False
    book.saved=n
    return True


def _check(condition):
    if not condition:
        raise ValueError("stale personal projection")


def _natural(x,n):
    return type(x) is int and 0<=x<=n


def _number(x):
    return type(x) in (int,float) and math.isfinite(x)


def _heads(h,data,n):
    _check(set(data["arrays"])==set(ARRAYS) and set(data["fields"])==set(FIELDS))
    for key in ARRAYS:
        arr=getattr(h,key)
        buf=_bytes(data["arrays"][key])
        _check(len(buf)==arr.nbytes)
        # solve() returns C-contiguous tensors. Restore that layout as well
        # as the scalar bytes to keep summation order exactly reproducible.
        arr=np.frombuffer(buf,dtype="<f8").reshape(arr.shape).copy(order="C")
        setattr(h,key,arr)
        _check(np.isfinite(arr).all() and np.max(np.abs(arr))<1.e9)
    for key in FIELDS:
        setattr(h,key,data["fields"][key])
    _check(_natural(h.count,n) and h.count>=FIRST and len(h.counts)==2
           and all(_natural(i,h.count) for i in h.counts) and sum(h.counts)==h.count
           and 1<=h.days<=h.count and type(h.last_day) is int and _natural(h.segment,h.count)
           and _natural(h.breaks,h.count) and _natural(h.contrary,2)
           and (h.watch is None or _natural(h.watch,5))
           and len(h.trace)==min(h.count,24) and all(_number(x) and 0.<=x<=1. for x in h.trace))
    _check((h.mass>=0).all() and (h.loss>=0).all()
           and np.array_equal(h.mass[-1],h.counts)
           and np.array_equal(h.gram,h.gram.transpose(0,2,1)))
    _check(h.trace[-1]==h.confidence()[0])


def _restore(db, book, scope, sql):
    if not exists(db):
        return False
    r=db.execute("""select cutoff,body,fingerprint from v2_weights where peer=?
                    and typeof(body)='blob' and length(body)<=?""",(scope[1],MAX_BYTES)).fetchone()
    if not r:
        return False
    end,body,signature=r
    _check(type(end) is int and scope[2]<end<=db.execute("select max(id) from events").fetchone()[0])
    # Regenerate the fingerprint from authoritative rows, not stored copies.
    # A changed admission mask anywhere before the cutoff invalidates the fit.
    query=sql.replace("order by id", "and id<=? order by id")
    prefix=hashlib.sha256()
    count=0
    for row in db.execute(query,(scope[2],end)):
        is_turn=row[3] is not None
        stamp(prefix,row,is_turn and book.allowed(row[0]))
        count+=int(is_turn)
    _check(count<=MAX_ROWS and signature==_finger(scope,end,prefix,body))
    data=json.loads(body)
    _check(count==data["rows"] and _natural(data["daily"],24))
    packed=_bytes(data["flags"])
    _check(len(packed)==(count+7)//8)
    bits=np.unpackbits(np.frombuffer(packed,dtype=np.uint8),count=count)
    # Restore de-duplication sets from the verified index only. No strings,
    # speaker IDs or channel credentials are kept inside a learned snapshot.
    j=-1
    for row in db.execute(query,(scope[2],end)):
        i,at,text,raw=row
        book.cursor=i
        if raw is None:
            continue  # already represented in rest, no turn or admission bit
        j+=1
        # Reconstruct explicit feedback and trials from the verified receipts
        # only. There is no serialized goal, phrase or extra journal to trust.
        marked = '"v22"' in raw or '"feedback24"' in raw
        m = json.loads(raw) if marked or bits[j] else None
        if marked and book.allowed(i):
            _check(valid_extras(m,text))
            if "feedback24" in m:
                _check(not bits[j])
                book.feedback(i,at,text,m)
            elif "v22" in m:
                _check(not book.special(i,at,text,m) or not bits[j])
        if bits[j]:
            _check(book.allowed(i) and valid_extras(m,text))
            node=book.index.nodes[i]
            _check(node.pattern not in book.seen)
            book.seen.add(node.pattern)
            if node.channel is not None:
                proof=m["channelProof"]
                _check(proof not in book.proofs)
                book.proofs.add(proof)
            book.mirror.act(i,at,m)
            book.context.action(i,at,m)
            if i==end:
                book.prev=book.frame(i,at,text,m)
    _check(book.cursor==end)
    book.clean=len(book.seen)
    book.flags=bytearray(bits.tobytes())
    book.scanned=count
    book.digest=prefix
    _heads(book.heads,data,book.clean-1)
    book.saved=book.heads.count
    book.latest=data["latest"]
    _check(len(book.latest)==2 and book.latest[0]+1==book.latest[1]<=end)
    book.legacy=data["legacy"]
    _check(_natural(book.legacy,book.saved))
    book.out_of_order=data["unordered"]
    _check(_natural(book.out_of_order,book.saved-book.legacy))
    book.net=ExperienceNet.restore(data["net"])
    _check(book.net.count==book.saved-book.legacy-book.out_of_order)
    book.study=Study.restore(data["study"],end,book.net.count)
    book.sleep=Consolidation.restore(data["rest"],end)
    _check(book.sleep.count<=book.net.count)
    book.daily=data["daily"]
    _check(len(data["runs"])<=64 and len(data["errors"])<=64)
    for run in data["runs"]:
        _check(set(run)=={"id","baseline","p","beforeLag","used","delta","flipped","lagFlip"}
               and _natural(run["id"],end) and all(type(run[k]) is bool for k in ("used","flipped","lagFlip"))
               and all(_number(run[k]) for k in ("baseline","p","beforeLag","delta")))
        book.runs.append(run)
    for pair in data["errors"]:
        _check(len(pair)==2 and all(_number(x) and x>=0. for x in pair))
        book.errors.append(pair)
    return True


def load(db, factory, scope, sql):
    trial=factory()
    try:
        if _restore(db,trial,scope,sql):
            return trial
    except (ValueError,KeyError,IndexError,TypeError,OverflowError,sqlite3.Error,RecursionError,struct.error):
        pass
    # Never continue with a partially decoded state. No writes on inspection.
    return factory()
