"""Regression checks for conservative additions to the optional local read."""
from pathlib import Path
from unittest.mock import patch
import sqlite3
import sys
import unittest

HERE=Path(__file__).resolve().parent
if (HERE.parent/'engine').is_dir():
    sys.path.insert(0,str(HERE.parent/'engine'))
else:
    sys.path[:0]=[str(HERE),str(HERE.parents[1]/'V5A2'/'frozen')]
import reading


class OriginalFirst(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.getaddrinfo',side_effect=AssertionError('network')))
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            pragma trusted_schema=off;
            create table inbox_sources(id integer primary key,label,muted);
            create table inbox_items(id integer primary key,source_id,title,excerpt,url,created,status);
        """)

    def add(self,i,body,title='本地简讯',status='approved',muted=0):
        self.db.execute('insert into inbox_sources values(?,?,?)',(i,'来源'+str(i),muted))
        self.db.execute('insert into inbox_items values(?,?,?,?,?,0,?)',(i,i,title,body,'',status))

    def only(self,body,title='本地简讯'):
        self.db.execute('delete from inbox_sources')
        self.db.execute('delete from inbox_items')
        self.add(1,body,title)

    def check(self,q):
        changes=self.db.total_changes
        direct=reading.compare(self.db,q)
        self.assertEqual(direct,reading.compare(self.db,q,hints=False))
        optional=reading.compare(self.db,q,hints=True)
        self.assertEqual(changes,self.db.total_changes)
        strong=direct['results']
        rows=optional['results']
        self.assertEqual(strong,rows[:len(strong)])
        self.assertEqual(strong,[h for h in rows if not h.get('weak')])
        self.assertLessEqual(len(rows)-len(strong),2)
        self.assertLessEqual(len(rows),4)
        for field in ('units','equivalent','converted'):
            self.assertEqual(direct[field],optional[field])
        for h in rows:
            full=self.db.execute('select excerpt from inbox_items where id=?',(h['id'],)).fetchone()[0]
            self.assertTrue(h['match'])
            self.assertIn(h['excerpt'],full)
            self.assertLessEqual(len(h['excerpt']),240)
        return rows

    def test_near_subject_in_body_or_title(self):
        for a,b in [('大弯湖','小弯湖'),('竹林西站','竹林东站'),('新秀林','旧秀林'),
                    ('碧泉上游','碧泉下游'),('青荷村','清荷村'),('青霞阁','青霞亭'),
                    ('松竹甲馆','松竹乙馆'),('白鹭街','白鹭路'),('月光北门','月光南门'),
                    ('12号线','2号线'),('2号线','12号线')]:
            with self.subTest(a=a,b=b):
                self.only(b+'每周六开放，上午8点开门。',b+'公告')
                self.assertFalse(self.check('请问'+a+'几点开放？'))
                self.only(b+'每周六开放，上午8点开门。')
                self.assertFalse(self.check(a+'几点开放？'))
        self.only('今年夏季开放时间是8:30至14:00。','小弯湖公告')
        self.assertFalse(self.check('大弯湖夏季开放时间？'))

    def test_body_has_direct_evidence_and_query_may_compare(self):
        self.add(1,'大弯湖夏季开放时间是8:30至14:00。','小弯湖公告')
        self.add(2,'小弯湖夏季开放时间是10:00至11:40。','大弯湖公告')
        self.assertEqual([h['id'] for h in self.check('大弯湖夏季开放时间？')],[1])
        both=self.check('大弯湖和小弯湖夏季开放时间？')
        self.assertEqual({h['id'] for h in both},{1,2})

    def test_one_letter_spelling_does_not_discard_known_alias(self):
        self.only('云阁自习室每晚22:15关闭。','云阁自习室')
        self.assertFalse(reading._different(reading._subjects('云阁自修室几点关闭'),
                         '云阁自修室几点关闭','云阁自习室','云阁自习室每晚22:15关闭。'))
        self.assertTrue(self.check('云阁自修室几点关闭？'))

    def test_weak_can_also_have_a_near_name_conflict(self):
        a='小弯湖露天电影分区入座，提前准备好雨衣。票价30元。'
        self.add(1,a,'小弯湖活动')
        q='大弯湖户外放映多少钱，得买雨具吗？'
        self.assertFalse(self.check(q))
        self.add(2,a.replace('小弯湖','大弯湖'))
        rows=self.check(q)
        self.assertEqual([(h['id'],h.get('weak')) for h in rows],[(2,True)])

    def test_wrong_name_is_not_compared_as_a_different_price(self):
        self.add(1,'东澜港的成人票价是18元。','东澜港')
        self.add(2,'西澜港的成人票价是22元。','西澜港')
        self.assertEqual([h['id'] for h in self.check('东澜港成人票价是多少？')],[1])
        self.assertFalse(reading.compare(self.db,'东澜港成人票价是多少？')['units'])

    def test_ordinary_reader_has_priority(self):
        with patch.object(reading,'_extra',side_effect=AssertionError('rescored')):
            self.add(1,'露天电影分区入座，提前准备好雨衣。票价30元。')
            self.add(2,'露天电影只开放后排，票价40元。')
            q='户外放映多少钱，得买雨具吗？'
            self.assertEqual({h['id'] for h in self.check(q)},{1,2})
            self.add(3,'户外放映需要准备雨具，票价15元。')
            self.assertEqual([h['id'] for h in self.check(q)],[3])
            self.assertFalse(reading.compare(self.db,'马甲多重？')['results'])

    def test_comparison_does_not_admit_a_new_fill_beside_existing_rows(self):
        self.add(1,'户外放映票价20元，购票后入场。')
        self.add(2,'户外放映票价25元，凭票入场。')
        self.add(3,'露天电影入场券每张35元。')
        with patch.object(reading,'_extra',side_effect=AssertionError('mixed rescue')):
            rows=self.check('户外放映票价分别多少钱？')
        self.assertEqual({h['id'] for h in rows if not h.get('weak')},{1,2})
        self.assertEqual(reading.compare(self.db,'户外放映票价分别多少钱？')['units'],['元'])

    def test_new_gaps_are_verbatim_optional_only(self):
        for q,text in [
            ('晚间想去自修，什么点打烊？','自习室夜间21:30闭馆，注意时间。'),
            ('孩子看放映票价几块？','儿童电影每张门票15元。'),
            ('马甲有多重？','背心净重只有180克，便于折叠收纳。'),
            ('寄存箱包最长能放多久？','行李保管期限为48小时，逾期另行计费。'),
            ('末班巴士什么时候走？','公交最后一趟发车时间为晚上9点半。'),
            ('夏季花房多长时间要浇一次水？','夏天暖房每隔3天灌溉一次。')]:
            with self.subTest(q=q),patch.object(reading,'_numbers',side_effect=AssertionError('weak value')):
                self.only(text)
                self.assertFalse(reading.compare(self.db,q)['results'])
                with patch.object(reading,'_extra',return_value=[]):
                    self.assertFalse(reading.compare(self.db,q,hints=True)['results'])
                rows=self.check(q)
                self.assertEqual([(h.get('weak'),h['excerpt']) for h in rows],[(True,text)])

    def test_wrong_fields_amounts_and_unrelated_subjects(self):
        for q,text in [
            ('小孩听讲演要几块钱？','讲座只售全价票，每张45元。'),
            ('升降机的自身重量几公斤？','电梯最大额定载重800千克。'),
            ('游泳池的水温几度？','泳馆室温常年维持29.5℃。'),
            ('儿童看影片多少钱？','电影成人入场券价格为30元。'),
            ('背心多沉？','马甲尺寸表，胸围80厘米。'),
            ('马甲有多重？','背心已经到货。行李重量为15千克。'),
            ('公车几点收班？','末班巴士晚点。讲座19:45开始。'),
            ('末班公车几点？','公交首班时间为6:05。'),
            ('我想知道巴士一趟耗时多久？','沿走廊至公交站台步行约七分钟。'),
            ('怎么预订？','须提前预约，凭身份证入场。')]:
            with self.subTest(q=q):
                self.only(text)
                self.assertFalse(self.check(q))

    def test_rescue_keeps_original_range_duration_and_sign(self):
        for q,subject,value in [
                ('骑单车去得花多长时间？','自行车骑行用时约','一小时二十分钟'),
                ('末班巴士什么时候走？','公交末班时间为','晚上9点半'),
                ('晚间想去自修，什么点打烊？','自习室夜间闭馆时间为','20:30至21:15'),
                ('温室夜里会降到几度？','花房晚间最低温度约为','−2.5℃')]:
            for i in range(len(value)+1):
                with self.subTest(q=q,offset=i):
                    self.only('甲'*(240-i-len(subject))+subject+value+'乙'*360)
                    rows=self.check(q)
                    self.assertTrue(rows and rows[0].get('weak'))
                    self.assertIn(value,rows[0]['excerpt'])

    def test_visibility_and_two_item_cap(self):
        self.add(1,'背心净重100克。',muted=1)
        self.add(2,'背心净重200克。',status='pending')
        self.add(3,'背心净重300克。',status='rejected')
        self.add(4,'相机重400克。','背心')
        self.assertFalse(self.check('马甲有多重？'))
        for i in range(5,10):self.add(i,'背心净重%d克。'%(i*100))
        self.db.execute('pragma query_only=on')
        rows=self.check('马甲有多重？')
        self.assertEqual(len(rows),2)
        self.assertTrue(all(h['id']>=5 and h.get('weak') for h in rows))


if __name__=='__main__':
    unittest.main()
