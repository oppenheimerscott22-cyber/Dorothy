"""Five-year local growth projection on synthetic private receipts only.

This is a database/adaptation load and recovery test. It does not run the
40M model or measure endpoint/UI latency. No volatile index is persisted.
"""
import argparse
import json
from pathlib import Path
from statistics import median
import sqlite3
import sys
from time import perf_counter
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_atlas import fixture, BASE
from atlas import Atlas, DAY
from personal_growth import Growth
import growth_state


def source(i, k):
    chars = "月风蓝霁落灯南港赤青岚江晚海雪云树柳鹿枫杉雾春夏秋冬竹沙岛屿峡湾"
    place = "".join(chars[(i*3917//(len(chars)**j))%len(chars)] for j in range(4))
    m = dict(sensors=[.5,.51+k*.01,.5,.53-k*.02]+[.5]*8,post=[.50,.50],peer=1,
             obligation=False,chosen=k,prob=[.5,.5],creditKind="local",expected=[0.,0.],
             v2=dict(base=[0.,0.],h=[(i*743)%14000-7000]*24,n=0,gain=0.,recent=.5,
                     shift=0.,without=.5,other=k,beforeLag=.5,preChoice=k))
    return f"今天在{place}的湖边走了很久。", json.dumps(m,separators=(",",":"))


def run(n):
    db=sqlite3.connect(":memory:")
    fixture(db)
    store=SimpleNamespace(uid="synthetic",db=db,version=n,active=True,
                          person=SimpleNamespace(adapter=SimpleNamespace(controls={})))
    memory,book=Atlas(),Growth()
    insert="insert into events(ts,utterance,meta) values(?,?,?)"
    db.executemany(insert,((BASE+DAY*1826*i/n,*source(i,i%2)) for i in range(n)))
    db.commit()
    start=perf_counter()
    idx=memory.sync(db,store.uid,1,store.version)
    split=perf_counter()
    first=book.summary(memory,store,1)
    cold=perf_counter()-split
    assert first["pairs"]==n-1 and first["latest"]==[n-1,n]
    db.execute("create table contacts(id integer primary key)")
    db.execute("insert into contacts values(1)")
    with db:
        assert growth_state.write(db,book.view,book.key)
    size=db.execute("select length(body) from v2_weights").fetchone()[0]
    memory.clear()
    book.clear()
    start_warm=perf_counter()
    idx=memory.sync(db,store.uid,1,store.version)
    weight_start=perf_counter()
    assert book.summary(memory,store,1)==first and book.view.saved==n-1
    restored=perf_counter()
    times=[]
    for i in range(n,n+40):
        t=BASE+DAY*1826+(i-n)*DAY/20
        db.execute(insert,(t,*source(i,i%2)))
        db.execute("update active set peer=1")
        store.version+=1
        t=perf_counter()
        result=book.summary(memory,store,1)
        times.append((perf_counter()-t)*1000)
        assert memory.index is idx and result["pairs"]==i
    db.execute("update events set excluded=1 where id=2")
    t=perf_counter()
    revised=book.summary(memory,store,1)
    assert revised["pairs"]==result["pairs"]-2 and memory.index is not idx
    assert book.view.saved==0
    removed=perf_counter()-t
    db.execute("update events set excluded=0 where id=2")
    assert book.summary(memory,store,1)==result and book.view.saved==n-1
    db.close()
    print(json.dumps(dict(synthetic_rows=n,days=1826,atlas_s=round(split-start,3),
         fit_s=round(cold,3),warm_median_ms=round(median(times),3),
         warm_p95_ms=round(sorted(times)[37],3),remove_s=round(removed,3),
         weight_restore_s=round(restored-weight_start,3),resume_with_index_s=round(restored-start_warm,3),
         checkpoint_bytes=size,exact_restoration=True,chronological_pairs=first["pairs"])))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--rows",type=int,default=1000)
    args=p.parse_args()
    if not 300<=args.rows<=36520:
        p.error("300 to 36520 rows")
    run(args.rows)
