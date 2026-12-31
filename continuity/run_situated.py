"""2402: counterfactual replay in the packaged desktop; no user/account input.

Keep the real engine, gate, journal, encrypted delivery queue and policy. Replace
only platform I/O, time and the random draw. Each replay gets a temporary root.
"""
from contextlib import ExitStack
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

TOPICS = ("风铃声", "水彩画")
BASE = 1712361600.


def example(i):
    topic = ((i//2)%2) ^ ((i//4)%2)
    motor = (i%2) ^ ((i//4)%2)
    trees = "柳桃桂杏梨梅柚樱桐榕柏橡松杉桑榆枫椿槐檀"
    places = "桥岸河滩潭堤谷塔城池石阶坡园坪馆"
    text = TOPICS[topic]+"，"+trees[i%20]+"林的"+places[(i*7)%16]+"边正在下细雨。"
    return topic,motor,text


def blocked(*a,**kw):
    raise AssertionError("no service call permitted")


def run(app):
    assert __debug__ and (app/"version.txt").read_text("ascii").strip()=="v2.4.0"
    sys.path[:0]=[str(app/"engine"),str(Path(__file__).resolve().parent)]
    import ipc, core, hub, desk_sync, bridge, operations, situated, reflection, personal_growth
    from paired_desktop import digest
    from local_cpu import open_model
    for mod in (ipc,core,hub,bridge,situated,personal_growth,reflection):
        assert Path(mod.__file__).resolve().parent==app/"engine"
    with ExitStack() as stack:
        stack.enter_context(patch("socket.socket.connect",side_effect=blocked))
        stack.enter_context(patch("language.complete",side_effect=blocked))
        model = open_model()
        before = digest(model)
        result = dict(experiment=2402, synthetic=True, tag="v2.4.0", cases=[])

        def exercise(path, mixed):
            with ExitStack() as life:
                root=path/"local"
                folder=path/"pilot"
                now=[BASE]
                def clock():
                    return now[0]
                def start():
                    return core.Desktop(root,model,clock=clock,active=True,transport=blocked)
                d=start()
                life.callback(lambda:d.close())
                def growth(action="show",**kw):
                    return d.handle(dict(op="growth",action=action,uid=d.store.uid,
                          peer=d.status()["peer"],version=d.store.version,**kw))["state"]["adaptation"]
                def edit(i,k):
                    d.handle(dict(op="edit",uid=d.store.uid,peer=d.status()["peer"],id=i,kind=k))
                def talk(text,u=.5,cancel=False):
                    n=d.store.turns
                    body=asdict(d.store.body)
                    draft=d.begin(text,uniform=u)["draft"]
                    audit=d.wait["meta"]
                    assert d.store.person.session.pending[3]==audit["chosen"]
                    assert not hasattr(model.mixer,"personal_v2")
                    if cancel:
                        d.cancel(draft["token"])
                        assert n==d.store.turns and body==asdict(d.store.body)
                    else:
                        receipt=(draft["token"],core.checksum(draft["reply"]))
                        d.confirm(*receipt)
                        d.confirm(*receipt)
                        assert n+1==d.store.turns
                        now[0]+=90.
                    return audit

                if mixed:
                    key=os.urandom(32)
                    config=dict(root=str(root),consent="V5F",uid=d.store.uid,contact=1,key=key.hex(),
                                lease=os.urandom(16).hex(),qq="10001",peer="10002",qq_api="18478",
                                qq_token="synthetic_only",qq_reply=True,douyin="example",dy_owner="sample_owner",
                                dy_peer="other",dy_reply=True,dy_token="synthetic_only",dy_expiry=4102444800.)
                    original=hub.Ledger
                    life.enter_context(patch.object(hub,"Ledger",lambda p,k: original(p,k,now=clock)))
                    life.enter_context(patch.object(desk_sync,"time",SimpleNamespace(time=clock)))
                    life.enter_context(patch.object(hub,"time",SimpleNamespace(time=clock,monotonic=time.monotonic)))
                    qq=life.enter_context(patch("qq_actions.send",return_value="901"))
                    dy=life.enter_context(patch("operations.post",return_value={"msg_id":"fiction"}))
                    ledger=hub.Ledger(folder,key)
                    assert not hub.Hub(root,ledger,config).context_routes
                    config.update(qq_context="V2.4",dy_context="V2.4")
                    settings=folder/"preferences.dpapi"
                    def host():
                        settings.write_bytes(hub.vault(json.dumps(config).encode()))
                        return hub.Hub(root,ledger,config)
                    gate=host()
                    assert gate.context_routes=={"qq","dy"}
                    mid=0
                    def emit(channel,text,when=None,thread="sample"):
                        nonlocal mid
                        mid+=1
                        t=int(clock() if when is None else when)
                        if channel=="qq":
                            status=gate.incoming(config["peer"],str(mid),text,t)
                        else:
                            status=gate.verified_dm(config["dy_peer"],thread,str(mid),text,t)
                        assert status=="暂存",(channel,mid,status)
                    def receive(u=.5,expected="settled"):
                        gate._last_beat=0
                        gate.pulse()
                        os.utime(gate.alive,(clock(),clock()))
                        n=d.store.turns
                        normal=d.begin
                        with patch.object(d,"begin",side_effect=lambda text,**kw: normal(text,uniform=u,**kw)):
                            status=desk_sync.poll(d,folder)["sync"]
                        assert status==expected,(mid,status,expected)
                        assert d.store.turns==n+(status=="settled") and not d.wait
                        now[0]+=90.
                        if status=="settled":
                            raw=d.db.execute("select meta from events order by id desc limit 1").fetchone()[0]
                            return json.loads(raw)
                    def message(channel,text,u=.5,**kw):
                        emit(channel,text,**kw)
                        return receive(u)

                assert growth()["context"]["window"]==0
                for i in range(24):
                    if i and not i%4:
                        d.change_body("feed")
                        d.change_body("sleep")
                        now[0]=BASE+86400*(i//4)
                        d.change_body("wake")
                    topic,motor,prompt=example(i)
                    u=1.e-6 if not motor else 1.-1.e-6
                    feedback="你理解对了。" if motor==topic else "你刚才理解错了。"
                    channel=("qq" if i<8 else "dy") if mixed and i<16 else ""
                    if channel:
                        a=message(channel,prompt,u)
                        m=message(channel,feedback)
                        assert a.get("link24") and a["link24"]==m["link24"] and m.get("feedback24") is True
                        assert "v22" not in m and m["v2"]=={"skip":True}
                    else:
                        a=talk(prompt,u)
                        m=talk(feedback)
                        assert m["v22"]["source"]
                    assert a["chosen"]==motor and "h" in a["v2"] and not a["v22"]["goal"],(i,a.get("creditKind"))
                    assert "scene24" not in a
                state=growth()
                count=16 if mixed else 0
                assert state["context"]["window"]==24 and state["context"]["private"]==count,state["context"]
                assert state["mirror"]["total"]==24-count and not state["mirror"]["checked"]
                assert state["longitudinal"]["total"]==24-count and not state["longitudinal"]["active"]
                assert state["mirror"]["shift"]==0 and not state["consolidation"]["pairs"]
                if mixed:
                    assert qq.call_count==dy.call_count==16
                d.close()
                d=start()
                assert state==growth()
                info=dict(routes="mixed" if mixed else "desktop",feedback=24,private=count,tests=[])
                for text in ("风铃声和水彩画一起出现。","今晚我想去看灯。","我不想再聊水彩画。",
                             "这与水彩画无关。","他说风铃声很吵。","你听见风铃声了吗？","水彩画吗",
                             "这次并不是风铃声。","我只是可能要画水彩画。","她说：“水彩画很好。”"):
                    assert "scene24" not in talk(text,cancel=True),text
                for j,topic in enumerate(TOPICS):
                    query=topic+"，晚风把长廊尽头的帘子吹动了。"
                    preview=talk(query,cancel=True)
                    c=preview["scene24"]
                    assert c==dict(inside=12,outside=12,days=6,recent=False,linked=count),c
                    p=preview["prob"][0]
                    q=preview["v22"]["before"]
                    assert (p-q)*(1 if j==0 else -1)>0 and abs(abs(preview["v22"]["shift"])-.27)<1.e-9
                    draw=(p+q)/2
                    actual=talk(query,draw,cancel=True)
                    with patch.object(situated.Context,"select",return_value=None):
                        without=talk(query,draw,cancel=True)
                    assert actual["expected"]==without["expected"] and actual["sensors"]==without["sensors"]
                    assert actual["v2"]["h"]==without["v2"]["h"]
                    assert actual["chosen"]!=without["chosen"]==actual["v22"]["other"]
                    assert abs(without["prob"][0]-q)<1.e-12 and actual["prob"][0]==p
                    info["tests"].append(dict(topic=topic,control=q,actual=p,draw=draw,switched=True))
                assert growth()==state and d.store.turns==48
                edit(2,"exclude")
                assert growth()["context"]["window"]==23 and "scene24" not in talk(query,cancel=True)
                edit(2,"include")
                assert growth()==state and "scene24" in talk(query,cancel=True)
                assert growth("pause")["paused"] and talk(query,cancel=True)["v2"]=={"off":True}
                assert not growth("resume")["paused"]
                if mixed:
                    assert message("dy",query,draw)["scene24"]["linked"]==16
                else:
                    assert talk(query,draw)["scene24"]["linked"]==0
                applied=growth()
                assert applied["context"]["matches"]==1
                assert applied["context"]["shared"]==int(mixed)
                owner=d.store.uid
                archive=d.handle(dict(op="archive",action="save"))["saved"]
                copy=d.handle(dict(op="archive",action="restore",id=archive["id"],name="联合复验"))["added"]
                d.handle(dict(op="select",id=copy["id"]))
                assert growth()==applied and not d.settings()["enable"]
                assert "scene24" in talk("风铃声，窗台上的叶子晃动着。",cancel=True)
                d.handle(dict(op="select",id=owner))
                assert growth()==applied
                info.update(restart=True,retracted=True,restored=True,pause=True,archive=True)

                if mixed:
                    # An opted-out route cannot use even a well-supported scene.
                    config["dy_context"]=""
                    gate=host()
                    msg=message("dy","风铃声，窗台上的叶子晃动着。")
                    assert "scene24" not in msg and "link24" not in msg
                    unlinked=message("dy","你把我的意思听反了。")
                    assert "feedback24" not in unlinked and "v22" not in unlinked
                    assert unlinked["v2"]=={"skip":True} and unlinked["creditKind"]=="same"
                    config["dy_context"]="V2.4"
                    gate=host()
                    # A queued message's platform clock is ahead of our clock.
                    emit("qq","山里的路口有一家修伞铺。")
                    emit("qq","你把我的意思听反了。",clock()+10)
                    now[0]+=1
                    assert receive().get("link24")
                    pending=receive()
                    assert pending.get("feedback24") and pending["receivedAt"]<clock()-180.
                    assert growth()["context"]["private"]==count
                    assert message("dy","我手里的树叶落在池子里。").get("link24")
                    message("dy","你理解对了。",thread="different")
                    assert growth()["context"]["private"]==count
                    assert message("qq","从书里翻出一张泛黄的邮票。").get("link24")
                    config["lease"]=os.urandom(16).hex()
                    gate=host()
                    message("qq","你的建议帮我解决了问题。")
                    assert growth()["context"]["private"]==count
                    assert message("qq","花圃外的栏杆刷上了新油漆。").get("link24")
                    def stop(*args):
                        gate.disarm()
                        return "902"
                    with patch("qq_actions.send",side_effect=stop):
                        assert "feedback24" not in message("qq","你理解对了。")
                    assert growth()["context"]["private"]==count
                    info.update(futureClockIgnored=True,newThreadIsolated=True,
                                grantReset=True,grantWithdrawn=True,routeDisabled=True)
                else:
                    # A live repair competes with an otherwise valid scene.
                    # The goal wins before sampling and gets no explicit shift.
                    talk("风铃声，我想把海边灯塔的外墙画成深蓝色。")
                    ref=talk("你把我的意思听反了。")["v22"]["source"]+1
                    now[0]+=3600
                    again="风铃声，我又拿出了海边灯塔的底稿。"
                    book=d.growth.view
                    assert book.context.select(book.mirror,book.index,again,clock())
                    checking=talk(again,cancel=True)
                    assert "scene24" not in checking and checking["v22"]["goal"]==ref and not checking["v22"]["shift"]
                    info.update(repairPrecedesScene=True)
                fresh=growth("restart",confirmed=True)
                assert not fresh["context"]["window"] and not fresh["context"]["matches"]
                assert "scene24" not in talk(query,cancel=True)
                return info

        for mixed in (False,True):
            with tempfile.TemporaryDirectory(prefix="Dorothy-2402-") as tmp:
                result["cases"].append(exercise(Path(tmp).resolve(),mixed))
        assert digest(model)==before
        result["sharedUnchanged"]=True
        return result


if __name__=="__main__":
    if len(sys.argv)!=2 or not __debug__:
        raise SystemExit("Pass a v2.4.0 application folder, not a profile.")
    print(json.dumps(run(Path(sys.argv[1]).resolve(strict=True)),ensure_ascii=False,allow_nan=False))
