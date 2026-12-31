"""2202: closed-loop tests on the unpacked application, no user folder or account."""
from contextlib import ExitStack
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch


def run(folder):
    # Test helpers come AFTER the packaged engine; never import the candidate
    # project sources in place of the files that a person will actually run.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(folder/"engine"))
    import ipc, core, atlas, reflection, personal_growth, language, experience_net
    from local_cpu import open_model
    from paired_desktop import digest
    assert (folder/"version.txt").read_text("ascii").strip() in {"v2.2.0","v2.4.0"}
    for module in (core, atlas, reflection, personal_growth, experience_net):
        assert Path(module.__file__).parent == folder/"engine"
    assert ipc.model_assets()["personal"]

    def no_service(*args, **kw):
        raise AssertionError("unexpected service or network")

    with tempfile.TemporaryDirectory(prefix="Dorothy-2202-") as tmp, ExitStack() as stack:
        stack.enter_context(patch("socket.socket.connect", side_effect=no_service))
        model = open_model()
        shared = digest(model)
        root = Path(tmp)/"local"
        clock = [1712361600.]

        def open_book():
            return core.Desktop(root, model, clock=lambda:clock[0], active=True, transport=no_service)
        d = open_book()
        stack.callback(lambda:d.close())

        def show(mode="show", **kw):
            return d.handle(dict(op="growth", action=mode, uid=d.store.uid,
                       peer=d.status()["peer"], version=d.store.version, **kw))["state"]["adaptation"]

        def talk(text, u=.01, *, cancel=False, channel=False):
            old = d.store.turns
            body = asdict(d.store.body)
            draft = d.begin(text, uniform=u, channel_local=channel)["draft"]
            audit = d.wait["meta"]
            assert d.store.person.session.pending[3] == audit["chosen"]
            assert not hasattr(model.mixer, "personal_v2")
            if cancel:
                d.cancel(draft["token"])
                assert d.store.turns == old and asdict(d.store.body) == body
            else:
                assert not channel
                token = draft["token"], core.checksum(draft["reply"])
                d.confirm(*token)
                d.confirm(*token)
                assert d.store.turns == old+1
                clock[0] += 90.
            return audit, draft["reply"]

        def edit(i, k):
            d.handle(dict(op="edit", uid=d.store.uid, peer=d.status()["peer"], id=i, kind=k))

        first = "我想把海边灯塔的外墙画成深蓝色。"
        miss = "你刚才理解错了，我是说灯塔的画法。"
        again = "傍晚我又拿出了那幅海边灯塔的底稿。"
        ok = "对，你理解对了。"
        stopped = "我不愿意谈海边灯塔了。"
        query = "你现在有什么目标？"
        assert show()["mirror"]["total"] == 0 and show()["network"]["norm"] == 0.
        assert "没有足够" in talk(query, cancel=True)[1]
        m, _ = talk(first)
        assert m["v22"]["shift"] == 0 and m["creditKind"] == "local"
        cold = show()
        for t in ("比如你理解错了", "你刚才理解错了吗？", "他说你刚才理解错了", "好", "谢谢"):
            assert "source" not in talk(t, cancel=True)[0].get("v22",{})
        assert "source" not in talk(miss, cancel=True, channel=True)[0].get("v22",{})
        assert talk(miss, cancel=True)[0]["v22"] == {"source":1}
        assert show() == cold
        # Even a failed write immediately before settlement has no learned side effect.
        draft = d.begin(miss)["draft"]
        with patch.object(d.store, "commit", side_effect=OSError("simulated full volume")):
            try:
                d.confirm(draft["token"], core.checksum(draft["reply"]))
                raise AssertionError("unexpected write")
            except OSError:
                pass
        assert d.wait is None and show() == cold
        m, _ = talk(miss)
        assert m["creditKind"] == "same" and m["v22"] == {"source":1}
        # Excluding the right side invalidates learning, never expands the
        # cloud payload. Check the actual two local paths under forced sharing.
        payloads = []
        def capture_pair(db,prompt,raw,*args,**kw):
            payloads.append(json.loads(raw))
            raise language.Offline("isolated sharing probe")
        with d.db:
            d.db.execute("update preferences set enabled=1,share=1")
        with patch.object(language,"complete",side_effect=capture_pair):
            for kind in (None, "exclude", "include"):
                if kind:
                    edit(2,kind)
                count = len(payloads)
                talk("写一段关于春天的介绍。",cancel=True)
                assert len(payloads)>count and not any(p.get("recent") for p in payloads)
                assert not any(t in json.dumps(payloads,ensure_ascii=False) for t in (first,miss,"海边灯塔"))
        d.handle(dict(op="off"))
        pending = show()
        assert pending["mirror"]["open"] == 1 and pending["pairs"] == 0
        for recall in ("我刚才说了什么", "我们聊到哪了", "继续刚才的话题"):
            _, private = talk(recall,cancel=True,channel=True)
            assert "理解错了" not in private and "灯塔" not in private
        assert "灯塔的画法" in talk("我刚才说了什么",cancel=True)[1]
        for t in ("今天的花园很热闹。", "海边灯塔几点关门？", "先别问我海边灯塔的事。",
                  "海边灯塔是不是很高？", "先听我说说海边灯塔。", "计算：3+5", first):
            assert not talk(t, cancel=True)[0].get("v22",{}).get("goal")
        for t in (stopped,"别再问了。","我希望你停止追问海边灯塔","不许再聊海边灯塔",
                  "聊到海边灯塔时，我只要你安静听着","别总是提海边灯塔"):
            meta, reply = talk(t, cancel=True)
            assert meta["v22"] == {"defer":2} and meta["chosen"] == 0 and "？" not in reply, t
        assert show() == pending
        assert talk(stopped)[0]["v22"]["defer"] == 2
        closed = show()["mirror"]
        assert closed["open"] == closed["checked"] == 0 and closed["total"] == 1
        assert closed["past"][0]["state"] == "deferred"
        assert not talk(again, cancel=True)[0].get("v22",{}).get("goal")
        edit(3,"exclude")
        assert show()["mirror"] == pending["mirror"]
        assert "核对" in talk(query, cancel=True)[1]
        assert "生长" in talk(query, cancel=True, channel=True)[1]
        show("pause")
        assert "v22" not in talk(again, cancel=True)[0]
        assert show("resume")["mirror"] == pending["mirror"]
        d.change_body("sleep")
        assert "draft" not in d.begin(query) and "draft" not in d.begin(again)
        d.change_body("wake")
        d.handle(dict(op="contact",kind="add",name="另一位"))
        assert show()["mirror"]["total"] == 0
        assert "核对" not in talk(query,cancel=True)[1]
        d.handle(dict(op="contact",kind="select",id=1))
        # Private records are also absent from *later* shared-context payloads.
        with d.db:
            d.db.execute("update preferences set enabled=1,share=1")
        with patch.object(core,"assist",side_effect=no_service):
            assert "核对" in talk(query)[1]
            assert talk(again,cancel=True)[0]["v22"]["goal"] == 2
            assert show()["mirror"]["open"] == 1
            trial, message = talk(again)
            assert trial["v22"]["goal"] == 2 and "海边灯塔" in message
            assert "formRead" not in trial and "深蓝色" not in message
            assert show()["mirror"]["past"][0]["state"] == "tried"
            talk(ok)
            assert show()["mirror"]["completed"] == 1
        sent = []
        def capture(db,prompt,raw,*args,**kw):
            sent.append(json.loads(raw))
            raise language.Offline("offline double")
        with patch.object(language,"complete",side_effect=capture):
            talk("写一段关于春天的介绍。", cancel=True)
        assert sent and all(x not in json.dumps(sent,ensure_ascii=False)
                            for x in (first,miss,query,again,ok,"海边灯塔","理解对了"))
        d.handle(dict(op="off"))
        paired = show()
        assert paired["mirror"]["total"] == 2 and paired["mirror"]["n"] == 1
        assert paired["mirror"]["past"][0]["evidence"] == [1,2,7,8]
        assert paired["pairs"] == 0
        assert not talk(again,cancel=True)[0].get("v22",{}).get("goal")
        # Excluding either origin, the feedback, the attempt or its outcome
        # invalidates the matching downstream evidence, without splicing.
        for i in (1,2,7,8):
            edit(i,"exclude")
            assert show()["mirror"]["completed"] == 0
            if i < 3:
                assert show()["mirror"]["total"] == 0
            edit(i,"include")
            assert show() == paired
        owner = d.store.uid
        saved = d.handle(dict(op="archive",action="save"))["saved"]
        copy = d.handle(dict(op="archive",action="restore",id=saved["id"],name="离线副本"))["added"]
        d.handle(dict(op="select",id=copy["id"]))
        assert show() == paired and not d.settings()["enable"]
        d.close()
        d = open_book()
        assert show() == paired
        show("restart",confirmed=True)
        assert not show()["mirror"]["total"]
        d.handle(dict(op="select",id=owner))
        assert show() == paired

        # Independent controlled history. Deliberately cover both modes,
        # report a synthetic closed-loop result, then reverse all feedback.
        # Never change the motor after a draw. The two readings below differ
        # only in the explicit feedback evidence, never the body or prompt.
        d.handle(dict(op="create",name="两段对照"))
        names = "柳桃桂杏梨梅柚樱桐榕柏橡松杉桑榆枫椿槐檀"
        places = "桥岸河滩潭堤谷塔城池石阶坡园坪馆"
        def sentence(i):
            return names[i%20]+"林的"+places[(i*7)%16]+"边正在下细雨。"
        assert len({sentence(i) for i in range(48)}) == 48
        windows = []
        for i in range(48):
            if i and i%3 == 0:
                d.change_body("feed")
                d.change_body("sleep")
                clock[0] += 23*3600
                d.change_body("wake")
            m, _ = talk(sentence(i), 1.e-6 if i%2 == 0 else 1.-1.e-6)
            assert m["chosen"] == i%2 and "h" in m["v2"] and not m["v22"]["goal"], (
                i, sentence(i), m["creditKind"], m.get("v22"))
            sign = (m["chosen"] == int(i >= 24))
            right, _ = talk("你理解对了。" if sign else "你刚才理解错了。")
            assert right["v22"]["source"] > 0
            if i not in (10,11,23,27,35,47):
                continue
            history = show()
            if i==23 and "longitudinal" in history:
                trial=history["longitudinal"]["active"]
                assert trial["motor"]==0 and 0<trial["observed"]<trial["required"]==12
                # A local self-check is not an extra free decision. It may
                # appear beside a correction or a bodily calibration project.
                assert "后续反馈" in talk("你现在的目标是什么？",cancel=True)[1]
                assert "核对" in talk("我们相处久了有什么变化？",cancel=True)[1]
                assert history==show()
            arm = history["mirror"]["shift"]
            live = d.growth.view.mirror
            t = "晚风把长廊尽头的风铃吹响了。"
            a, _ = talk(t, .5, cancel=True)
            before = a["v22"]["before"]
            u = (before + a["prob"][0])/2
            a, _ = talk(t, u, cancel=True)
            with patch.object(live, "window", return_value=dict(live.window(),shift=0.)):
                b, _ = talk(t, u, cancel=True)
            assert a["sensors"] == b["sensors"] and a["expected"] == b["expected"]
            assert abs(b["prob"][0]-before)<1.e-12 and a["v22"]["other"]==b["chosen"]
            assert (a["chosen"]!=b["chosen"]) == bool(arm)
            assert history == show()
            windows.append(dict(after=i+1, eligible=history["mirror"]["n"],
                                days=history["mirror"]["days"], shift=round(arm,8), old=round(before,8),
                                active=round(a["prob"][0],8), switched=a["chosen"]!=b["chosen"]))
        history = show()
        assert history["mirror"]["total"] == 48 and history["mirror"]["checked"] == 0
        assert history["mirror"]["totalMatched"] == 24
        assert windows[0]["shift"] == 0 and windows[2]["shift"] > 0
        assert windows[3]["shift"] == 0 and windows[-1]["shift"] < 0
        assert history["pairs"] == 0 and history["network"]["pairs"] == 0
        if "longitudinal" in history:
            review=history["longitudinal"]
            assert review["finished"]>0 and review["past"]
            assert all(item["tested"][0]>item["sources"][1] and item["observed"]==12
                       for item in review["past"])
        # Same 48 observations with no next-body training pairs. The shift
        # must survive a cold restart, then disappear at a fresh learning origin.
        d.close()
        d = open_book()
        assert show() == history
        restart=show("restart",confirmed=True)
        assert restart["mirror"]["shift"] == 0.
        if "longitudinal" in restart:
            assert not restart["longitudinal"]["total"] and not restart["longitudinal"]["past"]
        assert shared == digest(model)
        print(json.dumps(dict(experiment=2202, confirmed=96, windows=windows,
                              control="diagnostic midpoint; same body, same draw",
                              template_neutral=True, restart_equal=True,
                              shared_model_unchanged=True), ensure_ascii=True, allow_nan=False))


if __name__ == "__main__":
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["OMP_NUM_THREADS"] = "1"
    if not __debug__ or len(sys.argv)!=2:
        raise SystemExit("Pass the extracted application folder (not its data)")
    run(Path(sys.argv[1]).resolve(strict=True))
