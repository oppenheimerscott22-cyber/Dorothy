"""Read-only source comparison without network or display dependencies."""
import sqlite3,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import reading
import measurements as measures

class Passages(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.getaddrinfo',side_effect=AssertionError('network')))
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE inbox_sources(id int, label, muted int);
            CREATE TABLE inbox_items(id int, source_id int, title, excerpt, url, created, status);
        """)

    def add(self,i,text,title='场馆手册',*,status='approved',muted=0):
        self.db.execute('INSERT INTO inbox_sources VALUES(?,?,?)',(i,'来源 '+str(i),muted))
        self.db.execute("INSERT INTO inbox_items VALUES(?,?,?,?,?,0,?)",(i,i,title,text,'',status))

    def test_adjacent_answer_and_no_mutation(self):
        a='昆虫展厅周二上午休馆。其他日期上午九点开放，不接受宠物入场。'
        b='昆虫展厅位于一层西侧。夏季开放时间为8:30至15:00，周日不开。'
        self.add(1,a);self.add(2,b)
        self.add(3,'昆虫展厅周末全天开放。',status='pending')
        self.add(4,'昆虫展厅夜间照常开放。',muted=1)
        self.db.execute('pragma query_only=ON')
        for q in ['昆虫展厅几点能进去？','请问昆虫展厅什么时候开门？','昆虫展厅的开放时间']:
            hits=reading.compare(self.db,q)
            self.assertEqual(hits['sources'],2,q)
            self.assertEqual({h['excerpt'] for h in hits['results']},{a,b})

    def test_long_boundaries_and_literal_digits(self):
        text=('每逢周末市集开张。'*24+'摄影工作坊今年换了地方。'
              '从文化馆侧门进去，走到二层，费用为150元。'+'售完为止，不得转让。'*33)
        self.add(1,text)
        for q in ['摄影工作坊在哪里？','摄影工作坊多少钱？']:
            res=reading.compare(self.db,q)['results'][0]
            self.assertIn(res['excerpt'],text)
            self.assertIn('150元',res['excerpt'])
            self.assertIn('侧门',res['excerpt'])
            self.assertLessEqual(len(res['excerpt']),240)
        self.assertFalse(reading.compare(self.db,'动物园在哪里？')['results'])

    def test_title_and_generic_hours_cannot_replace_subject(self):
        self.add(1,'附近有免费的饮水机。工作室开放时间为八点半。','机械工坊')
        self.assertFalse(reading.compare(self.db,'机械工坊开放时间？')['results'])

    def test_limit_and_preserve_nearly_identical_corrections(self):
        phrase='植物博物馆临时通行入口迁至北侧走廊二层，进门请出示预约凭证。'
        self.add(1,phrase)
        self.add(2,phrase.replace('北侧','南侧'))
        results=reading.compare(self.db,'植物博物馆临时入口在哪？')
        self.assertEqual(results['sources'],2)
        self.assertNotEqual(*[row['excerpt'] for row in results['results']])
        for i in range(3,8):self.add(i,phrase+str(i))
        self.assertEqual(len(reading.compare(self.db,'植物博物馆临时入口在哪？')['results']),4)

    def test_units_across_sources_and_withdrawal(self):
        self.add(1,'星光山道从北面出发，山道全长1.8公里。')
        self.add(2,'星光山道穿过林地和小溪，全长2100米。')
        r=reading.compare(self.db,'星光山道全长多少米？')
        self.assertEqual(r['converted'],['公里 / 米'])
        self.assertEqual(r['units'],[])
        self.db.execute('update inbox_sources set muted=1 where id=1')
        self.assertFalse(reading.compare(self.db,'星光山道全长多少米？')['converted'])

class Quantities(unittest.TestCase):
    def diff(self,a,b):
        return measures.compare_measures([dict(origin=i,numbers=measures.numbers(q)) for i,q in enumerate([a,b])])

    def test_exact_equivalence(self):
        for a,b in [('全长1.25公里','全长1250米'),('净重１．５公斤','净重 1,500 克'),('密封保存2天','密封保存48小时'),
                    ('车速36公里/小时','车速10 m/s'),('每瓶250毫升','每瓶0.25升'),('面积0.3公顷','面积3000平方米')]:
            x=self.diff(a,b)
            self.assertTrue(x['equivalent'],(a,b))
            self.assertFalse(x['converted'] or x['units'])

    def test_differences_with_signs(self):
        for a,b in [('室温-3℃','室温3°C'),('水深为2米','水深为1.5米'),('成人票价：85元','成人门票95元')]:
            self.assertTrue(self.diff(a,b)['units'],(a,b))
        self.assertTrue(self.diff('净重1.2千克','净重900克')['converted'])
        self.assertTrue(self.diff('时长1小时','时长100分钟')['converted'])

    def test_no_comparison_of_distinct_properties(self):
        for a,b in [('山道长约5米','走廊宽约2米'),('场馆门票60元','场馆停车费15元'),('儿童票价10元','成人票价20元'),
                    ('净重20克','毛重1公斤'),('室温23摄氏度','水温17摄氏度'),('最高气温21℃','最低气温8℃')]:
            self.assertTrue(measures.numbers(a) and measures.numbers(b))
            x=self.diff(a,b)
            self.assertFalse(x['units'] or x['converted'],(a,b))
        hits=[dict(origin=1,numbers=measures.numbers(q)) for q in ['长约12米','长度15米']]
        self.assertFalse(measures.compare_measures(hits)['units'])

    def test_report_is_not_a_sentence_generator(self):
        hits=self.diff('总长12公里','全长15公里')
        self.assertEqual(set(hits),{'units','converted','equivalent'})
        self.assertEqual(hits['units'],['公里'])
        self.assertFalse(self.diff('测量值2~8米','测量值2米')['units'])
if __name__=='__main__':unittest.main()
