"""Explicit reads and uncertain receipts must have zero experience side effects."""
import os,sys,sqlite3,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,reading,inbox
from core import Desktop,checksum
from providers import Invalid
from local_cpu import open_model,torch

class References(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.enterContext(patch('socket.getaddrinfo',side_effect=AssertionError('unexpected network')))
        self.enterContext(patch('sources._download',side_effect=AssertionError('unexpected network')))
        self.clock=1761200000.
    def act(self,action,**args):
        return inbox.handle(self.db,dict(op='inbox',action=action,**args),self.clock)['inbox']
    def add(self,text,label,title='公园步道',approved=True):
        result=self.act('add',kind='manual',source=label,title=title,text=text)
        item=next(v for v in result['items'] if v['excerpt']==text)
        if approved:self.act('approve',id=item['id'])
        return item
    def test_blank_database_uninformative_question_and_too_long(self):
        for text in ('',None,'？','什么？','a'*121,'\u200b'):
            with self.assertRaises(Invalid):reading.compare(self.db,text)
        self.assertEqual(reading.compare(self.db,'香樟树')['results'],[])
        self.assertIsNone(self.db.execute("select 1 from sqlite_master where type='table'").fetchone())

    def test_only_approved_and_not_muted_no_chat_tables(self):
        text='公园步道从西侧入口沿着湖边到山顶，全长约12公里，请提前准备饮用水。'
        a=self.add(text,'步道维护处')
        other='公园步道沿途安装了新的路牌和安全护栏。全新的公园步道约16公里。'
        b=self.add(other,'山间徒步手册',approved=False)
        q='公园步道有多少公里？'
        r=reading.compare(self.db,q)
        self.assertEqual(r['sources'],1)
        self.assertEqual([h['id'] for h in r['results']],[a['id']])
        self.assertFalse(r['units'])
        self.act('approve',id=b['id'])
        n=self.db.total_changes
        self.db.execute('pragma query_only=on')
        result=reading.compare(self.db,q)
        self.assertEqual(result['sources'],2)
        self.assertEqual(result['units'],['公里'])
        self.assertEqual(self.db.total_changes,n)
        for hit in result['results']:
            self.assertIn(hit['excerpt'],text if hit['id']==a['id'] else other)
        self.db.execute('pragma query_only=off')
        self.act('mute',source_id=a['source_id'])
        self.assertEqual(reading.compare(self.db,q)['sources'],1)
        self.act('withdraw',id=b['id'])
        self.assertFalse(reading.compare(self.db,q)['results'])

    def test_no_false_equivalence_or_title_only_claim(self):
        self.add('中央花坛雨后种植了一些新的薄荷和香草。景区的公园步道还没有正式开放。','周末简报')
        self.add('灰树和紫花沿河岸交替分布，山谷北部栖息着多种野生小动物。','山谷鸟类','公园步道')
        r=reading.compare(self.db,'公园步道是否开放？')
        self.assertEqual(len(r['results']),1)
        self.assertIn('还没有正式开放',r['results'][0]['excerpt'])
        self.assertFalse(reading.compare(self.db,'海洋潮汐的成因是什么？')['results'])

    def test_number_unit_report_never_treats_same_values_as_conflicting(self):
        hits=[dict(origin=i,numbers=reading._numbers(q)) for i,q in enumerate(['长约１２．０公里。','总长12公里。'])]
        self.assertEqual(reading._shift(hits),[])
        hits.append(dict(origin=2,numbers=reading._numbers('长度超过8米，使用时间约两年。')))
        self.assertEqual(reading._shift(hits),[])

class Contract(unittest.TestCase):
    def test_unconfirmed_read_no_network_no_relearning_and_wrong_identity(self):
        with tempfile.TemporaryDirectory(prefix='dorothy-references-',dir=os.environ.get('TEMP')) as tmp:
            model=open_model();torch.set_num_threads(1)
            d=Desktop(tmp,model,active=True,transport=lambda req:self.fail('no outbound call'))
            try:
                def q(op,**kw):return d.handle(dict(op=op,**kw))
                submitted=q('begin',text='湖面上落了一片叶子。')['draft']
                token=submitted['token'];digest=checksum(submitted['reply'])
                uid=d.store.uid
                params=dict(token=token,digest=digest,uid=uid,peer=1)
                with self.assertRaises(Invalid):q('receipt_status',**params)
                q('confirm',token=token,digest=digest)
                before=d.db.total_changes
                with patch.object(d.store.person,'begin',side_effect=AssertionError('empty model call')):
                    self.assertTrue(q('receipt_status',**params)['settled'])
                    self.assertFalse(q('receipt_status',**dict(params,token='a'*48))['settled'])
                    for mismatch in [dict(uid=''),dict(peer=2),dict(peer=True),dict(digest='0'*64),dict(token='invalid')]:
                        with self.assertRaises(Invalid):q('receipt_status',**(params|mismatch))
                    self.assertEqual(q('begin',text='对照资料：湖水有多深？')['reference']['results'],[])
                    self.assertEqual(q('begin',text='/compare blue lake')['reference']['results'],[])
                    self.assertIn('notice',q('begin',text='对照资料：'))
                    self.assertEqual(d.db.total_changes,before)
                self.assertEqual(d.store.turns,1)
                self.assertIsNone(d.wait)
            finally:d.close()

if __name__=='__main__':unittest.main()
