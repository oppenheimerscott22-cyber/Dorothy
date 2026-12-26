"""A favourite, a name, a retired passage and a deliberate exclusion are different."""
from pathlib import Path
import sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
import ipc,episodes as memory
from core import Desktop,checksum
from providers import Invalid
from local_cpu import torch,open_model

class Bookmarks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.active=ipc.model_assets()['personal']
        cls.net=open_model()
    def setUp(self):
        temp=self.enterContext(tempfile.TemporaryDirectory(prefix='bookmarks-'))
        self.app=Desktop(temp,self.net,clock=lambda:1736294010.,active=self.active,
                         transport=lambda *_:self.fail('unexpected language request'))
        self.addCleanup(self.app.close)
    def ask(self,op,**options):return self.app.handle(dict(op=op,**options))
    def talk(self,text):
        d=self.app.begin(text,uniform=.5)['draft']
        return self.app.confirm(d['token'],checksum(d['reply']))['state']['history'][0]
    def mark(self,i,name):
        self.ask('label',id=i,name=name,domain='moment')
    def row(self,i):
        return next(r for r in self.ask('history')['items'] if r['id']==i)
    def edit(self,i,k):self.ask('edit',kind=k,id=i)
    def notes(self):return self.app.db.execute('select k,v,src from current_notes order by src').fetchall()
    def branch(self):
        before=self.ask('history')
        sid=self.ask('archive',action='save')['saved']['id']
        add=self.ask('archive',action='restore',id=sid,name='历史副本')['added']
        after=self.ask('select',id=add['id'])['state']
        self.assertEqual(before,self.ask('history'))
        self.assertFalse(after['cloud'])
    def test_automatic_repeat_does_not_erase_history(self):
        self.talk('记住：周六给薄荷浇水。')
        self.mark(1,'期待')
        self.talk('记住：周六给薄荷浇水。')
        self.assertEqual([r[-1] for r in self.notes()],[2])
        old=self.row(1)
        self.assertFalse(old['pinned'] or old['excluded'])
        self.assertEqual(old['labels'],[dict(domain='moment',name='期待')])
        self.edit(1,'pin')
        self.assertEqual([r[-1] for r in self.notes()],[1,2])
        self.assertEqual(self.notes()[0][:2],('manual:1','记住：周六给薄荷浇水。'))
        self.branch()
        self.talk('记住：周六给薄荷浇水。')
        self.assertEqual([r[-1] for r in self.notes()],[1,3])
        self.assertFalse(self.row(2)['excluded'])
        self.assertEqual(self.app.status()['updates'],2)
    def test_old_name_is_not_a_rename_command_when_starred(self):
        self.talk('我叫阿白')
        self.mark(1,'紧张')
        self.talk('我叫阿白')
        self.assertFalse(self.row(1)['excluded'])
        self.talk('以后叫我晓舟')
        self.mark(3,'愉快')
        self.assertEqual(self.notes(),[('name','晓舟',3)])
        self.assertEqual([r['id'] for r in self.ask('history',filter='hidden')['items']],[2,1])
        self.assertEqual(self.row(1)['labels'],[])
        self.assertTrue(self.row(1)['parked'])
        self.assertEqual(self.ask('trace')['trace']['rows'],[dict(id=3,words=[dict(domain='moment',name='愉快')])])
        self.assertNotIn('阿白',str(memory.pinned(self.app.db)))
        self.branch()
        for op in ('pin','unpin'):
            with self.assertRaises(Invalid):self.edit(1,op)
        self.edit(1,'include')
        self.assertEqual(self.row(1)['labels'],[dict(domain='moment',name='紧张')])
        self.edit(1,'pin')
        self.assertEqual(self.notes(),[('history:1','我叫阿白',1),('name','晓舟',3)])
        self.assertIn('历史原话',memory.pinned(self.app.db)[1]['quote'])
        self.assertTrue(self.row(3)['pinned'])
        self.assertFalse(self.row(3)['excluded'])
        self.assertEqual(self.row(3)['labels'][0]['name'],'愉快')
        self.assertIn('晓舟',self.talk('我叫什么？')['reply'])
        self.assertEqual(self.app.status()['turns'],4)
    def test_only_manual_exclusion_deletes_a_caption(self):
        self.talk('我叫晓舟')
        self.mark(1,'愉快')
        self.edit(1,'include')
        self.edit(1,'pin')
        self.assertEqual(self.notes(),[('name','晓舟',1)])
        self.talk('我叫阿青')
        self.edit(1,'include')
        self.edit(1,'exclude')
        self.assertFalse(self.row(1)['parked'])
        self.edit(1,'include')
        self.assertFalse(self.row(1)['labels'])
        self.edit(1,'pin')
        self.branch()
        self.assertIn('阿青',self.talk('我叫什么？')['reply'])
    def test_cross_contact_name_and_bookmark_scope(self):
        self.talk('我叫阿白')
        self.mark(1,'紧张')
        self.ask('contact',kind='add',name='第二位')
        self.talk('我叫阿白')
        self.talk('我叫阿青')
        with self.assertRaises(Invalid):self.edit(1,'pin')
        self.ask('contact',kind='select',id=1)
        self.assertEqual(self.notes(),[('name','阿白',1)])
        self.assertFalse(self.row(1)['excluded'])
        self.assertEqual(self.row(1)['labels'][0]['name'],'紧张')
        self.assertEqual(self.ask('history',filter='hidden')['items'],[])
    def test_cancel_repeat_and_name_change_preserve_existing_notes(self):
        self.talk('我叫晓舟')
        self.mark(1,'期待')
        self.talk('记住：周六给薄荷浇水。')
        before=self.ask('history'),self.notes()
        for text in ['我叫小影','记住：周六给薄荷浇水。']:
            q=self.app.begin(text,uniform=.5)['draft']
            self.app.cancel(q['token'])
            self.assertEqual(before,(self.ask('history'),self.notes()))

if __name__=='__main__':unittest.main()
