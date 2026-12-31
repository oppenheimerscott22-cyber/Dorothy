"""Check an actual 2.0.1/2.2.0 -> 2.4.0 upgrade using two packaged interpreters.

Pass two trusted portable program folders. No profile path is accepted. All
receipts, backup material and pause controls are synthetic and disposable.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
from unittest.mock import patch


def exercise(app, tmp, seed):
    assert __debug__ and tmp.parent == Path(tempfile.gettempdir()).resolve()
    assert tmp.name.startswith("Dorothy-version-pair-")
    assert Path(sys.executable).resolve().parent == app / "runtime"
    sys.path.insert(0, str(app / "engine"))
    import ipc, core, atlas, episodes
    from local_cpu import open_model
    from run_growth import sentence

    def fail(*args, **kw):
        raise AssertionError("unexpected network")

    class Calendar(datetime):
        @classmethod
        def fromtimestamp(cls, t, tz=None):
            return datetime.fromtimestamp(t, tz or timezone(timedelta(hours=8)))

    def checkpoint(d):
        row = d.db.execute("select fingerprint from v2_weights where peer=1").fetchone()
        assert row
        return row[0]

    def digest(d):
        events = d.db.execute("select id,ts,kind,utterance,response,meta from events order by id").fetchall()
        return hashlib.sha256(repr(events).encode()).hexdigest()

    with patch("socket.socket.connect",side_effect=fail), patch.object(atlas,"datetime",Calendar), \
            patch.object(episodes,"datetime",Calendar):
        assert Path(core.__file__).parent == app/"engine" and ipc.model_assets()["personal"]
        root = tmp / "test-only"
        file = tmp / "measured.json"
        if seed:
            assert not root.exists()
            now = [1712345600.]
        else:
            saved = json.loads(file.read_text("utf8"))
            now = [saved["clock"]]

        model = open_model()

        def open_test():
            return core.Desktop(root, model, clock=lambda:now[0], active=True, transport=fail)

        d = open_test()

        def show(action="show"):
            return d.handle(dict(op="growth", uid=d.store.uid, peer=1, version=d.store.version,
                                 action=action))["state"]["adaptation"]

        def speak(text, u=.42):
            draft = d.begin(text, uniform=u)["draft"]
            d.confirm(draft["token"], core.checksum(draft["reply"]))

        try:
            assert not d.settings()["enable"]
            if seed:
                rng = random.Random(42)
                for i in range(60):
                    long = rng.randrange(2)
                    speak(sentence(i, long), rng.random())
                    now[0] += 90 if long else 18000
                # One real 2.2 mark survives. New wording must not rewrite
                # an ordinary old message as a second feedback event.
                joint = (app/"version.txt").read_text("ascii").strip()=="v2.2.0"
                if joint:
                    speak("院子里那盏橙色的玻璃灯亮起来了。")
                    speak("你刚才理解错了。")
                    speak("你把我的意思听反了。")
                else:
                    speak("你刚才理解错了。")
                state = show("pause")
                assert state["pairs"] >= 48 and state["norm"] > 0 and state["paused"]
                assert ("network" in state)==joint
                if joint:
                    assert state["mirror"]["total"]==state["mirror"]["open"]==1
                record = dict(clock=now[0], old=state, checkpoint=checkpoint(d), journal=digest(d))
                file.write_text(json.dumps(record, allow_nan=False), "utf8")
                return

            state = show()
            assert saved["checkpoint"] == checkpoint(d) and saved["journal"] == digest(d)
            inherited=int("network" in saved["old"])
            assert state["paused"] and d.store.turns == 61+2*inherited
            assert all(state[k] == v for k,v in saved["old"].items())
            assert state["network"]["pairs"] == state["pairs"] and state["network"]["norm"] > 0.
            assert state["mirror"]["total"] == state["mirror"]["open"] == inherited
            assert state["context"]["private"]==0 and not state["consolidation"]["active"]
            assert d.growth.view.saved == 0  # incompatible cache rebuilt from the journal
            speak("这只是一次暂停期间的问候。")
            assert show("resume")["network"] == state["network"]
            speak("清晨我打开了窗台旁的木盒。")
            assert checkpoint(d) != saved["checkpoint"]
            speak("你刚才理解错了。")
            revised = show()
            assert revised["mirror"]["total"] == revised["mirror"]["open"] == 1+inherited
            assert revised["network"] == state["network"]
            d.close()
            d = open_test()
            assert show() == revised and d.growth.view.saved >= 48
            print("Old release -> new release:", state["pairs"],
                  "pairs; old forecasts, exact journal, pause, no retroactive feedback,"
                  " fresh correction, rebuilt checkpoint and cold start OK")
        finally:
            d.close()


def run(old, new):
    with tempfile.TemporaryDirectory(prefix="Dorothy-version-pair-") as directory:
        previous=(old/"version.txt").read_text("ascii").strip()
        assert previous in ("v2.0.1","v2.2.0")
        for app, tag, seed in ((old,previous,True),(new,"v2.4.0",False)):
            assert (app/"version.txt").read_text("ascii").strip() == tag
            # Distinct processes; neither engine can be imported from the checkout.
            code = ("import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                    "from verify_upgrade import exercise; "
                    "exercise(Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4]=='True')")
            env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
                       LOCALAPPDATA=directory)
            subprocess.run([app/"runtime/python.exe","-I","-B","-X","utf8","-c",code,
                            Path(__file__).resolve().parent,app,Path(directory).resolve(),str(seed)],
                           cwd=directory, check=True, timeout=600, env=env)


if __name__=="__main__":
    if not __debug__ or len(sys.argv)!=3:
        raise SystemExit("Pass a v2.0.1 or v2.2.0 and a v2.4.0 application directory (not profiles)")
    run(*(Path(p).resolve(strict=True) for p in sys.argv[1:]))
