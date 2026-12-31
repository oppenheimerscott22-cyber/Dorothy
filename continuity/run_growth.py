"""Isolated V2 integration test with the actual frozen network and real body clock.

All text and times below are fixtures. No old profiles, permissions or external
model calls. This is a reproducible intervention, not a result on human subjects.
"""
from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import sys
import tempfile
from unittest.mock import patch

import numpy as np


def sentence(i, long):
    trees = "柳桃桂杏梨梅柚樱桐榕柏橡松杉桑榆枫椿槐檀"
    places = "桥岸河滩潭堤谷塔城池石阶坡园坪馆"
    prefix = trees[i%20]+"林的"+places[i//20%16]
    if long:
        return f"在{trees[i%20]}林的小{places[i//20%16]}边散步，发现松鼠跑过了旁边的木头，还看见一只白鹭带着幼鸟飞过水面。"
    return f"{prefix}边正在下细雨。"


def run(folder):
    sys.path.insert(0, str(folder/"engine"))
    import ipc, core, encounter, atlas, episodes
    from providers import Invalid
    from local_cpu import open_model

    assert Path(core.__file__).parent == folder/"engine"
    assert ipc.model_assets()["personal"]

    def refuse(*a, **kw):
        raise AssertionError("unexpected service")

    def parameters(shared):
        digest = hashlib.sha256()
        for layer in (shared.model, shared.bundle.head, shared.mixer):
            for v in layer.state_dict().values():
                digest.update(v.detach().cpu().numpy().tobytes())
        return digest.hexdigest()

    with tempfile.TemporaryDirectory(prefix="Dorothy-2-") as tmp, ExitStack() as stack:
        stack.enter_context(patch("socket.socket.connect", side_effect=refuse))
        # Match the originally recorded fixture's calendar across CI hosts.
        class Calendar(datetime):
            @classmethod
            def fromtimestamp(cls, t, tz=None):
                return datetime.fromtimestamp(t, tz or timezone(timedelta(hours=8)))
        stack.enter_context(patch.object(atlas,"datetime",Calendar))
        stack.enter_context(patch.object(episodes,"datetime",Calendar))
        root = Path(tmp)/"local"
        model = open_model()
        identity = parameters(model)
        now = [1712345600.]
        def begin():
            return core.Desktop(root, model, clock=lambda:now[0], active=True, transport=refuse)
        d = begin()
        stack.callback(lambda:d.close())

        def inspect(action="show", **kw):
            q = dict(op="growth", uid=d.store.uid, peer=encounter.active_id(d.db),
                     action=action, version=d.store.version)
            q.update(kw)
            return d.handle(q)["state"]["adaptation"]

        def reject(**kw):
            try:
                inspect(**kw)
            except Invalid:
                return
            raise AssertionError("accepted stale or unconfirmed learning control")

        def turn(text, u, repeat=False):
            draft = d.begin(text, uniform=u)["draft"]
            m = d.wait["meta"]
            ticket = draft["token"], core.checksum(draft["reply"])
            d.confirm(*ticket)
            if repeat:
                a = inspect()
                d.confirm(*ticket)
                assert inspect() == a
            return m

        def preview(text, u):
            ver = d.store.version
            draft = d.begin(text, uniform=u)["draft"]
            m = d.wait["meta"]
            assert not hasattr(d.store.person.session.shared.mixer, "personal_v2")
            assert d.store.person.session.pending[3] == m["chosen"]
            d.cancel(draft["token"])
            assert d.store.version == ver
            return m

        assert d.status()["parameters"] == 40202627
        assert inspect()["pairs"] == 0 and inspect()["norm"] == 0
        assert d.store.version == 0
        reject(uid="not-this-person")
        reject(peer=2)
        reject(action="restart")
        reject(action="pause", version=1)
        cold = preview(sentence(0, False), .42)
        assert cold["v2"]["gain"] == 0 and cold["prob"] == [.5, .5]
        assert cold["v2"]["base"] == cold["expected"]
        assert cold["v2"]["without"] == cold["prob"][0]
        rng = random.Random(42)
        natural = applied = flips = lag_flips = 0
        error = []
        previous = None
        for i in range(120):
            long = rng.randrange(2)
            r = turn(sentence(i, long), rng.random(), i in (2, 80, 119))
            now[0] += (90 if long else 18000)
            v = r["v2"]
            if "h" in v:
                natural += 1
                applied += int(v["gain"] > 0)
                flips += int(r["chosen"] != v["other"])
                lag_flips += int(r["chosen"] != v["preChoice"])
                assert v["n"] < i+1 and len(v["h"]) == 24
                if previous and "h" in previous["v2"]:
                    measured = np.array(r["sensors"])[[1,3]] - previous["post"]
                    error.append([float(np.mean(np.square(measured-estimate)))
                                  for estimate in (previous["v2"]["base"],previous["expected"])])
            previous = r
        learned = inspect()
        assert learned["pairs"] >= 25 and learned["days"] >= 3 and learned["strength"] > 0
        assert learned["norm"] > 0 and applied > 0 and flips > 0
        assert d.store.turns == d.store.version == 120
        assert d.store.person.adapter.count == 119
        assert d.db.execute("select count(*) from v2_weights").fetchone()==(1,)
        d.close()
        d = begin()
        assert inspect() == learned and d.growth.view.saved>0, "sealed prefix not resumed"
        assert sum(c[0] for c in d.store.person.session.life._motor.values()) == 120
        avg = np.mean(error, axis=0)
        assert avg[1] < avg[0]
        print(f"120 real-model synthetic turns: {natural} contrasted, {applied} active, "
              f"{flips} paired changes ({lag_flips} when isolating lag), "
              f"logged MSE {len(error)} pairs {avg[0]:.7f} -> {avg[1]:.7f}, "
              f"remaining eligible {learned['pairs']} across {learned['days']} UTC days", flush=True)

        # Single-input intervention on the same already-trained state. Choose
        # a diagnostic draw between probabilities, not a natural flip count.
        target = sentence(121, True)
        trial = preview(target, .4)
        diff = abs(trial["prob"][0]-trial["v2"]["without"])
        assert trial["v2"]["gain"] > 0 and diff > 1e-6
        u = (trial["prob"][0]+trial["v2"]["without"])*.5
        on = preview(target, u)
        assert inspect() == learned
        body = asdict(d.store.body)
        inspect("pause")
        off = preview(target, u)
        assert off["v2"] == {"off":True} and on["chosen"] != off["chosen"]
        assert on["sensors"] == off["sensors"] and on["active"] == off["active"]
        assert on["v2"]["base"] == off["expected"] and on["expected"] != off["expected"]
        assert math.isclose(on["v2"]["without"], off["prob"][0], abs_tol=1e-12)
        assert on["v2"]["other"] == off["chosen"]
        assert inspect("resume") == learned
        assert asdict(d.store.body) == body and d.store.turns == 120
        again = preview(target, u)
        assert (on["expected"], on["prob"], on["v2"]) == (again["expected"], again["prob"], again["v2"])
        assert "skip" in preview("四十九加五等于多少？", .5)["v2"]
        print(f"paired diagnostic: baseline={off['prob'][0]:.8f} adapted={on['prob'][0]:.8f} "
              f"u={u:.8f} ({off['chosen']}->{on['chosen']}); identical sensors, routes and draw", flush=True)

        # Artificial failure immediately before commit: rollback must include
        # the token, physiological transition, source pair and all fitted state.
        x = d.begin(target, uniform=.57)["draft"]
        with patch.object(d.store, "commit", side_effect=OSError("fixture full disk")):
            try:
                d.confirm(x["token"], core.checksum(x["reply"]))
            except OSError:
                pass
            else:
                raise AssertionError("commit should fail")
        assert d.wait is None and d.store.turns == 120 and inspect() == learned
        assert asdict(d.store.body) == body
        last = learned["latest"][1]
        d.handle(dict(op="edit",kind="exclude",id=last))
        assert inspect()["pairs"] < learned["pairs"]
        d.handle(dict(op="edit",kind="include",id=last))
        assert inspect() == learned
        d.handle(dict(op="label",id=last,domain="moment",name="合成标记"))
        d.handle(dict(op="contact",kind="rename",name="改了代号"))
        assert inspect() == learned and preview(target,u)["prob"] == on["prob"]
        d.handle(dict(op="contact",kind="add",name="另一对象"))
        assert inspect()["pairs"] == 0 and inspect()["norm"] == 0
        d.handle(dict(op="contact",kind="select",id=1))
        assert inspect() == learned
        d.handle(dict(op="care",kind="sleep"))
        reject(action="pause")
        assert "draft" not in d.begin(target)
        assert inspect() == learned
        d.handle(dict(op="care",kind="wake"))
        # This is the first wake in this trace. It must seal the already
        # measured residuals exactly once, not change any prior fit, add a
        # sample, or approve its own correction.
        awake = inspect()
        if (folder/"version.txt").read_text("ascii").strip() in {"v2.0.0","v2.0.1","v2.2.0"}:
            assert awake == learned
        else:
            before, after = learned["consolidation"], awake["consolidation"]
            assert before["cycles"] == before["consolidated"] == 0
            assert before["pending"] == before["pairs"] > 0
            assert after["cycles"] == 1 and after["pending"] == 0
            assert after["consolidated"] == after["pairs"] == before["pairs"]
            assert after["days"] > 0 and after["lastWake"] > last
            assert not after["born"] and not after["active"] and after["strength"] == 0
            assert awake == {**learned, "consolidation": after}
        d.close()
        d = begin()
        assert inspect() == awake
        assert d.growth.view.saved==0, "discarded prefix unexpectedly retained"
        assert parameters(model) == identity
        uid = d.store.uid
        held = inspect("pause")
        m = turn("风从大桥那头吹过来，摇响花架上的风铃。", .6)
        assert m["v2"] == {"off":True}
        saved = d.handle(dict(op="archive",action="save"))["saved"]
        restored = d.handle(dict(op="archive",action="restore",id=saved["id"],name="验证备份"))["added"]
        d.handle(dict(op="select",id=restored["id"]))
        assert inspect()["paused"] and inspect()["norm"] == held["norm"]
        assert d.growth.view.saved == 0  # no derived cache imported
        inspect("resume")
        turn("黄昏时分野鸭从岸边游到了芦苇丛深处。", .41)
        assert inspect()["pairs"] == learned["pairs"]
        t = d.store.turns
        cleared = inspect("restart",confirmed=True)
        assert cleared["norm"] == 0 and cleared["pairs"] == 0 and d.store.turns == t
        d.close()
        d = begin()
        assert inspect() == cleared
        d.handle(dict(op="select",id=uid))
        assert inspect()["paused"] and inspect()["pairs"] == learned["pairs"]
        d.handle(dict(op="create",name="新个体"))
        assert inspect()["pairs"] == 0 and not inspect()["paused"]
        assert parameters(model) == identity and not d.settings()["enable"]
        assert not list(root.rglob("*growth*"))
        print("PASS: rollback, cancellation, display dedup, old model digest, scope, exclusion, "
              "labels, sleep, archive, pause, restart cutoff and clean birth", flush=True)

        # Independent world. Let a synthetic environment respond to the
        # actually executed action. There is no label for the better outcome.
        now[0] = 1712345600.
        d.handle(dict(op="create",name="回访间隔对照"))
        rng = random.Random(3456)
        lag_only = combined = 0
        for i in range(128):
            condition = rng.randrange(2)
            r = turn(sentence(i, condition), rng.random())
            now[0] += (75, 2500, 27000)[condition+r["chosen"]]
            v = r["v2"]
            assert "h" in v
            lag_only += int(r["chosen"] != v["preChoice"])
            combined += int(r["chosen"] != v["other"])
        assert lag_only > 0 and combined > 0
        target = sentence(130,False)
        a = preview(target, .5)
        u = .5*(a["prob"][0]+a["v2"]["beforeLag"])
        a = preview(target,u)
        import personal_growth
        with patch.object(personal_growth,"with_lag",side_effect=lambda p, amount:p):
            b = preview(target,u)
        assert a["sensors"] == b["sensors"] and a["expected"] == b["expected"]
        assert a["chosen"] != b["chosen"] and b["chosen"] == a["v2"]["preChoice"]
        assert abs(b["prob"][0]-a["v2"]["beforeLag"])<1e-12
        assert d.store.turns == 128 and parameters(model) == identity
        evidence=inspect()
        d.close()
        d=begin()
        assert inspect()==evidence and d.growth.view.saved>0
        replay=preview(target,u)
        assert replay["v2"]==a["v2"] and replay["prob"]==a["prob"]
        assert not d.db.execute("pragma foreign_key_check").fetchone()
        print(f"128 response-dependent synthetic turns: {combined} paired changes, "
              f"{lag_only} isolating only lag, p0={b['prob'][0]:.8f}->{a['prob'][0]:.8f} "
              f"at controlled u={u:.8f}, exact same neural forecast.",flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
