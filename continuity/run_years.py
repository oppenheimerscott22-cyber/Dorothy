"""Synthetic recall benchmark, NOT learning, accuracy or real-life retention."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import statistics
import sys
import tempfile
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import timeline


YEARS = range(2020, 2025)
PER_YEAR = 100_000
COUNT = len(YEARS) * PER_YEAR


def events():
    for year in YEARS:
        start = datetime(year, 1, 1, 12).timestamp()
        span = datetime(year, 12, 31, 12).timestamp() - start
        for index in range(PER_YEAR):
            eid = (year - YEARS.start) * PER_YEAR + index + 1
            ts = start + index * span / PER_YEAR
            n = index % 100
            peer = 2 if 1 <= n <= 15 else 1
            kind = "sleep" if n == 16 else "turn"
            excluded = int(n == 17)
            if peer == 2 or excluded or kind != "turn":
                text = "未公开的散步记录"
            elif eid == 1:
                text = "远处有很多树，" * 40 + "蓝色旧船票"
            elif n < 40 or eid > COUNT - 1000:
                text = f"散步时经过了小桥 {eid}"
            else:
                text = f"今天读完一本书 {eid}"
            yield eid, ts, text, "仅回复", kind, excluded, peer


def measure(db, term):
    elapsed = []
    for _ in range(3):
        then = time.perf_counter()
        rows = timeline.find(db, 1, term)
        elapsed.append((time.perf_counter() - then) * 1000)
        if rows != sorted(rows, reverse=True) or any(len(r[2]) > 160 for r in rows):
            raise RuntimeError("ordering or excerpt limit")
    return rows, round(statistics.median(elapsed), 1)


def main():
    with tempfile.TemporaryDirectory(prefix="Dorothy-years-") as root:
        path = Path(root).resolve() / "synthetic.db"
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE contacts(id INTEGER PRIMARY KEY, active INTEGER);
                INSERT INTO contacts VALUES (1,1),(2,0);
                CREATE TABLE events(id INTEGER PRIMARY KEY, ts REAL, utterance TEXT,
                                    response TEXT, kind TEXT, excluded INTEGER, peer INTEGER);
                CREATE INDEX context_stream ON events(peer,kind,id);
                CREATE INDEX history ON events(kind,id);
            """)
            with db:
                db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?)", events())
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("SELECT count(*) FROM events").fetchone()[0] != COUNT:
                raise RuntimeError("incomplete fixture")
            old, old_ms = measure(db, "蓝色旧船票")
            common, common_ms = measure(db, "散步")
            hidden, hidden_ms = measure(db, "未公开")
            recent, recent_ms = measure(db, "")
            years = sorted({datetime.fromtimestamp(row[0]).year for row in common})
            if len(old) != 1 or old[0][1] != 1 or "蓝色旧船票" not in old[0][2]:
                raise RuntimeError("earliest quotation missed")
            if len(common) != 12 or years != list(YEARS) or common[0][1] != COUNT:
                raise RuntimeError("recent repeats displaced older years")
            if hidden or timeline.find(db, 2, "散步") or len(recent) != 5:
                raise RuntimeError("scope or recent fallback")
            print(json.dumps(dict(synthetic=True, events=COUNT, years=years, common=len(common),
                                  old_id=old[0][1], hidden_hits=len(hidden), recent=len(recent),
                                  median_ms_of_3=dict(old=old_ms, common=common_ms,
                                                      hidden=hidden_ms, recent=recent_ms))))


if __name__ == "__main__":
    main()
