"""2406: one factual past, four later histories per starting direction.

Use a packaged Desktop, a frozen model and temporary profiles. No stored
answers, external calls, real contacts, edits to a live profile or direct
database inserts. Only feedback and time differ across the future branches.
"""
from contextlib import ExitStack
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

DAY = 86400
T0 = 20000*DAY + 3600
PROMPT = "我们相处久了有什么变化？"
OUTCOMES = {"supported":"也支持", "reversed":"恰好相反", "uncertain":"没有显示稳定方向", "elapsed":"搁置"}


def blocked(*a, **kw):
    raise AssertionError("external call")


def sentence(i):
    tree = "柳桃桂杏梨梅柚樱桐榕柏橡松杉桑榆枫椿槐檀"
    bank = "桥岸河滩潭堤谷塔城池石阶坡园坪馆"
    return tree[i%len(tree)]+"林的"+bank[(7*i)%len(bank)]+"边正在下细雨。"


def run(app):
    assert (app/"version.txt").read_text("ascii").strip()=="v2.4.0"
    sys.path[:0]=[str(app/"engine"),str(Path(__file__).resolve().parent)]
    import ipc  # same bootstrap as the app; installs the bundled model roots
    import core, long_view, personal_growth, reflection
    from local_cpu import open_model
    from paired_desktop import digest
    assert ipc.model_assets()["personal"]
    for m in (core,ipc,long_view,personal_growth,reflection):
        assert Path(m.__file__).resolve().parent == app/"engine"
    assert len({sentence(i) for i in range(24)})==24
    with tempfile.TemporaryDirectory(prefix="Dorothy-2406-") as base, ExitStack() as stack:
        root=Path(base).resolve()
        stack.enter_context(patch("socket.socket.connect", side_effect=blocked))
        stack.enter_context(patch("language.complete", side_effect=blocked))
        model=open_model()
        initial=digest(model)
        trials=[]
        turns=0

        def start(folder):
            return core.Desktop(folder,model,clock=lambda:now,active=True,transport=blocked)

        def view():
            info=d.handle(dict(op="growth", uid=d.store.uid, peer=d.status()["peer"],
                               action="show", version=d.store.version))["state"]["adaptation"]
            assert not info["pairs"] and not info["network"]["pairs"]
            assert not info["context"]["private"] and not info["consolidation"]["pairs"]
            return info["longitudinal"]

        def talk(line,u=.5,*,cancel=False,channel=False):
            nonlocal now, turns
            old=d.store.turns
            draft=d.begin(line,uniform=u,channel_local=channel)["draft"]
            meta=d.wait["meta"]
            if cancel:
                d.cancel(draft["token"])
                assert old==d.store.turns
                return draft["reply"]
            assert not channel
            receipt=draft["token"],core.checksum(draft["reply"])
            d.confirm(*receipt)
            d.confirm(*receipt)
            assert d.store.turns==old+1
            now+=90
            turns+=1
            return meta

        def block(start_day, offset, target):
            nonlocal now
            for j in range(12):
                if j%3==0 and offset+j:
                    d.change_body("feed")
                    d.change_body("sleep")
                    now=T0+(start_day+j//3)*DAY
                    d.change_body("wake")
                side=j%2
                m=talk(sentence(offset+j),1.e-6 if side==0 else 1.-1.e-6)
                assert m["chosen"]==side and "h" in m["v2"] and not m["v22"]["goal"]
                match=target is None or m["chosen"]==target
                mark=talk("你理解对了。" if match else "你刚才理解错了。")
                assert mark["v22"]["source"]>0
                if j<11:
                    partial=view()
                    assert not partial["finished"]
                    assert (partial["active"]["observed"]==j+1 if offset else not partial["active"])

        for first in (0,1):
            origin=root/("start"+str(first))/"local"
            now=T0
            d=start(origin)
            try:
                assert view()["total"]==0
                block(0,0,first)
                before=view()
                assert before["active"]["motor"]==first and before["active"]["observed"]==0
                assert "后续反馈" in talk(PROMPT,cancel=True)
                assert "生长" in talk(PROMPT,cancel=True,channel=True)
                assert view()==before
                fork=now
            finally:
                d.close()

            for outcome, phrase in OUTCOMES.items():
                folder=root/(outcome+str(first))/"local"
                shutil.copytree(origin,folder)
                now=fork
                d=start(folder)
                try:
                    assert view()==before
                    if outcome=="elapsed":
                        now+=181*DAY
                        test=view()
                        assert not test["finished"] and test["elapsed"]==1 and test["total"]==12
                        assert [w["count"] for w in test["windows"]]==[0,0,12,0]
                    else:
                        target=dict(supported=first,reversed=1-first,uncertain=None)[outcome]
                        block(100,12,target)
                        test=view()
                        assert test["finished"]==1 and test["total"]==24
                        assert [w["count"] for w in test["windows"]]==[12,12,0,0]
                        last=test["past"][0]
                        assert last["observed"]==last["required"]==12 and last["counts"]==[6,6]
                        assert min(last["tested"])>last["sources"][1]
                        # Withdraw a later observation, not a discovery row.
                        affected=last["tested"][-1]
                        d.handle(dict(op="edit",kind="exclude",id=affected))
                        partial=view()
                        assert partial["finished"]==0 and partial["active"]["observed"]==11
                        d.handle(dict(op="edit",kind="include",id=affected))
                    assert test["past"][0]["state"]==outcome and not test["active"]
                    assert phrase in talk(PROMPT,cancel=True) and view()==test
                    d.close()
                    d=start(folder)
                    assert view()==test and test["past"][0]["motor"]==first
                    trials.append(dict(motor=first,state=test["past"][0]["state"],
                                       discovery=before["active"]["samples"],
                                       followup=test["past"][0]["observed"],
                                       days=test["days"],windows=[w["count"] for w in test["windows"]],
                                       retracted=outcome!="elapsed",restart=True,localAnswer=True))
                finally:
                    d.close()
        assert digest(model)==initial
        return dict(experiment=2406,synthetic=True,tag="v2.4.0",confirmed=turns,
                    forked=True,sharedUnchanged=True,externalCalls=0,trials=trials)


if __name__=="__main__":
    if not __debug__ or len(sys.argv)!=2:
        raise SystemExit("Pass the 2.4 application folder, not a profile")
    print(json.dumps(run(Path(sys.argv[1]).resolve(strict=True)),allow_nan=False))
