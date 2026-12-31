"""Projection invariants with synthetic in-memory rows; no user data or model."""
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from unittest import TestCase

sys.path.append(str(Path(__file__).resolve().parents[1]/"Dorothy"/"engine"))
import atlas as a

BASE=1712345600.


def fixture(db):
    db.executescript("""
    create table events(id integer primary key,kind text default 'turn',ts real,utterance text,
        response text default 'not a source',pinned integer default 0,cycles integer default 0,
        meta text default '{}',excluded integer default 0,peer integer default 1);
    create table active(peer integer);
    insert into active values(1);
    create view current_events as select * from events
        where peer=(select peer from active);
    """)


class AtlasTests(TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        fixture(self.db)
        self.engine=a.Atlas()
        self.store=SimpleNamespace(uid="a",version=0,body=SimpleNamespace(asleep=False))
        self.now=BASE
        self.peer=1

    def add(self,text,days=0,peer=1,pin=0,wake=0,meta=None):
        self.now=BASE+days*a.DAY
        id=self.db.execute("""insert into events(ts,utterance,peer,pinned,cycles,meta)
               values(?,?,?,?,?,?)""",(self.now,text,peer,pin,wake,json.dumps(meta or {}))).lastrowid
        self.store.version+=1
        return id

    def graph(self,**kw):
        return self.engine.page(self.db,self.store,self.peer,dict(uid="a",peer=self.peer,**kw),self.now)

    @property
    def idx(self):
        return self.engine.sync(self.db,"a",self.peer,self.store.version)

    def add_note(self,raw,value=None,peer=1):
        self.db.execute("create table if not exists current_notes(src integer primary key,k text,v text)")
        i=self.add(raw,peer=peer,pin=1)
        self.db.execute("insert into current_notes values(?,?,?)",(i,"note:test",value or raw))
        return i

    def saved(self):
        idx=self.idx
        self.db.create_function("atlas_ok",1,lambda i:int(idx.strength(i,self.now)>0.))
        changes=self.db.total_changes
        report=a.saved_recall(self.db)
        self.assertEqual(self.db.total_changes,changes)
        return report

    def test_saved_filters_before_five_and_preserves_order(self):
        for word in "甲乙丙丁戊己":
            self.add_note("石桥边的第"+word+"棵树还在。")
        for n in range(8):
            self.add_note("折纸船。"+"很长的无关内容。"*45+f"验证码：{500000+n}。","折纸船。")
        report=self.saved()
        self.assertNotIn("折纸船",report)
        self.assertNotIn("第甲",report)
        self.assertEqual(report.count("· "),5)
        self.assertLess(report.index("第己"),report.index("第乙"))

    def test_saved_checks_value_as_well_as_actual_source(self):
        self.add_note("旁边有几片芦苇。","黄昏。"+"草木摇摆。"*30+"邮箱 demo@example.invalid")
        self.add_note("窗边开了一朵花。","画册上的验证码：009911")
        self.add_note("湖面有风帆。")
        reply=self.saved()
        self.assertIn("风帆",reply)
        self.assertNotRegex(reply,"黄昏|邮箱|画册|009911|验证码")

    def test_hidden_and_empty_saved_replies_do_not_confirm_private_items(self):
        i=self.add_note("地图背面有验证码：101011。")
        self.add_note("另一对象收藏的荷塘。",peer=2)
        filtered=self.saved()
        self.db.execute("delete from current_notes where src=?",(i,))
        self.assertEqual(self.saved(),filtered)
        self.assertIn("经历",filtered)
        self.assertNotRegex(filtered,"地图|荷塘|101011")

    def test_saved_retraction_and_conflict_do_not_reveal_older_notes(self):
        i=self.add_note("沿途看见一只夜鹭。")
        self.add_note("我的观测代号是琥珀。")
        self.add_note("我的观测代号是青瓷。")
        self.assertIn("夜鹭",self.saved())
        self.db.execute("update events set excluded=1 where id=?",(i,))
        self.assertNotRegex(self.saved(),"夜鹭|琥珀|青瓷")

    def test_empty_and_no_side_effect(self):
        before=self.db.total_changes
        self.assertFalse(self.graph()["items"])
        self.assertIsNone(self.graph()["center"])
        self.assertEqual(self.db.total_changes,before)
        self.assertEqual(self.db.execute("select count(*) from sqlite_master where name like 'atlas%'").fetchone()[0],0)

    def test_private_words_proof_and_queries(self):
        self.add("我在操场听见过雨声")
        self.add("我的密码是不能回显的1234")
        self.add("请记住：user@example.invalid")
        self.add("回忆：雨声")
        self.add("你还记得雨声吗？")
        self.add("更正 #1：这行文字没有任何可信的回执标记")
        self.add("转发的公开素材",meta={"channel":"public"})
        self.add("未核对的私信",meta={"channel":"qq"})
        self.add("带来源的私信",meta={"channel":"dy","channelProof":"a"*64})
        self.add("更正 #1：来自外部",meta={"channel":"qq","channelProof":"b"*64,"atlasRevises":1})
        self.db.execute("insert into events(kind,ts,utterance) values('wake',?,'非聊天事件')",(BASE,))
        g=self.graph()
        self.assertEqual([(r["id"],r["channel"]) for r in g["items"]],[(9,"抖音"),(1,"桌面")])
        self.assertNotIn("not a source",str(g))
        self.assertFalse(self.idx.retired)

    def test_permission_checks(self):
        self.add("只属于第一人")
        self.add("另一位同伴",peer=2)
        for q in (dict(uid="x",peer=1),dict(uid="a",peer=True),dict(uid="a",peer=2),
                  dict(uid="a",peer=1,mode="raw"),dict(uid="a",peer=1,offset=-1),
                  dict(uid="a",peer=1,focus=True),dict(uid="a",peer=1,query="x"*161),
                  dict(uid="a",peer=1,query="user@example.invalid")):
            with self.assertRaises(ValueError):
                self.engine.page(self.db,self.store,1,q,self.now)
        self.assertNotIn("同伴",str(self.graph(focus=2)))
        self.peer=2
        self.db.execute("update active set peer=2")
        self.assertNotIn("第一人",str(self.graph()))
        self.store.body.asleep=True
        with self.assertRaises(ValueError):
            self.graph()

    def test_distinct_days_not_repeated_copy(self):
        phrase="我在月台拍下了最后一班列车"
        self.add(phrase)
        self.add(phrase+"。",2)
        self.add(phrase,5)
        self.assertEqual(self.graph()["counts"]["strong"],0)
        self.add("我在月台等着最后一班列车出发",9)
        strong=self.graph(mode="strong")
        self.assertEqual(strong["total"],2)
        self.assertEqual(strong["center"]["days"],2)
        self.assertTrue(strong["links"][0]["reason"].startswith("共同片段"))
        self.assertEqual(self.graph(query="#1")["center"]["days"],2)
        self.db.execute("update events set excluded=1 where id=4")
        self.assertEqual(self.graph()["counts"]["strong"],0)

    def test_same_day_does_not_count_twice(self):
        self.add("我在月台等最后一班列车")
        self.add("我在月台坐上了最后一班列车")
        self.assertEqual(self.graph()["counts"]["strong"],0)

    def test_one_explicit_association_without_echoing_hidden_evidence(self):
        self.add("我在银杏巷清理古董铜制望远镜的镜片")
        self.add("古董铜制望远镜的镜片映出月亮",3)
        reply=self.idx.lookup(self.db,"银杏巷",self.now)
        self.assertIn("相连的原话",reply.exact)
        self.assertIn("月亮",reply.exact)
        self.assertEqual([r["id"] for r in reply.related],[1,2])
        self.db.execute("update events set excluded=1 where id=2")
        self.assertNotIn("月亮",self.idx.lookup(self.db,"银杏巷",self.now).exact)

    def test_numbered_template_does_not_form_independent_support(self):
        for day in range(120):
            self.add("今天我沿着河边散步，经过第 "+str(day)+" 座桥。",day)
        self.assertEqual(self.graph()["counts"]["strong"],0)
        self.assertTrue(self.graph()["links"])

    def test_literal_middle_of_long_turn_without_leaking_private_suffix(self):
        self.add("山路"*230+"你看到夜航信号了吗"+"海风"*230)
        self.add("山路"*225+"飞鸟踪迹"+"海风"*235+" 密码是TEST000")
        self.assertIn("夜航信号",self.idx.lookup(self.db,"夜航信号",self.now).exact)
        self.assertFalse(self.graph(query="飞鸟踪迹")["items"])
        self.assertEqual(self.graph(query="航")["center"]["id"],1)

    def test_form_fill_is_navigation_not_multi_day_evidence(self):
        for day,ch in enumerate("青赤紫黄绿"):
            self.add(f"记录点位{ch}山，登记班次{ch}组，填写巡查代号{ch}天。",day)
        self.assertFalse(self.graph(mode="strong")["items"])

    def test_age_and_wake_are_soft_not_erasure(self):
        i=self.add("薄雾里的南港渔船")
        j=self.add("远山下的北城钟声",wake=1)
        k=self.add("雪地上的狐狸足迹",pin=1)
        self.now+=330*a.DAY
        self.assertEqual(self.graph(mode="faded")["center"]["id"],i)
        self.assertEqual(self.idx.strength(i,self.now),0)
        self.assertGreater(self.idx.strength(j,self.now),0)
        self.assertEqual(self.idx.strength(k,self.now),1)
        self.assertFalse(self.idx.matches(a.features("南港渔船"),self.now))
        self.assertIn("南港渔船",self.idx.lookup(self.db,"南港渔船",self.now).exact)
        self.assertEqual(self.db.execute("select count(*) from events").fetchone()[0],3)

    def test_disputed_field_and_confirmed_group_revision(self):
        self.add("我的项目代号是木棉")
        self.add("我的项目代号是山茶",1)
        self.add("假如我的项目代号是月季",1)
        self.add("我的项目代号是菊花吗？",1)
        self.assertEqual(self.graph(mode="conflict")["total"],2)
        r=self.idx.lookup(self.db,"项目代号",self.now)
        self.assertIn("不同说法",r.exact)
        self.assertEqual({x["id"] for x in r.related},{1,2})
        self.assertFalse(self.idx.strength(1,self.now))
        self.add("更正：我的项目代号是青鸟",2,meta={"atlasField":1})
        self.assertEqual(self.graph(mode="conflict")["total"],0)
        self.assertEqual(set(self.idx.retired),{1,2})
        self.assertFalse(self.idx.strength(2,self.now))
        self.assertIn("青鸟",self.idx.lookup(self.db,"项目代号",self.now).exact)
        self.db.execute("update events set excluded=1 where id=5")
        self.assertEqual(self.graph(mode="conflict")["total"],2)

    def test_general_revision_and_restore(self):
        self.add("那家书店在沿江路")
        self.add("更正 #1：那家书店在清泉街",1,meta={"atlasRevises":1})
        self.add("更正 #2：那家书店搬到临海路了",3,meta={"atlasRevises":2})
        g=self.graph(mode="changes",focus=2)
        self.assertEqual(g["total"],3)
        self.assertEqual({i["id"] for i in g["links"]},{1,3})
        self.assertNotIn("沿江路",self.idx.lookup(self.db,"书店",self.now).exact)
        redirected=self.idx.lookup(self.db,"沿江路",self.now)
        self.assertIn("临海路",redirected.exact)
        self.assertNotIn("沿江路",redirected.exact)
        self.assertEqual([e["id"] for e in redirected.related],[3])
        self.assertFalse(self.idx.strength(1,self.now))
        self.db.execute("update events set excluded=1 where id=3")
        self.assertIn("清泉街",self.idx.lookup(self.db,"书店",self.now).exact)
        self.db.execute("update events set excluded=0 where id=3")
        self.assertNotIn("清泉街",self.idx.lookup(self.db,"书店",self.now).exact)

    def test_middle_retraction_hides_orphans_and_restores_chain(self):
        self.add("书店在沿江路")
        self.add("更正 #1：书店在清泉街",1,meta={"atlasRevises":1})
        self.add("更正 #2：书店搬到临海路了",3,meta={"atlasRevises":2})
        self.add("更正 #3：书店搬到柳桥了",4,meta={"atlasRevises":3})
        self.db.execute("update events set excluded=1 where id=2")
        self.assertEqual(set(self.idx.nodes),{1})
        self.assertEqual(self.idx.local_only,{1})
        self.assertIn("沿江路",self.idx.lookup(self.db,"书店",self.now).exact)
        self.db.execute("update events set excluded=0 where id=2")
        self.assertEqual(self.idx.retired,{1:2,2:3,3:4})
        self.assertIn("柳桥",self.idx.lookup(self.db,"书店",self.now).exact)
        self.db.execute("update events set excluded=1 where id=1")
        self.assertFalse(self.idx.nodes)

    def test_withdrawn_pair_blocks_sharing_without_hiding_local_recall(self):
        self.add("我想把海边灯塔的外墙画成深蓝色。")
        self.add("你把我的意思听反了。",meta={"v22":{"source":1}})
        self.add("我看见石桥上的一只雨燕。")
        self.add("另一位的记录",peer=2,meta={"v22":{"source":3}})
        for flag in (0,1,0):
            self.db.execute("update events set excluded=1 where peer=2")
            self.db.execute("update events set excluded=? where id=2",(flag,))
            self.assertIn(1,self.idx.local_only)
            self.assertNotIn(3,self.idx.local_only)
            self.assertIn("深蓝色",self.idx.lookup(self.db,"灯塔",self.now).exact)
            self.assertEqual(2 in self.idx.nodes,not flag)

    def test_repeated_field_and_many_alternatives_resolve_incrementally(self):
        for n in range(60):
            self.add("我的项目代号是木棉",n)
        self.add("我的项目代号是红梅",65)
        self.add("我的项目代号是白杨",68)
        self.assertEqual(self.graph(mode="conflict")["total"],62)
        self.add("更正 #61：我的项目代号是木棉",69,meta={"atlasRevises":61})
        self.assertEqual(self.graph(mode="conflict")["total"],62)
        self.add("更正 #62：我的项目代号是木棉",70,meta={"atlasRevises":62})
        self.assertEqual(self.graph(mode="conflict")["total"],0)
        self.assertEqual(self.graph(mode="changes")["total"],4)
        self.add("更正：我的项目代号是星云",80,meta={"atlasField":1})
        self.assertEqual(list(self.idx.heads["项目代号"].values()),["星云"])

    def test_no_correction_of_hidden_foreign_or_unsupported_claim(self):
        self.add("海边的沙丘")
        self.add("另一位旅客",peer=2)
        self.db.execute("update events set excluded=1 where id=1")
        for line in ("更正 #1：移到海岸另一侧","更正 #2：另一个人","更正：我的代号是夜航",
                     "更正 #1：","更正 #2：我的密码是测试000"):
            self.assertTrue(self.idx.correction(self.db,a.REVISION.match(line)).issue)
        for text in ("我喜欢周末看书","我的朋友不是李明","我的笔名是什么","我的一个朋友是阿月",
                     "我的住处是海边吗？","如果我的学校是云海中学","我的笔名是青山或者碧海"):
            self.assertIsNone(a.fact(text))

    def test_history_retrieval_older_than_recent_candidates(self):
        self.add("青铜灯塔的位置在东海岸",pin=1)
        for i in range(480):
            self.add(f"测试中的重复背景记录第{i}条",i+1)
        self.assertEqual(self.graph(query="青铜灯塔")["center"]["id"],1)
        self.assertEqual(self.graph(offset=7)["offset"],7)
        self.assertLessEqual(len(self.graph(offset=900)["items"]),a.PAGE)
        self.assertFalse(self.graph(query="例句不存在")["items"])

    def test_incremental_append_and_full_rebuild_match(self):
        self.add("我路过了湖畔的水杉")
        original=self.idx
        self.add("湖畔的水杉又长高了",14)
        self.db.execute("update active set peer=1")
        self.assertIs(original,self.idx)
        g=self.graph()
        self.engine.clear()
        self.assertEqual(g,self.graph())
        self.db.execute("update events set pinned=1 where id=1")
        self.assertNotEqual(g,self.graph())
