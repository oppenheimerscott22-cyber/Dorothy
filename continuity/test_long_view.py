"""Longitudinal evidence must survive a cold restore and disappear on retraction."""
from pathlib import Path
import sys
import unittest

sys.path.append(str(Path(__file__).resolve().parents[1]/"Dorothy"/"engine"))
import growth_state
from long_view import Reassessment, LIFETIME, line
import reflection as r
from run_situated import BASE


def feed(view, day, k, match, serial, parent=0):
    view.observe((2*serial+1,2*serial+2,BASE+day*r.DAY+serial,k,1 if match else -1,parent))


def sequence(view, start, first, preferred=None):
    for j in range(12):
        arm=j%2
        feed(view,start+j//3,arm,preferred is None or arm==preferred,first+j)


class LongViewTest(unittest.TestCase):
    def test_no_invented_questions_single_arm_or_burst(self):
        for event in ("common","repair","one","same_day"):
            v=Reassessment()
            for i in range(24):
                k=-1 if event=="common" else 0 if event=="one" else i%2
                feed(v,0 if event=="same_day" else i//3,k,k==0,i,1 if event=="repair" else 0)
            view=v.report(BASE+50*r.DAY)
            self.assertFalse(view["active"])
            self.assertFalse(view["past"])
            self.assertEqual(view["total"],dict(common=0,repair=0,one=24,same_day=4)[event])

    def test_no_early_stopping_or_reuse_of_discovery_day(self):
        v=Reassessment()
        sequence(v,0,0,1)
        self.assertEqual(v.report(BASE+4*r.DAY)["active"]["motor"],1)
        feed(v,3,0,True,12)
        for j in range(11):
            feed(v,4+j//3,j%2,j%2==0,13+j)
        p=v.report(BASE+8*r.DAY)
        self.assertEqual(p["finished"],0)
        self.assertEqual(p["active"]["observed"],11)
        self.assertEqual(p["active"]["sources"],[1,24])
        self.assertFalse(p["past"])
        feed(v,8,1,False,24)
        result=v.report(BASE+9*r.DAY)
        self.assertEqual((result["reversed"],result["finished"]),(1,1))
        self.assertEqual(result["past"][0]["tested"][0],28)
        self.assertFalse(result["active"])
        self.assertIn("相反",line(result))

    def test_swap_labels_and_conflicting_future(self):
        for preference in (0,1):
            for later,state in ((preference,"supported"),(1-preference,"reversed"),(None,"uncertain")):
                v=Reassessment()
                sequence(v,0,0,preference)
                sequence(v,60,12,later)
                out=v.report(BASE+80*r.DAY)
                self.assertEqual(out["past"][0]["state"],state)
                self.assertEqual(out["past"][0]["counts"],[6,6])
                self.assertEqual(out["past"][0]["motor"],preference)
                self.assertEqual(out["supported"],int(state=="supported"))
                self.assertEqual(out["reversed"],int(state=="reversed"))

    def test_idle_reads_do_not_make_evidence(self):
        v=Reassessment()
        sequence(v,0,0,0)
        now=BASE+5*r.DAY
        before=v.report(now)
        expired=v.report(now+LIFETIME)
        self.assertEqual(expired["elapsed"],1)
        self.assertEqual(expired["finished"],0)
        self.assertEqual(expired["past"][0]["state"],"elapsed")
        self.assertEqual(v.report(now),before)
        feed(v,190,0,True,12)
        self.assertEqual(v.report(BASE+191*r.DAY)["elapsed"],1)

    def test_multi_year_retention_is_bounded_and_has_real_zeros(self):
        v=Reassessment()
        for n in range(100):
            sequence(v,n*16,n*24,n%2)
            sequence(v,n*16+5,n*24+12,1-n%2)
        out=v.report(BASE+1600*r.DAY)
        self.assertEqual(out["total"],2400)
        self.assertEqual(out["finished"],100)
        self.assertEqual(out["reversed"],100)
        self.assertEqual(len(out["past"]),8)
        self.assertLessEqual(len(v.days),360)
        self.assertEqual(len(out["windows"]),4)
        idle=v.report(BASE+2050*r.DAY)
        self.assertEqual(sum(x["count"] for x in idle["windows"]),0)
        self.assertEqual(idle["total"],2400)
        self.assertEqual(idle["reversed"],100)
        self.assertEqual(idle["elapsed"],0)

    def test_rebuild_retraction_and_latest_96_are_independent(self):
        from test_reflection import Trace
        t=Trace()
        t.setUp()
        self.addCleanup(t.doCleanups)
        t.now=BASE
        for i in range(19):
            t.add()
        start=t.now
        for i in range(120):
            if not i%3:
                t.now=start+(1+i//3)*r.DAY
            k=i%2
            t.add(text=chr(0x6000+i)+"溪的那棵小树已发芽。",chosen=k)
            t.add("你理解对了。" if k==0 else "你听错了。",feedback=True)
        info=t.get()
        self.assertEqual(info["mirror"]["total"],96)
        self.assertEqual(info["longitudinal"]["total"],120)
        self.assertEqual(info["longitudinal"]["finished"],5)
        with t.db:
            self.assertTrue(growth_state.write(t.db,t.p.view,t.p.key))
        t.p.clear()
        self.assertEqual(t.get(),info)
        self.assertGreater(t.p.view.saved,0)
        for excluded in (1,0):
            t.db.execute("update events set excluded=? where id=21",(excluded,))
            t.a.clear()
            t.p.clear()
            after=t.get()
            self.assertEqual(after["longitudinal"]["total"],120-excluded)
            if not excluded:
                self.assertEqual(after,info)
        t.owner.person.adapter.controls["1"]=[False,t.owner.version]
        self.assertEqual(t.get()["longitudinal"]["total"],0)

    def test_direct_questions_local_only(self):
        for text in ("我们相处久了有什么变化？","你对我们相处的判断变了吗？"):
            self.assertEqual(r.question(text),"longitudinal")
            self.assertFalse(r.question("她说："+text))
            self.assertFalse(r.question(text+"发给朋友。"))
        self.assertIn("不会",line(Reassessment().report(BASE)))


if __name__=="__main__":
    unittest.main()
