"""Contact-local conditional learning: deterministic synthetic receipts only."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.append(str(Path(__file__).resolve().parents[1]/"Dorothy"/"engine"))
import growth_state
import reflection as r
import situated as s
from run_situated import example, TOPICS, BASE


def row(i, at, group, motor, sign=None):
    return (2*i+1,2*i+2,at,motor,(1 if group==motor else -1) if sign is None else sign,0)


def table(days=6, direction=1):
    rows, inside = [],set()
    for i in range(4*days):
        group,k,_=example(i)
        x=row(i,BASE+(i//4)*r.DAY+300*(i%4),group,k)
        rows.append((*x[:4],direction*x[4],0))
        if not group:
            inside.add(x[0])
    return rows,inside


class Contrast(unittest.TestCase):
    def test_unlabelled_symmetry_and_no_double_count(self):
        rows,g=table()
        shift,info=s.contrast(rows,g,rows[-1][2],g)
        self.assertAlmostEqual(shift,.27)
        self.assertEqual(info,dict(inside=12,outside=12,days=6,recent=False,linked=12))
        for opposite in (table(direction=-1)[0],[(*x[:3],1-x[3],*x[4:]) for x in rows]):
            self.assertAlmostEqual(s.contrast(opposite,g,rows[-1][2],set())[0],-shift)
        self.assertAlmostEqual(s.contrast(rows,{x[0] for x in rows}-g,rows[-1][2],set())[0],-shift)
        self.assertEqual(r._contrast(rows)["shift"],0.)

    def test_half_window_bursts_and_small_groups(self):
        rows,g=table()
        self.assertIsNone(s.contrast(rows[:-1],g,rows[-1][2],set()))
        bad=[(*x[:4],-x[4] if k<12 else x[4],0) for k,x in enumerate(rows)]
        self.assertIsNone(s.contrast(bad,g,rows[-1][2],set()))
        burst=[(*x[:2],BASE,*x[3:]) for x in rows]
        self.assertEqual(len(s._eligible(burst,BASE)),4)
        self.assertEqual(s._eligible(rows,BASE-10),[])
        self.assertEqual(s._eligible(rows,rows[-1][2]+s.MAX_AGE+1),[])

    def test_exact_table_and_pooled_guard(self):
        self.assertAlmostEqual(r._tail(6,0,0,6),2/924)
        self.assertAlmostEqual(r._tail(6,0,0,6),r._tail(0,6,6,0))
        self.assertEqual(r._tail(3,3,3,3),1.)
        mirror=r.Mirror()
        for i in range(12):
            mirror.marks.append(row(i,BASE+(i//4)*r.DAY+i,0,i%2))
        self.assertGreater(mirror.window(mirror.marks[-1][2])["shift"],0.)
        future=BASE+52*r.DAY
        self.assertEqual(mirror.window(future)["shift"],0.)
        mirror.marks.append(row(12,future,0,0))
        self.assertEqual(mirror.window(future)["shift"],0.)
        self.assertEqual(mirror.window(future+200*r.DAY)["n"],0)
        mirror.marks[2]=row(2,BASE+2,1,0)
        self.assertGreater(r._contrast(list(mirror.marks)[:12])["shift"],0)
        self.assertEqual(r.screened(list(mirror.marks)[:12],.0025)["shift"],0.)

    def test_recent_requires_both_actions_in_both_groups(self):
        rows,g=table()
        last=rows[-1][2]+46*r.DAY
        self.assertIsNone(s.contrast(rows,g,last,set()))
        rows=[(*x[:2],x[2]+46*r.DAY if i>=20 and x[3]==1 else x[2],*x[3:])
              for i,x in enumerate(rows)]
        rows.sort(key=lambda x:x[2])
        self.assertIsNone(s.contrast(rows,g,rows[-1][2],set()))

    def test_time_channel_and_motor_confounders(self):
        rows,g=table()
        for key in (lambda x:(x[2],int(x[0] in g)),
                    lambda x:(x[2]+12*3600*(x[0] in g),None),
                    lambda x:(x[2]+12*3600*(x[4]>0),None)):
            stamps={x[0]:key(x) for x in rows}
            self.assertIsNone(s.contrast(rows,g,rows[-1][2]+12*3600,set(),anchors=stamps))

    def test_overlapping_routes_with_no_within_route_difference(self):
        # Both actions have three comparable days; *all* matched pairs
        # agree. Aggregate apparent preferences are caused only by route.
        rows,inside,anchors=[],set(),{}
        for i in range(48):
            day,j=divmod(i,4)
            k=j//2
            qq=(not j%2 or j==1 and day in (0,2,7) or j==3 and day in (1,3,6))
            x=row(i,BASE+day*r.DAY+3600*j,int(not qq),k)
            if not j%2:
                inside.add(x[0])
            anchors[x[0]]=(x[2],"qq" if qq else "dy")
            rows.append(x)
        self.assertTrue(s._supported(rows[0::2]) * s._supported(rows[1::2]) < 0)
        self.assertIsNone(s.contrast(rows,inside,rows[-1][2],set(anchors),anchors=anchors))

    def test_nearby_hours_can_still_perfectly_explain_every_label(self):
        rows,g=table(12)
        anchors={x[0]:((int(x[2]//r.DAY)*r.DAY)+3600*(1+int(x[0] not in g)+12*x[3]),None)
                 for x in rows}
        self.assertIsNone(s.contrast(rows,g,rows[-1][2]+r.DAY,set(),anchors=anchors))
        # Same feedback with interleaved slots: hour alone no longer predicts signs.
        mixed={x[0]:(anchors[x[0]][0]+(3600 if x[0] in g else -3600)*(j//4%2),None)
               for j,x in enumerate(rows)}
        self.assertIsNotNone(s.contrast(rows,g,rows[-1][2]+r.DAY,set(),anchors=mixed))

    def test_handoff_and_recent_reversal(self):
        old,g=table(12)
        new,h=table(6,-1)
        new=[(i+96,j+96,t+12*r.DAY,*tail) for i,j,t,*tail in new]
        g.update(i+96 for i in h)
        self.assertGreater(s.contrast(old,g,old[-1][2],set())[0],0)
        self.assertIsNone(s.contrast(old+new[:8],g,new[7][2],set()))
        shift,info=s.contrast(old+new,g,new[-1][2],set())
        self.assertLess(shift,0)
        self.assertTrue(info["recent"])


class Journal(unittest.TestCase):
    def journal(self):
        from test_reflection import Trace
        a=Trace()
        a.setUp()
        self.addCleanup(a.doCleanups)
        a.now=BASE
        return a

    def linked(self,t,text,*,receipt=False,channel="qq",token="a",**extra):
        fields=dict(channel=channel,receivedAt=t.now+1700.,link24=token*64)
        if receipt:
            fields.update(feedback24=True,v2={"skip":True},creditKind="same")
        fields.update(extra)
        i=t.add(text,**fields)
        if receipt:
            t.db.execute("update events set meta=json_remove(meta,'$.v22') where id=?",(i,))
        return i

    def fill(self,t,mixed=True,modify=None):
        start=t.now
        for i in range(24):
            if not i%4:
                t.now=start+(i//4)*r.DAY
            group,k,text=example(i)
            # Vary time-of-day order independently of the sign. Otherwise
            # even the hour of day is a perfect competing explanation.
            k ^= (i//4)%2
            if modify:
                text=modify(i,text)
            reply="你理解对了。" if k==group else "你把我的意思听反了。"
            if mixed and i<16:
                ch="qq" if i<8 else "dy"
                self.linked(t,text,chosen=k,channel=ch)
                self.linked(t,reply,receipt=True,channel=ch)
            else:
                t.add(text,chosen=k)
                t.add(reply,feedback=True)
        return t.get()

    def pick(self,t,text):
        book=t.p.view
        return book.context.select(book.mirror,book.index,text,t.now)

    def test_symmetric_topics_retract_and_reinclude(self):
        t=self.journal()
        result=self.fill(t)
        self.assertEqual(result["context"]["window"],24)
        self.assertEqual(result["context"]["private"],16)
        self.assertEqual(result["mirror"]["total"],8)
        self.assertEqual(result["pairs"],0)
        for i,word in enumerate(TOPICS):
            choice=self.pick(t,word+"，新的景色出现了。")
            self.assertAlmostEqual(choice[0],[.27,-.27][i])
            self.assertEqual(choice[1]["linked"],16)
        for i in [1,2,17,18,47,48]:
            for flag in (1,0):
                t.db.execute("update events set excluded=? where id=?",(flag,i))
                t.p.clear()
                t.a.clear()
                now=t.get()
                self.assertEqual(now["context"]["window"],24-flag)
                self.assertEqual(self.pick(t,"又有风铃声。") is None,bool(flag))
                if not flag:
                    self.assertEqual(now,result)

    def test_topic_guard_observations_and_questions(self):
        t=self.journal()
        self.fill(t)
        for ambiguous in ("风铃声和水彩画。","不是在谈风铃声。","和风铃声毫无关系。",
                          "他说风铃声很好听。","可能是风铃声。","这件事跟风铃声无关。",
                          "风铃声吗。","你想听风铃声吗","“风铃声”。","我不想再聊水彩画。",
                          "请不要再说风铃声。","今晚窗台下有把伞。","你睡醒后学到了什么？"):
            self.assertIsNone(self.pick(t,ambiguous),ambiguous)
        fresh=self.journal()
        self.assertLess(self.fill(fresh,modify=lambda i,x:"并不是"+x if i==1 else x)["context"]["window"],24)
        self.assertIsNone(self.pick(fresh,"风铃声。"))

    def test_linkage_fail_closed(self):
        variants=[dict(receivedAt=BASE+1700),dict(channel="dy"),dict(token="b"),
                  dict(channelProof="x"*64),dict(channelProof="%064x"%1),
                  dict(receivedAt=BASE+4000),dict(receivedAt=BASE+1802),dict(feedback24=1),
                  dict(token="X"),dict(obligation=True),dict(v2={"off":True})]
        for kw in variants:
            t=self.journal()
            self.linked(t,"春天又到了。")
            self.linked(t,"你理解对了。",receipt=True,**kw)
            self.assertEqual(t.get()["context"]["private"],0,kw)
        t=self.journal()
        self.linked(t,"放晴了。")
        t.add("另一句。")
        self.linked(t,"你理解对了。",receipt=True)
        self.assertEqual(t.get()["context"]["private"],0)

    def test_checkpoint_preserves_sources_pending_and_rejects_stale_proof(self):
        t=self.journal()
        for i in range(21):
            t.add()
        t.now+=r.DAY
        self.fill(t)
        self.linked(t,"今天的麦穗很饱满。")
        mark=t.get()
        with t.db:
            self.assertTrue(growth_state.write(t.db,t.p.view,t.p.key))
        t.p.clear()
        self.assertEqual(t.get(),mark)
        self.assertGreater(t.p.view.saved,0)
        self.linked(t,"你的建议帮我解决了问题。",receipt=True)
        restored=t.get()
        self.assertEqual(restored["context"]["private"],17)
        with t.db:
            t.db.execute("delete from v2_weights")
        t.p.clear()
        self.assertEqual(t.get(),restored)
        self.assertEqual(t.p.view.saved,0)

    def test_observation_scope_and_forged_metadata(self):
        t=self.journal()
        self.linked(t,"窗台落下几片叶子。")
        self.linked(t,"你理解对了。",receipt=True)
        self.assertEqual(t.get()["context"]["private"],1)
        raw=json.loads(t.db.execute("select meta from events where id=2").fetchone()[0])
        self.assertTrue(s.valid_extras(raw,"你理解对了。"))
        for item in (dict(channel="desktop"),dict(channel=None),dict(channelProof=True),
                     dict(receivedAt=float("nan")),dict(scene24={}),dict(v22={}),
                     dict(link24=""),dict(link24=None),dict(creditKind="local")):
            self.assertFalse(s.valid_extras(dict(raw,**item),"你理解对了。"))
        self.assertFalse(s.valid_extras(raw,"如果你理解对了。"))
        t.db.execute("update events set peer=2 where id=1")
        t.a.clear()
        t.p.clear()
        self.assertEqual(t.get()["context"]["private"],0)

    def test_invalid_numeric_metadata(self):
        t=self.journal()
        self.linked(t,"这是一段来自田野的文字。")
        raw=json.loads(t.db.execute("select meta from events where id=1").fetchone()[0])
        raw.update(sleep24=dict(reference=[0.,0.],weight=.18),
                   scene24=dict(inside=12,outside=12,days=3,recent=False,linked=0))
        self.assertTrue(s.valid_extras(raw,"x"))
        for name,updates in [("scene24",[dict(inside=True),dict(outside=999),dict(recent=0),
                                       dict(days=1),dict(linked=25),dict(learnedText="x")]),
                             ("sleep24",[dict(weight=.9),dict(reference=[0.]),dict(reference=[True,0.]),
                                         dict(reference=[float("inf"),0.]),dict(reference=[.2001,0.])])]:
            for change in updates:
                bad=copy.deepcopy(raw)
                bad[name].update(change)
                self.assertFalse(s.valid_extras(bad,"x"),change)


if __name__=="__main__":
    unittest.main()
