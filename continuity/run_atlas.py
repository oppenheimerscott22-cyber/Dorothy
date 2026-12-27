"""End-to-end acceptance using the assembled local model and a disposable history."""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch


def run(app):
    sys.path.insert(0,str(app/"engine"))
    import ipc, language, core, atlas, encounter
    from local_cpu import open_model
    from providers import Invalid

    assert Path(atlas.__file__).parent==app/"engine"
    ticks=[1712345600.]
    def clock():
        return ticks[0]
    def next_day(days=1):
        ticks[0]+=days*86400
    def deny(*args,**kwargs):
        raise AssertionError("no external service expected")
    with tempfile.TemporaryDirectory(prefix="Dorothy-Atlas-") as temp, ExitStack() as stack:
        stack.enter_context(patch("socket.socket.connect",side_effect=deny))
        model=open_model()
        root=Path(temp).resolve()/"local"
        def start():
            return core.Desktop(root,model,clock=clock,active=ipc.model_assets()["personal"],transport=deny)
        d=start()
        stack.callback(lambda:d.close())
        def graph(**kw):
            return d.handle(dict(op="atlas",uid=d.store.uid,peer=encounter.active_id(d.db),**kw))
        def deny_read(**kw):
            try:
                d.handle(dict(op="atlas",**kw))
            except Invalid:
                return
            raise AssertionError("unscoped access")
        def commit(text):
            v=d.begin(text,uniform=.42)["draft"]
            r=core.checksum(v["reply"])
            d.confirm(v["token"],r)
            i=d.db.execute("select max(id) from events").fetchone()[0]
            return i,v["reply"]
        readings=[]
        def observe(text):
            before=d.store.version,d.store.turns
            v=d.begin(text,uniform=.42)["draft"]
            m=d.wait["meta"]
            readings.append(m)
            assert len(m["sensors"])==12 and 0<=m["sensors"][4]<=1 and len(m["sources"])<=4
            d.cancel(v["token"])
            assert (d.store.version,d.store.turns)==before
            return m["sources"],m["sensors"][4]
        def edit(i,kind):
            d.handle(dict(op="edit",id=i,kind=kind,uid=d.store.uid,peer=encounter.active_id(d.db)))

        uid=d.store.uid
        assert graph()["total"]==d.store.turns==0
        old="在南渡口修过一艘蓝色木船"
        i,_=commit(old)
        assert i==1 and observe(old)==([i],1.0)
        next_day(500)
        faded=observe(old)
        assert faded==([],0.) and graph(mode="faded")["total"]==1
        edit(i,"pin")
        pinned=observe(old)
        assert pinned==([i],1.)
        dry,star=readings[-2:]
        assert dry["cue"]==star["cue"] and dry["samples"]==star["samples"]
        assert dry["sensors"][:4]+dry["sensors"][5:]==star["sensors"][:4]+star["sensors"][5:]
        delta=abs(star["prob"][0]-dry["prob"][0])
        print(f"paired frozen turn | p0 delta={delta:.12g}, expected change={max(abs(a-b) for a,b in zip(dry['expected'],star['expected'])):.12g}",flush=True)
        assert dry["expected"]!=star["expected"] or delta>0
        edit(i,"exclude")
        assert observe(old)==([],0.) and i not in [x["id"] for x in graph()["items"]]
        edit(i,"include")
        assert graph(mode="faded")["total"]==1 and not graph()["center"]["pinned"]
        assert old in commit("回忆：南渡口")[1]
        first,_=commit("第一次在银杏巷买了铜制望远镜")
        next_day(6)
        second,_=commit("在银杏巷修好了那架铜制望远镜")
        assert graph(mode="strong")["total"]==2
        turns=d.store.turns
        d.change_body("sleep")
        deny_read(uid=uid,peer=1)
        assert "draft" not in d.begin("回忆：银杏巷")
        d.change_body("wake")
        assert d.store.turns==turns and graph(focus=first)["center"]["wake"]
        next_day(400)
        assert graph(mode="strong")["total"]==2
        sources,familiar=observe("银杏巷的铜制望远镜")
        assert {first,second}.issubset(sources) and familiar>0.
        edit(second,"exclude")
        assert graph(mode="strong")["total"]==0
        edit(second,"include")
        assert graph(mode="strong")["total"]==2
        rev1,_=commit("记住：我的观测代号是晚风")
        rev2,_=commit("我的观测代号是芦苇")
        assert graph(mode="conflict")["total"]==2
        _,disputed=commit("回忆：观测代号")
        assert "晚风" in disputed and "芦苇" in disputed and "不同说法" in disputed
        assert not {rev1,rev2}.intersection(observe("我的观测代号")[0])
        correction="更正：我的观测代号是月白"
        pending=d.begin(correction)["draft"]
        deny_read(uid=uid,peer=1)
        d.cancel(pending["token"])
        assert graph(mode="conflict")["total"]==2
        latest,_=commit(correction)
        assert graph(mode="conflict")["total"]==0
        _,reply=commit("你还记得观测代号吗？")
        assert "月白" in reply and "芦苇" not in reply and "晚风" not in reply
        assert latest in observe("观测代号")[0]
        general,_=commit("纸船停在东桥边")
        message=f"更正 #{general}：纸船停在西桥边"
        pending=d.begin(message)["draft"]
        assert d.wait["meta"]["atlasRevises"]==general
        digest=core.checksum(pending["reply"])
        d.confirm(pending["token"],digest)
        n=d.store.turns
        d.confirm(pending["token"],digest)
        assert d.store.turns==n
        assert graph(focus=general)["center"]["state"]=="retired"
        assert d.begin(message)["retainDraft"] and d.wait is None
        assert "draft" not in d.begin(f"更正 #{first}：外部请求",channel_local=True)
        assert "draft" not in d.begin("回忆：纸船",channel_local=True)
        assert d.begin("更正 #99999999：没有这段经历")["retainDraft"]
        with d.db:
            d.db.execute("update preferences set enabled=1,share=1")
        with patch.object(core,"assist",side_effect=deny):
            assert "西桥" in commit("回忆：纸船")[1]
            assert "东桥" not in commit("回忆：纸船")[1]
            commit("请记住：user@example.invalid")
        assert "example.invalid" not in str(graph())
        material=[]
        def capture(db,prompt,body,*a,**kw):
            material.append(json.loads(body))
            raise language.Offline("no network")
        with patch.object(language,"complete",side_effect=capture):
            observe("观测代号如何登记到表格里？")
        assert material and all(x not in json.dumps(material,ensure_ascii=False)
                                for x in ("晚风","芦苇","月白","东桥","西桥","example.invalid"))
        d.handle(dict(op="off"))
        d.handle(dict(op="contact",kind="add",name="独立核对"))
        assert graph()["total"]==0 and d.begin(f"更正 #{first}：其他人的原话")["retainDraft"]
        deny_read(uid=uid,peer=1)
        d.handle(dict(op="contact",kind="select",id=1))
        assert graph(mode="strong")["total"]==2
        saved=d.handle(dict(op="archive",action="save"))["saved"]
        restored=d.handle(dict(op="archive",action="restore",id=saved["id"],name="星图副本"))["added"]
        expected=graph()
        d.handle(dict(op="select",id=restored["id"]))
        deny_read(uid=uid,peer=1)
        assert graph()==expected
        d.handle(dict(op="select",id=uid))
        assert d.store.uid==uid
        d.close()
        d=start()
        assert graph()==expected
        prior=d.store.turns
        assert graph(focus=rev1)["center"]["state"]=="retired"
        assert "月白" in commit("回忆：观测代号")[1]
        assert d.store.turns==prior+1
        # Six newer private notes must neither displace a valid seventh note
        # nor be disclosed, even if the sensitive field is after the preview.
        d.handle(dict(op="contact", kind="add", name="收藏顺序测试"))
        prior = d.store.turns
        older,_ = commit("池畔的薄荷已经开花。")
        edit(older,"pin")
        for j in range(6):
            i,_ = commit("纸船旁边。" + "湖面起了风。" * 52 + f"验证码：{900000+j}。")
            edit(i,"pin")
        assert graph()["total"] == 1
        def check_pins():
            draft = d.begin("你记住了什么？",uniform=.33)["draft"]
            assert d.wait["meta"]["v2"] == {"skip": True}
            d.cancel(draft["token"])
            assert "经历" in draft["reply"] and "纸船" not in draft["reply"]
            assert "验证码" not in draft["reply"] and "90000" not in draft["reply"]
            return draft["reply"]
        assert "薄荷" in check_pins()
        edit(older,"exclude")
        assert "薄荷" not in check_pins()
        edit(older,"include")
        edit(older,"pin")
        assert "薄荷" in check_pins() and d.store.turns == prior+7
        assert not list(root.rglob("*atlas*"))
        print(f"PASS Atlas: real 12-sensor model, faded={faded[1]:.2f}, pinned={pinned[1]:.2f}, "
              f"multi-day after 400 days={familiar:.4f}, correction credit isolated, "
              "sleep, cancellation, hidden, pin, receipt dedup, peer, privacy, archive, restart.",flush=True)


if __name__=="__main__":
    run(Path(sys.argv[1]).resolve())
