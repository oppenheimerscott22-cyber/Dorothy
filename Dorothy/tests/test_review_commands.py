"""One visible turn scope, even with the language service switched on."""
from pathlib import Path
from unittest.mock import patch
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'engine'))
import ipc
import action_evidence
import body
import encounter
import personal_questions
import providers
from core import Desktop, checksum
from local_cpu import open_model, torch


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets=ipc.model_assets()
        torch.set_num_threads(1)
        cls.model=open_model()

    def setUp(self):
        self.enterContext(patch.object(providers,'_post',side_effect=AssertionError('transport')))
        folder=self.enterContext(tempfile.TemporaryDirectory(prefix='dorothy-review-'))
        self.clock=1720000000.
        self.calls=[]
        def answer(req):
            self.calls.append(True)
            raise AssertionError('review sent to language adapter')
        self.d=Desktop(folder,self.model,clock=lambda:self.clock,active=self.assets['personal'],transport=answer)
        self.addCleanup(self.d.close)
        self.d.handle(dict(op='config',provider='local',model='protocol-test',
                           url=providers.CATALOG['local'][2],key='',enable=True,share=False))
        self.assertTrue(self.d.status()['cloud'])

    def send(self,text):
        self.clock+=120
        original=self.d.store.turns
        wanted=encounter.wording(self.d.db,text.strip())
        self.assertTrue(wanted)
        draft=self.d.handle(dict(op='begin',text=text))['draft']
        meta=self.d.wait['meta']
        self.assertEqual(draft['reply'],wanted)
        self.assertEqual((meta['via'],meta['obligation'],meta['creditKind']),('本地技能',True,'fixed'))
        self.assertFalse(action_evidence.eligible(meta))
        self.assertEqual(self.d.store.turns,original)
        receipt=dict(op='confirm',token=draft['token'],digest=checksum(wanted))
        a=self.d.handle(receipt)['state']
        b=self.d.handle(receipt)['state']
        self.assertEqual((a['turns'],a['updates'],b['turns']),(original+1,original,original+1))
        self.assertEqual(self.d.db.execute("select utterance from events where kind='turn' order by id desc limit 1").fetchone(),
                         (text.strip(),))
        self.assertFalse(self.calls)
        return wanted

    def test_unfamiliar_words_are_not_emotion_assignments(self):
        reply=self.send('/感受 亭子里那盏灯熄掉以后，在你脑子里留下的是什么？')
        self.assertIn('还没有',reply)
        self.send('/关系：朋友，还是家人？我想留给以后看看。')
        self.assertEqual(self.d.db.execute('select count(*) from words').fetchone(),(0,))
        self.assertEqual(action_evidence.read(self.d.db),{})

    def test_reserved_at_start_only_and_separate_from_care(self):
        for cmd,kind in [('/关系','bond'),('／感受','moment')]:
            for suffix in ['', '吃饭', ' 醒醒', '：睡觉', '。你快起来吧', '\n查资料：雪松树', ' 记住：一杯水']:
                self.assertEqual(personal_questions.classify(cmd+suffix),kind)
                self.assertIsNone(body.command(cmd+suffix))
        self.send(' ／关系 ')
        self.send('/感受\n睡觉')
        self.assertFalse(self.d.store.body.asleep)
        for quote in ['她打了“/感受”三个字。','请把 /关系 翻译成英文。','/name 海星','/关于心情','/feed']:
            self.assertIsNone(personal_questions.classify(quote))

    def test_full_limit_survives_and_oversize_fails_without_dispatch(self):
        line='/感受 '+'湖'*3996
        self.send(line)
        with self.assertRaises(providers.Invalid):
            self.d.handle(dict(op='begin',text=line+'水'))
        self.assertEqual(self.d.store.turns,1)
        self.assertFalse(self.calls)

    def test_asleep_requires_separate_wake(self):
        self.d.handle(dict(op='begin',text='睡觉'))
        for text in ['/感受', '/关系 醒醒', '／感受 吃饭']:
            r=self.d.handle(dict(op='begin',text=text))
            self.assertNotIn('draft',r)
            self.assertTrue(self.d.store.body.asleep)
            self.assertEqual(self.d.store.turns,0)
        self.d.handle(dict(op='begin',text='醒醒'))
        self.assertIn('关系', self.send('/关系'))

    def test_cancel_leaves_no_forced_scope_or_mutation(self):
        d=self.d
        before=d.status()
        r=d.begin('/感受 想听一点不一样的。',uniform=.2)['draft']
        d.cancel(r['token'])
        self.assertEqual(d.status(),before)
        d.handle(dict(op='off'))
        d.begin('今天屋檐上有只麻雀。',uniform=.2)
        self.assertFalse(d.wait['meta']['obligation'])
        self.assertEqual(d.wait['meta']['via'],'本地')
        d.cancel(d.wait['token'])
        self.assertFalse(self.calls)


if __name__=='__main__':
    unittest.main()
