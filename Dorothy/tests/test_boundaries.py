"""No visible text -> no request, no experience. Local recovery & reference integrity."""
from pathlib import Path
import unittest,io,json,tempfile,sys,sqlite3
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,providers as p,language,core,reading,episodes
from local_cpu import open_model,torch

EMPTY=['','\u2063','\u2800','\u3164','\u115f','\ufe0f','\uffa0','\u1160',
       '\U000e0100','\u0301',' \t\u2064\ufeff\u200d\u034f\n','\xad']
class Visibility(unittest.TestCase):
    def test_no_empty_request(self):
        with sqlite3.connect(':memory:') as db:
            self.addCleanup(db.close)
            db.execute('create table preferences(provider,enabled,share)')
            db.execute("insert into preferences values('local',1,0)")
            for bad in EMPTY:
                with self.subTest(code=repr(bad)):
                    self.assertFalse(p.visible(bad))
                    self.assertEqual(p.clean(bad),'')
                    with patch.object(language,'complete',side_effect=AssertionError('no external call')):
                        self.assertEqual(language.assist(db,bad,1,None,[]),(None,'本地',''))
                    with self.assertRaises(p.Invalid):p.encode('local',p.CATALOG['local'][2],'test','','任务',bad,250)
    def test_reject_invisible_public_answer_even_inside_structures(self):
        for bad in EMPTY+['真\x85的','\udfff']:
            with self.subTest(code=repr(bad)):
                with self.assertRaises(p.Offline):p.decode('custom',{'choices':[{'message':{'content':'<think>隐藏</think>'+bad}}]})
                for k in ('material','understanding'):
                    fields={'understanding':'理解','material':'有效素材',k:bad}
                    with self.assertRaises(p.Offline):language.analysis(json.dumps(fields))
                with self.assertRaises(p.Offline):language._reply(bad,0,{})
                for k in ('primary','alternative'):
                    contrast={}
                    pair={'primary':'我在听。','alternative':'先看看地点。',k:bad}
                    with self.assertRaises(p.Offline):language._reply(json.dumps(pair),0,contrast)
                    self.assertFalse(contrast)
    def test_do_not_destroy_real_glyphs(self):
        for word in ['👩🏽‍💻','你看🌿','e\u0301','❤️','？','0','한글','مَرْحَبًا','पानी']:
            self.assertEqual(p.clean(' '+word+' '),word)
            self.assertEqual(p.decode('custom',{'choices':[{'message':{'content':word}}]}),word)
    def test_empty_nickname_is_not_a_declaration(self):
        for bad in EMPTY:
            self.assertIsNone(episodes.category('/name '+bad),repr(bad))
            self.assertIsNone(episodes.category('我的名字是'+bad),repr(bad))

class Passages(unittest.TestCase):
    def setUp(self):
        self.db=db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""create table inbox_items (id,source_id,status,excerpt);
        create table inbox_sources(id,muted);insert into inbox_sources values (7,0);""")
        self.text='竹签'+'甲'*233+'−12.750公里'+'乙'*320+'秋日湖水'
        db.execute("insert into inbox_items values(8,7,'approved',?)",(self.text,))
    def test_literal_retains_the_exact_entry(self):
        n=self.db.total_changes
        for key in ['竹签','秋日湖水']:
            result=core.expand(self.db,{'results':[dict(id=8,excerpt=self.text[:230]+'…')]},literal=key)['results'][0]
            self.assertIn(key,result['excerpt'])
            self.assertIn(result['excerpt'],self.text)
            self.assertLessEqual(len(result['excerpt']),240)
            self.assertEqual(result['full'],self.text)
        self.assertEqual(self.db.total_changes,n)
    def test_both_numeric_edges(self):
        for amount in ['−12.750公里','+1,234.56米','-123.5摄氏度','07:45','29.3%','-1.25E-3公里']:
            for n in [0,1,112,119,121,139,200,227,232,238,239,240,241,347,351,357,359,467]:
                text='林'*n+amount+'山'*480
                seen=False
                for excerpt in reading._passages(text):
                    self.assertIn(excerpt,text)
                    if any(ch.isdigit() for ch in excerpt):
                        self.assertIn(amount,excerpt,(amount,n,excerpt))
                        seen=True
                self.assertTrue(seen,(amount,n))
    def test_muted_revoked_and_mismatched_entries(self):
        def rejected(quote='竹签'):
            with self.assertRaises(p.Invalid):core.expand(self.db,{'results':[dict(id=8,excerpt=quote)]})
        rejected('后加的内容')
        self.db.execute('update inbox_sources set muted=1');rejected()
        self.db.execute('update inbox_sources set muted=0')
        self.db.execute("update inbox_items set status='pending'");rejected()

class Desktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ipc.model_assets();cls.model=open_model();torch.set_num_threads(1)
    def test_blank_real_contact_does_not_advance(self):
        with tempfile.TemporaryDirectory() as temp:
            d=core.Desktop(temp,self.model,active=True,transport=lambda *_:self.fail('network'))
            try:
                for bad in EMPTY:
                    with self.assertRaises(p.Invalid):d.begin(bad)
                    self.assertIsNone(d.wait)
                for item in ['对照资料：\u2063','查资料：\u2800']:
                    self.assertNotIn('draft',d.begin(item))
                self.assertEqual(d.status()['version'],0)
                d.begin('今天去了柏树图书馆。',uniform=.0001)
                w=d.wait;d.confirm(w['token'],core.checksum(w['reply']))
                before=d.status()
                with patch.object(core,'offline',return_value='\u3164'):
                    with self.assertRaises(p.Invalid):d.begin('我准备明天去湖边。')
                self.assertIsNone(d.wait)
                self.assertEqual([before[k] for k in ('turns','updates','version')],[1,0,1])
                self.assertEqual([d.status()[k] for k in ('turns','updates','version')],[1,0,1])
            finally:d.close()
    def test_empty_semantics_do_not_call_second_stage(self):
        with tempfile.TemporaryDirectory() as temp:
            d=core.Desktop(temp,self.model,active=True,transport=lambda *_:self.fail('network'))
            try:
                with d.db:d.db.execute('update preferences set enabled=1')
                with patch.object(language,'complete',return_value='{"understanding":"话题","material":"\u2800"}') as req:
                    line=d.begin('今天在公园看到了一棵很大的树。')['draft']
                    self.assertEqual(req.call_count,1)
                    self.assertEqual(line['via'],'本地')
                    self.assertTrue(p.visible(line['reply']))
                    d.cancel(line['token'])
            finally:d.close()

class Stream(io.StringIO):
    def reconfigure(self,**kwargs):pass
class Transport(unittest.TestCase):
    def run_frames(self,err):
        with tempfile.TemporaryDirectory() as temp,patch('tempfile.tempdir',temp),\
             patch.object(ipc,'model_assets',return_value={'personal':True}),patch('local_cpu.open_model'),\
             patch('core.Desktop') as ctor,patch('sys.stdin',Stream('{"op":"first"}\n{"op":"shutdown"}\n')),\
             patch('sys.stdout',Stream()) as output,patch('sys.stderr',Stream()),\
             patch('sys.argv',['ipc.py','--data',temp]):
            ctor.return_value.handle.side_effect=err
            rc=ipc.main()
            ctor.return_value.close.assert_called_once()
            return rc,[json.loads(s) for s in output.getvalue().splitlines()]
    def test_unexpected_error_requires_reconnect(self):
        for err in [RuntimeError('sensitive fixture'),OSError('sensitive fixture'),sqlite3.OperationalError('sensitive fixture')]:
            rc,rows=self.run_frames(err)
            self.assertEqual((rc,len(rows)),(2,1))
            self.assertFalse(rows[0]['ok'])
            self.assertTrue(rows[0]['fatal'])
            self.assertNotIn('sensitive fixture',rows[0]['error'])
    def test_recoverable_input_does_not_stop_engine(self):
        rc,rows=self.run_frames(p.Invalid('短句'))
        self.assertEqual((rc,len(rows)),(0,2))
        self.assertFalse(rows[0].get('fatal'))
        self.assertTrue(rows[1]['ok'])
if __name__=='__main__':unittest.main()
