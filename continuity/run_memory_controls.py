"""Regression on a packaged engine and its UTF-8 IPC. Fresh, synthetic profiles only.

Usage: <app>/runtime/python.exe -I -B -X utf8 run_memory_controls.py <app>
"""
from contextlib import ExitStack
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def offline(event, _args):
    if event.startswith("socket.") and event != "socket.gethostname":
        raise AssertionError("unexpected network operation: " + event)


def pipe(app, root, requests):
    """Run the real IPC entry point, including its own model verification and shutdown."""
    bootstrap = """import runpy,sys
sys.path.insert(0,sys.argv.pop(1))
from run_memory_controls import offline
sys.path.pop(0)
sys.addaudithook(offline)
sys.argv=sys.argv[1:]
runpy.run_path(sys.argv[0],run_name='__main__')
"""
    cmd = [sys.executable, "-I", "-B", "-X", "utf8", "-c", bootstrap,
           str(Path(__file__).resolve().parent), str(app/"engine"/"ipc.py"), "--data", str(root)]
    transcript = "".join(json.dumps(r, ensure_ascii=False)+"\n" for r in requests)
    proc = subprocess.run(cmd, input=transcript, text=True, encoding="utf8", capture_output=True,
                          cwd=root, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert proc.returncode == 0, proc.stderr
    replies = [json.loads(line) for line in proc.stdout.splitlines()]
    assert len(replies) == len(requests) and not any(r.get("fatal") for r in replies)
    return replies


def run(app):
    if not __debug__:
        raise RuntimeError("Tests require assertions. Remove -O/-OO.")
    sys.addaudithook(offline)
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    sys.path.insert(0, str(app/"engine"))
    import ipc, core, encounter
    from providers import Invalid
    from local_cpu import open_model
    assert all(Path(m.__file__).parent == app/"engine" for m in (ipc, core, encounter))
    assert ipc.model_assets()["personal"]

    def no_service(*_a, **_kw):
        raise AssertionError("unexpected external service")

    clock = [1728123400.]
    rejected = 0
    with tempfile.TemporaryDirectory(prefix="Dorothy-memory-controls-") as tmp, ExitStack() as stack:
        os.environ["LOCALAPPDATA"] = tmp
        root = Path(tmp)/"local"
        model = open_model()

        def open_book():
            book = core.Desktop(root, model, clock=lambda: clock[0], transport=no_service, active=True)
            assert not book.settings()["enable"]
            return book

        d = open_book()
        stack.callback(lambda: d.close() if d is not None else None)

        def owner():
            return {"uid": d.store.uid, "peer": encounter.active_id(d.db)}

        def talk(text):
            draft = d.begin(text, uniform=.5)["draft"]
            d.confirm(draft["token"], core.checksum(draft["reply"]))
            clock[0] += 60.

        def care(kind):
            d.handle(dict(op="care", kind=kind))
            clock[0] += 60.
            assert d.store.body.asleep == (kind == "sleep")

        def pairs():
            state = d.growth.summary(d.atlas, d.store, owner()["peer"])
            return (state["pairs"], state["network"]["pairs"], state["consolidation"]["pairs"])

        def history():
            return d.handle(dict(op="history", filter="chat", **owner()))["items"]

        def stamp():
            return d.db.total_changes, d.store.version, asdict(d.store.body), owner(), history(), pairs()

        def blocked(request):
            nonlocal rejected
            before = stamp()
            try:
                d.handle(request)
            except Invalid:
                rejected += 1
            else:
                raise AssertionError(("accepted stale/sleeping request", request["op"], request.get("kind")))
            assert stamp() == before, "a rejected request changed committed state or replay"

        for text in ("我在竹林里看见漂浮的蒲公英。", "落日照在远处的湖面旁。", "夕阳下有三两只鸟划过天际。"):
            talk(text)
        first = owner()
        assert first["peer"] == 1 and pairs() == (2, 2, 2)
        edit = dict(op="edit", id=2, kind="exclude")
        label = dict(op="label", id=2, domain="moment", name="合成标记")
        # Legacy in-process callers still work when awake, unlike ownerless IPC writes.
        d.handle(edit)
        assert pairs() == (0, 0, 0)
        d.handle(dict(edit, kind="include", **first))
        d.handle(dict(edit, kind="pin", **first))
        d.handle(label)
        assert pairs() == (2, 2, 2) and history()[1]["pinned"] and history()[1]["labels"]
        for bad in ({"uid": first["uid"]}, {"peer": 1}, dict(first, peer=True), dict(first, peer=2),
                    dict(first, uid="wrong-profile")):
            for request in (edit, dict(label, remove=True), {"op": "history"}):
                blocked(dict(request, **bad))

        pause = dict(op="growth", action="pause", version=d.store.version, **first)
        assert d.handle(pause)["state"]["adaptation"]["paused"]
        care("sleep")
        for scope in ({}, first):
            for kind in ("pin", "unpin", "exclude", "include"):
                blocked(dict(edit, kind=kind, **scope))
            for change in (dict(label, name="新描述"), dict(label, remove=True)):
                blocked(dict(change, **scope))
        blocked(dict(op="atlas", **first))
        blocked(dict(pause, action="resume", version=d.store.version))
        assert len(history()) == 3 and d.handle({"op": "history"})["items"]
        original = history(), pairs(), asdict(d.store.body)
        saved = d.handle(dict(op="archive", action="save"))["saved"]
        assert d.handle(dict(op="archive", action="list"))["copies"]
        copy = d.handle(dict(op="archive", action="restore", id=saved["id"], name="合成副本"))["added"]
        assert owner() == first and d.store.body.asleep
        d.close()
        d = open_book()
        assert (history(), pairs(), asdict(d.store.body)) == original
        blocked(edit)
        blocked(label)

        # A restored copy has the same contact and event numbers but a new profile ID.
        d.handle(dict(op="select", id=copy["id"]))
        assert d.store.body.asleep and owner() == dict(first, uid=copy["id"]) and history() == original[0]
        care("wake")
        for req in (edit, dict(label, remove=True), {"op": "history"}):
            blocked(dict(req, **first))
        assert d.handle(dict(pause, action="resume", version=d.store.version, **owner()))["state"]["adaptation"]["paused"] is False
        d.handle(dict(edit, **owner()))
        assert pairs() == (0, 0, 0)
        d.handle(dict(edit, kind="include", **owner()))
        assert pairs() == (2, 2, 2)
        d.handle(dict(op="contact", kind="add", name="合成乙"))
        second = owner()
        assert second["peer"] != first["peer"] and not history()
        talk("新画布上有一条细细的小路。")
        foreign = dict(first, uid=copy["id"])
        for req in (edit, label):
            blocked(dict(req, **second))  # right scope, foreign event
            blocked(dict(req, id=history()[0]["id"], **foreign))  # right event, stale scope
        d.handle(dict(op="select", id=first["uid"]))
        assert (history(), pairs(), asdict(d.store.body)) == original
        d.close()
        d = None

        # Missing identifiers, stale profile/contact and asleep writes are nonfatal;
        # history, archive listing, wake, scoped writes and shutdown still succeed.
        requests = {
            "hello": {"op": "hello"},
            "before": dict(op="history", filter="chat", **first),
            "sleeping_edit": dict(edit, **first),
            "sleeping_label": dict(label, remove=True, **first),
            "list": dict(op="archive", action="list"),
            "wake": dict(op="care", kind="wake"),
            "ownerless_edit": edit,
            "ownerless_label": dict(label, remove=True),
            "foreign_label": dict(label, remove=True, **foreign),
            "bool_peer": dict(edit, **dict(first, peer=True)),
            "foreign_edit": dict(edit, **dict(first, peer=2)),
            "remove": dict(label, remove=True, **first),
            "unpin": dict(edit, kind="unpin", **first),
            "after": dict(op="history", filter="chat", **first),
            "sleep": dict(op="care", kind="sleep"),
            "shutdown": {"op": "shutdown"},
        }
        replies = dict(zip(requests, pipe(app, root, requests.values()), strict=True))
        failures = {k for k, r in replies.items() if not r["ok"]}
        assert failures == {"sleeping_edit", "sleeping_label", "ownerless_edit", "ownerless_label",
                            "foreign_label", "bool_peer", "foreign_edit"}, failures
        assert replies["hello"]["state"]["body"]["asleep"] and replies["before"]["items"] == original[0]
        assert replies["list"]["copies"] and not replies["wake"]["state"]["body"]["asleep"]
        row = replies["after"]["items"][1]
        assert not row["pinned"] and not row["excluded"] and not row["labels"]
        assert replies["sleep"]["state"]["body"]["asleep"]
        clock[0] = time.time()  # the actual IPC process used the host clock
        d = open_book()
        assert d.store.body.asleep and history() == replies["after"]["items"] and pairs() == original[1]
        assert d.growth.summary(d.atlas, d.store, first["peer"])["paused"]
        blocked(dict(edit, **first))
        blocked(dict(label, **first))
        return dict(ok=True, direct_rejections=rejected, pipe_requests=len(requests),
                    pipe_rejections=len(failures), pairs_before_after=[original[1], pairs()],
                    cross_profile=True, cross_peer=True, sleep_backup_restore=True)


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]).resolve()), ensure_ascii=False))
