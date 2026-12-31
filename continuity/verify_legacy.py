"""Run the historic 1.4 assertions with a current engine in a clean directory.

Five fixture suites instantiate bare SQLite memory connections and mini schemas
instead of going through storage.db_open and Atlas.recall. Bring that setup,
not the production code or expected answers, forward. Nothing is edited in
the checkout or in the installation. See GROWTH_FOLLOWUP.md.
"""
from pathlib import Path
import ast
import os
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "Dorothy" / "tests"
FIXTURES = ("context_presence", "dialogue", "intent", "providers", "recall_routes")

# Embedded in test copies, never bundled into the app or installed in sqlite3.
SCOPED = """
class AtlasMemoryFixture(sqlite3.Connection):
    _seen_changes = -1

    def _index(self):
        from atlas import Index
        import json
        if self._seen_changes == self.total_changes:
            return
        names = {r[1] for r in super().execute('pragma table_info(current_events)')}
        if not names:
            return
        fields = ['id', 'utterance']
        for name, default in [('ts','0.'),('pinned','0'),('cycles','0'),('meta',"'{}'")]:
            fields.append(name if name in names else default)
        rows = super().execute('select '+','.join(fields)+
            " from current_events where kind='turn' and excluded=0 order by id").fetchall()
        idx = Index()
        def events():
            for i, raw, ts, pin, cycles, meta in rows:
                m = json.loads(meta)
                yield (i, ts, raw, pin, cycles, m.get('channel'), m.get('channelProof'),
                       m.get('atlasRevises'), m.get('atlasField'))
        idx.extend(events())
        now = max((r[2] for r in rows),default=0.)
        def allowed(i):
            return int(idx.strength(i, now) > 0.)
        def share(i):
            return int(allowed(i) and idx.nodes[i].channel is None and not idx.nodes[i].revised)
        self.create_function('atlas_ok',1,allowed)
        self.create_function('atlas_share',1,share)
        self._seen_changes = self.total_changes

    def set_authorizer(self, callback):
        if callback is not None:
            self._index()  # initialize before entering read-only composition
        return super().set_authorizer(callback)

    def execute(self, sql, *args):
        if 'atlas_ok(' in sql or 'atlas_share(' in sql:
            self._index()
        return super().execute(sql, *args)
"""


def assertions(text):
    nodes = (x for x in ast.walk(ast.parse(text)) if
             isinstance(x, ast.Assert) or
             (isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute)
              and x.func.attr.startswith(("assert","fail","skip"))))
    return sorted(ast.dump(x) for x in nodes)


def adapt(folder):
    for suite in FIXTURES:
        path = folder / ("test_"+suite+".py")
        original = path.read_text("utf8")
        assert original.count("import sqlite3") == 1
        assert original.count("self.db = sqlite3.connect(':memory:'") == 1
        code = original.replace("import sqlite3", "import sqlite3\n"+SCOPED).replace(
            "self.db = sqlite3.connect(':memory:'", "self.db = sqlite3.connect(':memory:', factory=AtlasMemoryFixture")
        if suite == "providers":
            marker = "CREATE VIEW current_events AS SELECT * FROM events WHERE peer=1;"
            assert code.count(marker) == 1
            code = code.replace(marker,"ALTER TABLE events ADD COLUMN meta TEXT NOT NULL DEFAULT '{}';\n            "+marker)
        if suite == "dialogue":
            marker = "def authorize(op, table, column, database, source):"
            assert code.count(marker) == 1
            code = code.replace(marker,marker+
                "\n            if op == sqlite3.SQLITE_FUNCTION and column == 'atlas_ok':\n"
                "                return sqlite3.SQLITE_OK")
        assert assertions(code) == assertions(original)
        path.write_text(code,encoding="utf8")


def run(app, focused=False):
    assert (app/"version.txt").read_text("ascii").strip() in ("v2.0.1","v2.2.0","v2.4.0")
    with tempfile.TemporaryDirectory(prefix="Dorothy-compat-") as tmp:
        root = Path(tmp)/"copy"
        for name in ("engine", "model"):
            shutil.copytree(app/name,root/name)
        shutil.copytree(BASE,root/"tests")
        adapt(root/"tests")
        targets = (["test_"+k+".py" for k in FIXTURES] if focused else ["run_all.py"])
        env = dict(os.environ,LOCALAPPDATA=tmp,TEMP=tmp,TMP=tmp,OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="2")
        for f in targets:
            print("Isolated legacy checks:",f,flush=True)
            subprocess.run([app/"runtime/python.exe","-I","-B","-X","utf8","-W","error",root/"tests"/f],
                           cwd=root,env=env,check=True,timeout=2400)


if __name__=="__main__":
    if not __debug__ or len(sys.argv) not in (2,3) or (len(sys.argv)==3 and sys.argv[2]!="--focused"):
        raise SystemExit("Pass a v2.0.1 / 2.2.0 / 2.4.0 desktop directory and optional --focused")
    run(Path(sys.argv[1]).resolve(strict=True),len(sys.argv)==3)
