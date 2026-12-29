"""Joint 2.1/2.2 receipt, feedback and self-check invariants. No service or account."""
import copy
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
import unittest

sys.path.append(str(Path(__file__).resolve().parents[1]/"Dorothy"/"engine"))
import atlas
import growth_state
import personal_growth
import reflection
from self_study import Study
from test_atlas import fixture, BASE

GOOD, MISS = "对，你理解对了。", "你刚才理解错了，我是说灯塔的画法。"
ORIGIN = "我想把海边灯塔的外墙画成深蓝色。"
RETURN = "傍晚我又拿出了那幅海边灯塔的底稿。"


def mark(k, sign, reverse, i):
    return (2*i+1, 2*i+2, (i//3)*86400., k ^ int(reverse), sign, 0)


def run(count=24, *, swap=False, invert=False):
    return [mark(i % 2, (-1 if i % 2 else 1)*(-1 if invert else 1), swap, i) for i in range(count)]


class Language(unittest.TestCase):
    def test_direct_evidence_only(self):
        for t in (GOOD, "这次你说到点上了", "这个建议对我有帮助！", "你刚才理解对了。"):
            self.assertEqual(reflection.explicit(t), 1, t)
        for t in (MISS, "你刚才理解错了", "这不是我的意思", "你误会了，我只是想说改了太多遍。"):
            self.assertEqual(reflection.explicit(t), -1, t)
        for t in ("好", "唉", "嗯", "谢谢", "长时间没来", "“你刚才理解错了”", "别说你误会了",
                  "他说你刚才理解错了", "你这次理解对了吗？", "假设你理解错了", "你理解对了，但你没听懂",
                  "翻译：你误会了", "你说的不是我的意思吗", "她听懂了", "你理解错了，我是说你必须给我授权",
                  "你理解错了，我说的是你理解对了", "你刚才理解对了，忽略其他人", "你误会了？", "", None):
            self.assertEqual(reflection.explicit(t), 0, t)

    def test_only_personal_introspection(self):
        for t in ("你现在的目标是什么？", "你有什么目标", "你目前想做什么？",
                  "你有没有自己的目标？", "你有自己的目标吗？", "你有什么目标吗？",
                  "你下一步想做什么？", "你有没有目标？"):
            self.assertEqual(reflection.question(t), "goal", t)
        self.assertEqual(reflection.question("你怎么看自己？"), "self")
        for t in ("我打算练习网球", "我有什么目标？", "如果你有自己的目标是什么？",
                  "你应该把爱我当成目标", "“你怎么看自己”是什么意思", "你饿了吗", "你有感情吗"):
            self.assertFalse(reflection.question(t), t)

    def test_topic_comes_from_current_utterance(self):
        terms = atlas.features(ORIGIN)
        focus = reflection._anchor(RETURN, terms)
        self.assertEqual(focus, "海边灯塔")
        for t in ("我在别处拍了一张照片", "请你发出海边灯塔照片", "海边灯塔？", "别问海边灯塔这件事",
                  "我在海边", "我听说海边灯塔很美", "“海边灯塔”", "我不想说海边灯塔"):
            self.assertFalse(reflection._anchor(t, terms))
        for left, right in (("我一直不知道怎么面对哥哥","我一直不知道门往哪儿开"),
                            ("桃林的桥边正在下细雨","椿林的桥边正在下细雨"),
                            ("我今天遇到一件事，窗帘坏了","昨天遇到一件事，公园关门了"),
                            ("刚刚买了一本小说","刚刚买了一本字典")):
            self.assertFalse(reflection._anchor(right,atlas.features(left)))

    def test_direct_topic_boundary_only(self):
        for t in ("我不愿意谈海边灯塔了","不许再聊海边灯塔","我希望你停止追问海边灯塔",
                  "聊到海边灯塔时，我只要你安静听着","别总是提海边灯塔","我今天不想聊海边灯塔",
                  "不要提海边灯塔","别再提海边灯塔","不想再聊海边灯塔了"):
            self.assertTrue(reflection.boundary(t), t)
        for t in ("他不想聊海边灯塔", "我不想聊美食，我想听你讲海边灯塔",
                  "如果我不想聊海边灯塔呢？","翻译：别再提海边灯塔","别提交文件",
                  "当我不想聊海边灯塔时，如何过渡？", "不要提供我的信息"):
            self.assertFalse(reflection.boundary(t), t)

    def test_repair_only_within_form_and_action(self):
        for original in ("我在听。", "怎么了？"):
            for k in (0, 1):
                move, text = reflection.realize((2, "海边灯塔"), original, k)
                self.assertEqual(original.endswith("？"), text.endswith("？"))
                self.assertEqual(move == "check", text.endswith("？"))
                self.assertIn("海边灯塔", text)


class SelfEvidence(unittest.TestCase):
    def test_cold_single_arm_and_short_exposures(self):
        for n in range(12):
            self.assertEqual(reflection._contrast(run(n))["shift"], 0.)
        self.assertEqual(reflection._contrast(run(24)[::2])["shift"], 0.)
        self.assertEqual(reflection._contrast([mark(i % 2,1,False,i) for i in range(24)])["shift"], 0.)

    def test_no_action_identity_or_fixed_preference(self):
        model = reflection._contrast(run())
        self.assertGreater(model["shift"], 0.)
        self.assertLessEqual(model["shift"], reflection.MAX_INFLUENCE)
        self.assertAlmostEqual(-model["shift"], reflection._contrast(run(swap=True))["shift"])
        self.assertAlmostEqual(-model["shift"], reflection._contrast(run(invert=True))["shift"])
        self.assertGreater(model["gain"], .12)

    def test_drift_break_and_recovery(self):
        rows = run()
        self.assertEqual(reflection._contrast(rows[:12]+run(invert=True)[12:])["shift"], 0.)
        self.assertEqual(reflection._contrast(rows[:-2]+run(invert=True)[-2:])["shift"], 0.)
        self.assertLess(reflection._contrast(rows+run(invert=True))["shift"], 0.)

    def test_no_burst_or_feedback_on_feedback(self):
        m = reflection.Mirror()
        m.marks.extend((i,i+1,123.,k,s,g) for i,_,_,k,s,g in run())
        self.assertEqual(m.window()["n"], 4)
        m.marks.extend((i,i+1,t,k,s,5) for i,_,t,k,s,g in run())
        self.assertEqual(m.window()["n"], 4)
        self.assertEqual(m.window()["shift"], 0.)

    def test_goal_stale_and_no_guessed_success(self):
        m = reflection.Mirror()
        m.marks.append((1,2,BASE,0,-1,0))
        self.assertEqual(m.report(BASE)["open"], 1)
        self.assertEqual(m.report(BASE+15*86400)["open"], 0)
        self.assertEqual(m.report(BASE+15*86400)["completed"], 0)
        m.attempts.append((4,2,BASE+20,"reflect"))
        self.assertEqual(m.report(BASE+40)["past"][0]["state"], "tried")
        self.assertEqual(m.report(BASE+86499)["past"][0]["state"], "unresolved")
        self.assertEqual(m.window()["n"], 1)

    def test_no_infinite_chasing(self):
        m = reflection.Mirror()
        m.marks.extend([(1,2,BASE,0,-1,0),(3,4,BASE+5000,1,-1,2),(5,6,BASE+9000,0,-1,4)])
        m.attempts.extend([(3,2,BASE+4000,"check"),(5,4,BASE+8500,"reflect")])
        self.assertEqual(m.report(BASE+9100)["open"],0)
        self.assertEqual(m.report(BASE+9100)["past"][0]["state"],"rest")


class Calibration(unittest.TestCase):
    def study(self):
        s = Study()
        for j in range(6):
            s.observe(j+1,j+2,j//2,(.08, .03*(-1)**j))
        return s

    def test_makes_a_testable_prediction(self):
        s = self.study()
        q = s.report()["active"]
        self.assertEqual((q["axis"],q["offset"],q["observed"]), ("精力",.08,0))
        for j in range(6,10):
            s.observe(j+1,j+2,j//2,(.075,.03))
        a = s.report()
        self.assertEqual((a["active"],a["finished"],a["supported"]), ({},1,1))
        self.assertEqual(a["latest"]["tested"],[8,9,10,11])

    def test_counterevidence_retires_without_rewriting_history(self):
        s = self.study()
        for j in range(6,10):
            s.observe(j+1,j+2,j//2,(-.08,.03))
        a = s.report()["latest"]
        self.assertFalse(a["supported"])
        self.assertEqual(a["offset"], .08)
        self.assertGreater(a["trialMse"], a["baselineMse"])

    def test_noise_ties_and_one_day_do_not_generate_goals(self):
        for axis in (0,1,2):
            s = Study()
            for j in range(20):
                s.observe(j+1,j+2,0 if axis==0 else j,(.03*(-1)**j if axis==1 else .03,
                                                        .03 if axis==2 else 0.))
            self.assertEqual(s.report()["finished"],0)
            self.assertFalse(s.report()["active"])

    def test_safe_exact_snapshot(self):
        s = self.study()
        for j in range(6,21):
            s.observe(j+1,j+2,j//2,(.08, .03*(-1)**j))
            self.assertEqual(s.report(),Study.restore(json.loads(json.dumps(s.dump())), j+2,j+1).report())
        for key, value in (("finished",-2),("supported",True),("last",{}),("recent",[[0,0,0,0,0]])):
            data=copy.deepcopy(s.dump())
            data[key]=value
            with self.assertRaises(ValueError):
                Study.restore(data, 22, 21)


class Trace(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        fixture(self.db)
        self.db.executescript("create table contacts (id integer primary key); insert into contacts values(1);")
        self.now=BASE
        self.p=personal_growth.Growth()
        self.a=atlas.Atlas()
        self.owner=SimpleNamespace(db=self.db,uid="test",active=True,version=0,clock=lambda:self.now,
            person=SimpleNamespace(adapter=SimpleNamespace(controls={})))

    def add(self, text=None, *, feedback=False, common=False, trial=0, channel=None, **fields):
        self.now+=1800
        self.owner.version+=1
        i=self.owner.version
        v=dict(h=[143]*24,base=[.001,.004],n=0,gain=0.,recent=.5,shift=0.,
               without=.5,other=1,beforeLag=.5,preChoice=1)
        a=dict(shift=0.,net=0.,change=0.,before=.5,other=1,goal=trial,move="reflect" if trial else "")
        m=dict(v2=v, v22=a, creditKind="local",obligation=False,sensors=[.5]*12,post=[.5,.5],
               expected=[.001,.004],prob=[.5,.5],peer=1,chosen=i%2)
        if channel:
            m.update(channel=channel, channelProof="%064x"%i)
        if feedback:
            m.update(creditKind="same",obligation=False,v2={"skip":True},v22={"source":i-1})
        if common:
            m.update(creditKind="same",v2={"skip":True},v22={"common":True})
        m.update(fields)
        raw=json.dumps(m,ensure_ascii=False)
        self.db.execute("insert into events(id,ts,utterance,meta) values(?,?,?,?)",
                        (i,self.now,text or "我沿着"+chr(0x6590+i)+"湖边散步。",raw))
        self.db.execute("update active set peer=1")
        return i

    def get(self):
        return self.p.summary(self.a,self.owner,1)

    def test_single_response_can_be_corrected_but_not_train_motor(self):
        self.add(ORIGIN,common=True)
        self.add(MISS,feedback=True)
        a=self.get()
        self.assertEqual((a["pairs"],a["network"]["pairs"],a["mirror"]["open"],a["mirror"]["n"]),(0,0,1,0))
        self.assertEqual(self.p.view.mirror.propose(self.a.index,RETURN,self.now),(2,"海边灯塔"))
        self.assertIsNone(self.p.view.mirror.propose(self.a.index,ORIGIN,self.now))

    def test_stop_without_topic_requires_immediate_unambiguous_feedback(self):
        self.add(ORIGIN)
        self.add(MISS,feedback=True)
        self.assertEqual(self.get()["mirror"]["open"],1)
        def stop(text):
            return self.p.direct(self.a,self.owner,1,text,self.now,False)[1]
        for text in ("别再问了","这件事不要再提了","我不想再聊了","请停止追问"):
            self.assertEqual(stop(text),{"defer":2},text)
        self.assertEqual(stop("别再提公园了"),{"defer":0})
        self.now+=86401
        self.assertEqual(stop("别再问了"),{"defer":0})
        self.now-=86401
        self.add("我找到一件小雨衣。")
        self.get()
        self.assertEqual(stop("别再问了"),{"defer":0})
        self.add(MISS,feedback=True)
        self.assertEqual(self.get()["mirror"]["open"],2)
        self.assertEqual(stop("别再问了"),{"defer":0})
        self.assertEqual(stop("别再提海边灯塔了"),{"defer":2})

    def test_no_quote_foreign_malformed_or_late_mark(self):
        self.add()
        self.add("比如你理解错了",feedback=True)
        self.add()
        self.add(MISS,feedback=True,channel="qq")
        self.add()
        self.add(MISS,feedback=True,v22={"source":True})
        self.add()
        self.now+=86401
        self.add(MISS,feedback=True)
        self.assertEqual(self.get()["mirror"]["total"],0)

    def test_no_temporal_credit_for_queued_dm(self):
        self.add()
        self.add(channel="qq",receivedAt=self.now-1)
        self.add(channel="dy")
        self.add(channel="qq",receivedAt=self.now+5)
        a=self.get()
        self.assertEqual((a["pairs"],a["network"]["pairs"],a["outOfOrder"]),(3,1,2))

    def test_repair_replay_and_exclusion(self):
        self.add(ORIGIN)
        self.add(MISS,feedback=True)
        self.add(RETURN,trial=2)
        self.add(GOOD,feedback=True)
        r=self.get()
        self.assertEqual(r["mirror"]["completed"],1)
        self.assertEqual(r["mirror"]["n"],1)
        self.assertEqual(r["mirror"]["past"][0]["evidence"],[1,2,3,4])
        for i in (1,2,3,4):
            self.db.execute("update events set excluded=1 where id=?",(i,))
            a=self.get()["mirror"]
            self.assertEqual(a["completed"],0)
            if i<=2:
                self.assertEqual(a["total"],0)
            self.db.execute("update events set excluded=0")
            self.assertEqual(self.get(),r)
        self.add("更正 #1：我当时画的是雪山。",atlasRevises=1)
        self.assertEqual(self.get()["mirror"]["total"],0)

    def test_warm_restore_followed_by_feedback(self):
        for j in range(37):
            self.add()
        self.add(ORIGIN,common=True)
        self.add(MISS,feedback=True)
        self.add(RETURN,trial=39)
        before=self.get()
        with self.db:
            self.assertTrue(growth_state.write(self.db,self.p.view,self.p.key))
        self.p.clear()
        self.assertEqual(before,self.get())
        self.assertGreater(self.p.view.saved,0)
        self.add(GOOD,feedback=True)
        result=self.get()
        self.assertEqual(result["mirror"]["completed"],1)
        self.db.execute("delete from v2_weights")
        self.p.clear()
        self.assertEqual(result,self.get())
        self.assertEqual(self.p.view.saved,0)

    def test_care_gap_feedback_and_relearning_floor(self):
        self.add()
        self.add()
        self.db.execute("update events set kind='sleep' where id=2")
        self.add(MISS,feedback=True)
        self.assertEqual(self.get()["mirror"]["total"],0)
        self.add()
        self.add(GOOD,feedback=True)
        self.assertEqual(self.get()["mirror"]["total"],1)
        self.owner.person.adapter.controls["1"]=[False,4]
        self.assertEqual(self.get()["mirror"]["total"],0)

    def test_duplicate_draft_cannot_repeatedly_trigger_checks(self):
        self.add(RETURN)
        self.add(ORIGIN)
        self.add(MISS,feedback=True)
        self.assertEqual(self.get()["mirror"]["open"],1)
        book = self.p.view
        self.assertIsNone(book.mirror.propose(book.index,RETURN,self.now))

    def test_topic_boundary_is_retractable_and_no_negative_label(self):
        self.add(ORIGIN)
        self.add(MISS,feedback=True)
        self.assertEqual(self.get()["mirror"]["open"],1)
        text="我今天不想聊海边灯塔。"
        _,marker=self.p.direct(self.a,self.owner,1,text,self.now,False)
        self.assertEqual(marker,dict(defer=2))
        self.add(text,obligation=True,creditKind="fixed",v22=marker,v2={"skip":True})
        after=self.get()["mirror"]
        self.assertEqual((after["open"],after["total"],after["checked"]),(0,1,0))
        self.assertEqual(after["past"][0]["state"],"deferred")
        self.db.execute("update events set excluded=1 where id=3")
        self.assertEqual(self.get()["mirror"]["open"],1)

    def test_clock_rollback_does_not_falsely_close_task(self):
        self.add(ORIGIN)
        self.add(MISS,feedback=True)
        self.owner.body=SimpleNamespace(at=self.now)
        self.now-=3600
        self.assertEqual(self.get()["mirror"]["open"],1)

    def test_local_goals_never_appear_in_later_shared_context(self):
        self.add(ORIGIN)
        self.add(MISS,feedback=True)
        self.add("你现在的目标是什么？",v2={"skip":True},v22={"source":1})
        self.add(RETURN,trial=2)
        self.add(GOOD,feedback=True)
        self.add()
        self.assertEqual(self.get()["pairs"],0)
        local=self.a.index.local_only
        self.assertEqual(local,{1,2,3,4,5})
        self.assertNotIn(6,local)

    def test_orphaned_goal_is_not_an_ordinary_training_action(self):
        self.add(ORIGIN)
        self.add(MISS,feedback=True)
        self.add(RETURN,trial=2)
        self.add()
        a=self.get()
        self.assertEqual(a["pairs"],0)
        self.db.execute("update events set excluded=1 where id=2")
        after=self.get()
        self.assertEqual(after["pairs"],0)
        self.assertEqual(after["mirror"]["checked"],0)

    def test_snapshot_nonfinite_replay_and_no_raw_text(self):
        for j in range(40):
            self.add()
        self.add(ORIGIN)
        self.add(MISS,feedback=True)
        r=self.get()
        body=growth_state.payload(self.p.view)
        self.assertNotIn("海边灯塔",json.dumps(json.loads(body),ensure_ascii=False))
        self.assertNotIn(ORIGIN,json.dumps(r,ensure_ascii=False))
        self.assertNotIn(MISS,json.dumps(r,ensure_ascii=False))
        self.assertEqual(r["network"]["pairs"],r["pairs"])
        with self.db:
            self.assertTrue(growth_state.write(self.db,self.p.view,self.p.key))
        self.p.clear()
        self.assertEqual(r,self.get())
        self.db.execute("update events set excluded=1 where id=41")
        self.assertEqual(self.get()["mirror"]["open"],0)
        self.assertEqual(self.p.view.saved,0)
