"""Repeatable CPU-only synthetic projection test. No model run, contacts or live profiles."""
import argparse
import json
from pathlib import Path
import sqlite3
import statistics
import sys
from time import perf_counter

sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_atlas import fixture, BASE
from atlas import Atlas, DAY, features


def sample(n):
    # Deliberately share fragments across many days to exercise posting caps.
    chars="月风蓝霁落灯南港赤青岚江晚海雪云树柳鹿枫杉雾春夏秋冬竹沙岛屿峡湾"
    def word(i):
        return "".join(chars[(i//(len(chars)**j))%len(chars)] for j in range(4))
    for i in range(n):
        offset=max(1,i*1825/n)
        yield (BASE+offset*DAY, f"第{i}次去{word(i*104729)}，看见{word(i*3917)}，留下了{word(i*3919)}的记录。")


def bench(n):
    db=sqlite3.connect(":memory:")
    fixture(db)
    db.execute("insert into events(ts,utterance,pinned) values(?,?,1)",(BASE,"第一次在银杏巷买了铜制望远镜"))
    db.executemany("insert into events(ts,utterance) values(?,?)",sample(n))
    now=BASE+1826*DAY
    db.execute("insert into events(ts,utterance) values(?,?)",(now,"在银杏巷修好了那架铜制望远镜"))
    db.commit()
    start=perf_counter()
    cache=Atlas()
    idx=cache.sync(db,"fixture",1,n+2)
    cold=perf_counter()-start
    assert len(idx.nodes)==n+2 and idx.nodes[1].id==1 and idx.strength(1,now)>0
    q=features("银杏巷的铜制望远镜")
    assert {i for _,i in idx.matches(q,now)[:2]}=={1,n+2}
    timings=[]
    for i in range(25):
        start=perf_counter()
        assert cache.sync(db,"fixture",1,n+2) is idx
        idx.matches(q,now)
        timings.append((perf_counter()-start)*1000)
    start=perf_counter()
    result=idx.page(db,{"mode":"all","query":"银杏巷","offset":0},now)
    page=(perf_counter()-start)*1000
    assert {x["id"] for x in result["items"]}=={1,n+2}
    if n>=10_000:
        assert result["counts"]["strong"]==2 and result["counts"]["faded"]>n*.75
    db.execute("update events set excluded=1,pinned=0 where id=1")
    assert 1 not in cache.sync(db,"fixture",1,n+2).nodes
    db.close()
    print(json.dumps(dict(synthetic_turns=n+2,days=1826,cold_s=round(cold,3),warm_median_ms=round(statistics.median(timings),3),
                          warm_p95_ms=round(sorted(timings)[23],3),page_ms=round(page,2),
                          strong=result["counts"]["strong"],faded=result["counts"]["faded"],
                          earliest_and_latest_found=True,removed_source_absent=True)))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--rows",type=int,default=10_000)
    args=p.parse_args()
    if not 1<=args.rows<=100_000:
        p.error("1 to 100000 rows")
    bench(args.rows)
