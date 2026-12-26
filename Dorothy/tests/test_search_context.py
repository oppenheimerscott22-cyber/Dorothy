"""Lexical hints must not be presented or compared as an exact finding."""
from pathlib import Path
from unittest.mock import patch
import sqlite3,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
import reading,measurements

class Context(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.getaddrinfo',side_effect=RuntimeError('network')))
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            create table inbox_sources(id integer primary key,label,muted);
            create table inbox_items(id integer primary key,source_id,title,excerpt,url,created,status);
        """)
    def add(self,i,text,status='approved',mute=0,title='场地日记'):
        self.db.execute("insert into inbox_sources values(?,?,?)",(i,'出处 '+str(i),mute))
        self.db.execute("insert into inbox_items values(?,?,?,?,?,0,?)",(i,i,title,text,'',status))
    def ask(self,q,*,hints=False):
        before=self.db.total_changes
        hits=reading.compare(self.db,q,hints=hints)
        self.assertEqual(self.db.total_changes,before)
        for hit in hits['results']:
            self.assertIn(hit['excerpt'],self.db.execute('select excerpt from inbox_items where id=?',(hit['id'],)).fetchone()[0])
        return hits
    def test_several_independent_lexical_hints_are_not_an_answer(self):
        a='露天电影分区入座，提前准备好雨衣。票价30元。'
        self.add(1,a)
        self.add(2,'露天电影只开放后排，票价40元。')
        self.add(3,'露天电影第二场关闭，票价35元。',mute=1)
        self.add(4,'露天电影投票决定顺序，票价10元。',status='pending')
        self.db.execute('pragma query_only=on')
        q='户外放映多少钱，得买雨具吗？'
        self.assertFalse(self.ask(q)['results'])
        res=self.ask(q,hints=True)
        self.assertEqual(res['sources'],2)
        self.assertEqual({v['id'] for v in res['results']},{1,2})
        self.assertTrue(all(v['weak'] and v['match'] for v in res['results']))
        self.assertFalse(res['units'] or res['converted'] or res['equivalent'])
    def test_strong_does_not_get_crowded_out(self):
        self.add(1,'户外放映需要预约，不能自带饮料。')
        for i in range(2,12):self.add(i,'露天电影只卖最后一排，票价为%d元。'%i)
        self.assertEqual([v['id'] for v in self.ask('户外放映需要预约吗？')['results']],[1])
        self.db.execute('delete from inbox_items where id=1')
        self.assertLessEqual(len(self.ask('户外放映要坐哪一排？',hints=True)['results']),2)
    def test_header_or_one_broad_topic_is_insufficient(self):
        self.add(1,'周末有电影和免费饮料，请帮忙清理地面。',title='天文馆')
        self.assertFalse(self.ask('天文馆几点开门？')['results'])
        self.assertFalse(self.ask('户外野营需要带什么？')['results'])
        self.assertFalse(self.ask('哪些食物适合制作果酱？')['results'])
    def test_distinct_compartments_not_a_conflict(self):
        self.add(1,'新品保温桶的左仓容量为1升，可单独锁闭。')
        self.add(2,'新品保温桶的右仓容量为300毫升，适合存放甜汤。')
        res=self.ask('新品保温桶左仓和右仓的容量各是多少？')
        self.assertEqual(len(res['results']),2)
        self.assertFalse(res['converted'])
        self.assertTrue(measurements.separate('左仓和右仓容量','这里是左仓','这是右仓'))
        self.assertFalse(measurements.separate('左仓和右仓容量','左仓右仓','左仓右仓'))
    def test_units_comparable_across_clauses(self):
        self.add(1,'木架高度标在左边的卡片上，实测为180厘米。')
        self.add(2,'木架的高度是1.6米。')
        self.assertEqual(self.ask('木架高度是多少？')['converted'],['厘米 / 米'])
        self.db.execute("update inbox_items set excerpt='木架宽度为1.6米。' where id=2")
        self.assertFalse(self.ask('木架的尺寸？')['converted'])

class Fields(unittest.TestCase):
    def test_both_excerpt_boundaries_keep_numeric_tokens_whole(self):
        for number in ('-8,512.93 千米','＋３，２０６．１公里','−12,345,600 元','-0.15℃','08:24:59','180.5km/h'):
            for edge in (120,240):
                for n in range(1,len(number)):
                    sentence='甲'*(edge-n)+number+'乙'*260
                    chunks=list(reading._passages(sentence))
                    self.assertTrue(any(number in c for c in chunks),(number,edge,n))
                    for c in chunks:
                        self.assertLessEqual(len(c),240)
                        self.assertIn(c,sentence)
                        self.assertTrue(set(c.replace(number,''))<={'甲','乙'},(c,number,edge,n))
        self.assertTrue(all(not any(c.isdecimal() for c in q)
                             for q in reading._passages('开头内容说明'+'7'*840+'最后核对结果')))

    def diff(self,a,b):
        return measurements.compare_measures([dict(origin=i,numbers=measurements.numbers(q)) for i,q in enumerate([a,b])])
    def test_ranges_and_separated_qualifiers(self):
        for a,b in [('总长20米至35米','总长28米'),('半径 5 ~ 8 米','半径 6 米'),
                    ('工作日票价30元','节假日票价40元'),('占地面积1公顷','建筑面积12000平方米'),
                    ('额定载重25千克','自身重量1600克'),('北段里程1公里','南段里程400米')]:
            res=self.diff(a,b)
            self.assertFalse(res['converted'] or res['units'] or res['equivalent'],(a,b,res))
    def test_fallback_is_conservative_when_roles_compete(self):
        r=self.diff('价格卡注明租金和押金，窗口收取200元。','押金300元。')
        self.assertFalse(r['units'])
    def test_price_context_and_multiple_values(self):
        self.assertEqual(self.diff('屏幕显示场地租金，每小时18元。','租金为15元。')['units'],['元'])
        self.assertEqual(self.diff('卡片显示场地租金是20元。押金是100元。','押金100元。')['units'],[])
if __name__=='__main__':unittest.main()
