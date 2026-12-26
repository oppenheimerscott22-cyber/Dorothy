"""Runs against the actual four production tensors and a fresh, temporary database.
A mock transport is installed even in the opt-in provider tests.
"""
from pathlib import Path
import unittest,os,sys,json,tempfile,hashlib,sqlite3,math,copy,contextlib
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'engine')]
import ipc
from core import Desktop,checksum
import episodes as ep,providers
from plastic import Experience,Personal
from body import Body
import numpy as np
from local_cpu import open_model

def mock_msg(text):return {'choices':[{'message':{'content':text}}]}

class DesktopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta=ipc.model_assets()
        cls.model=open_model()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now=1770000000.
        self.calls=[]
        self.mockmode=''
        self.connect()
        self.addCleanup(lambda:self.app.close())
    def connect(self):
        self.app=Desktop(self.tmp.name,self.model,clock=lambda:self.now,transport=self.transport,active=self.meta['personal'])
    def reset(self):
        self.app.close();self.connect()
    def transport(self,req):
        payload=json.loads(req.data)
        messages=payload['messages']
        self.calls.append(messages[1]['content'])
        if self.mockmode=='timeout':raise TimeoutError
        if self.mockmode=='empty':return {}
        if self.mockmode=='wrong':return mock_msg('{"emotion":"angry","chosen":0}')
        if messages[1]['content']=='7 + 8 = ?':return mock_msg('15')
        j=json.loads(messages[1]['content'])
        if 'form' not in j:return mock_msg('{"understanding":"测试","material":"测试文本"}')
        if self.mockmode=='command':return mock_msg('睡觉')
        if self.mockmode=='json':return mock_msg('{"command":"sleep","chosen":1}')
        return mock_msg('可以分成两步。')
    def config(self,share=False):
        self.act('config',enable=True,share=share,provider='deepseek',key='synthetic-nonproduction',url=providers.CATALOG['deepseek'][2],model='local-test')
    def act(self,op,**params):return self.app.handle({'op':op,**params})
    def talk(self,text,uniform=.3):
        self.now+=180
        out=self.app.begin(text,uniform=uniform)
        if 'draft' not in out:return out
        d=out['draft']
        return self.act('confirm',token=d['token'],digest=checksum(d['reply']))
    def test_blank(self):
        s=self.act('hello')['state']
        self.assertEqual(s['history'],[])
        self.assertEqual(s['pins'],0)
        self.assertEqual(s['updates'],0)
        self.assertFalse(s['cloud'] or s['share'] or s['body']['asleep'])
        self.assertEqual(self.calls,[])
        self.assertEqual(sum(v.numel() for m in [self.model.model,self.model.mixer,self.model.bundle.head] for v in m.parameters()),40199527)
        self.assertTrue(all(not v.requires_grad for m in [self.model.model,self.model.mixer,self.model.bundle.head] for v in m.parameters()))
    def test_receipt(self):
        d=self.act('begin',text='我叫小云')['draft']
        self.assertEqual(self.app.store.turns,0)
        self.assertEqual(self.app.db.execute('select count(*) from events').fetchone()[0],0)
        with self.assertRaises(providers.Invalid):self.act('care',kind='sleep')
        with self.assertRaises(providers.Invalid):self.act('begin',text='重复')
        with self.assertRaises(providers.Invalid):self.act('confirm',token=d['token'],digest='x')
        kwargs=dict(token=d['token'],digest=checksum(d['reply']))
        a=self.act('confirm',**kwargs)['state']
        b=self.act('confirm',**kwargs)['state']
        self.assertEqual(a,b)
        self.assertEqual(a['turns'],1)
        self.assertEqual(a['updates'],0)
        self.assertEqual(a['pins'],1)
        self.assertLess(a['body']['energy'],.9)
        self.assertLess(a['body']['battery'],1)
        audit=a['trend']['audit']
        self.assertAlmostEqual(audit['post'][0],audit['sensors'][1]-.006-.0001*len(d['reply']))
        self.assertGreater(audit['post'][1],audit['sensors'][3])
    def test_cancel_all(self):
        prev=self.talk('第一段字')['state']
        self.now+=33
        d=self.app.begin('记住：虚构资料',uniform=.3)['draft']
        self.assertEqual(self.app.store.person.adapter.count,1)
        out=self.act('cancel',token=d['token'])['state']
        self.assertEqual(out['history'],prev['history']);self.assertEqual(out['updates'],0)
        self.reset()
        self.assertEqual(self.app.store.version,1)
        n=self.talk('第二段字')['state']
        self.assertEqual(n['updates'],1)
        self.assertEqual(n['pins'],0)
    def test_no_receipt_reboot(self):
        self.app.begin('我叫小满')
        self.reset()
        self.assertEqual(self.act('hello')['state']['turns'],0)
        self.assertEqual(self.act('hello')['state']['pins'],0)
    def test_sql_failure(self):
        self.talk('第一句话')
        before=self.act('hello')
        d=self.act('begin',text='记住：天空')['draft']
        with patch.object(self.app.store,'commit',side_effect=sqlite3.OperationalError('simulated')):
            with self.assertRaises(sqlite3.OperationalError):
                self.act('confirm',token=d['token'],digest=checksum(d['reply']))
        self.assertEqual(self.act('hello'),before)
        self.assertEqual(self.talk('新的第二句话')['state']['turns'],2)
    def test_sleep(self):
        self.config()
        self.talk('你好')
        base=self.talk('睡觉')['state']
        self.assertTrue(base['body']['asleep'])
        self.assertNotIn('饿',base['history'][0]['reply'])
        n=len(self.calls)
        self.now+=3*86400
        self.reset()
        for s in ('普通聊天','吃饭','睡觉','说“醒醒”','不要起床','你要醒醒吗？'):
            locked=self.talk(s)['state']
            self.assertTrue(locked['body']['asleep'])
            self.assertEqual(locked['version'],base['version'])
            self.assertEqual(locked['updates'],0)
        with self.assertRaises(providers.Invalid):self.act('test')
        self.assertEqual(len(self.calls),n)
        unlocked=self.talk('醒醒')['state']
        self.assertFalse(unlocked['body']['asleep'])
        self.assertEqual(unlocked['body']['reviewed'],1)
        self.assertEqual(unlocked['history'][-1]['cycles'],1)
        got=self.act('care',kind='feed')['state']
        self.assertGreater(got['body']['satiety'],unlocked['body']['satiety'])
        self.assertEqual(self.act('care',kind='feed')['state']['version'],got['version'])
        self.assertEqual(len(self.calls),n)
        self.assertEqual(self.talk('继续聊天')['state']['updates'],1)
    def test_rename(self):
        a=self.talk('我叫阿白')['state']
        b=self.talk('我叫小月')['state']
        self.assertEqual(b['pins'],1)
        self.assertTrue(b['history'][1]['excluded'])
        self.assertIn('小月',self.talk('我叫什么？')['state']['history'][0]['reply'])
        self.assertEqual(self.act('history',filter='hidden')['items'][0]['id'],a['history'][0]['id'])
        self.act('edit',id=b['history'][0]['id'],kind='exclude')
        self.reset()
        self.assertIn('还没告诉',self.talk('我叫什么？')['state']['history'][0]['reply'])
    def test_memory(self):
        r=self.talk('记住：周末去野餐')['state']
        i=r['history'][0]['id']
        self.assertEqual(len(self.act('history',filter='pins')['items']),1)
        self.assertIn('周末去野餐',self.talk('还记得野餐吗？')['state']['history'][0]['reply'])
        self.assertEqual(len(self.act('history',query='野餐')['items']),2)
        self.act('edit',id=i,kind='exclude')
        self.assertEqual(self.act('hello')['state']['pins'],0)
        self.act('edit',id=i,kind='include')
        self.assertEqual(self.act('hello')['state']['pins'],0)
        self.act('edit',id=i,kind='pin')
        self.assertEqual(self.act('hello')['state']['pins'],1)
    def test_individuals(self):
        self.config()
        a=self.talk('我叫小满')['state']
        self.talk('睡觉')
        b=self.act('create',name='乙')['state']
        self.assertNotEqual(a['id'],b['id'])
        self.assertEqual(b['history'],[])
        self.assertFalse(b['body']['asleep'] or b['cloud'])
        self.assertFalse(any(p['hasKey'] for p in b['settings']['providers']))
        with self.assertRaises(providers.Invalid):self.act('create',name='乙')
        with self.assertRaises(providers.Invalid):self.act('select',id='../oops')
        self.talk('我叫小谷')
        a2=self.act('select',id=a['id'])['state']
        self.assertTrue(a2['cloud'] and a2['body']['asleep'])
        self.talk('起床')
        self.assertIn('小满',self.talk('我叫什么')['state']['history'][0]['reply'])
        self.assertNotIn('小谷',json.dumps(self.act('hello'),ensure_ascii=False))
        self.reset()
        self.assertEqual(self.app.store.uid,a['id'])
        self.assertEqual(len(self.calls),0)
    def test_cloud_control(self):
        self.talk('记住：不能向外发送的虚构原话')
        self.config()
        self.talk('虚构题目')
        self.assertEqual(len(self.calls),2)
        self.assertNotIn('不能向外发送',''.join(self.calls))
        self.assertEqual(set(json.loads(self.calls[0])),{'current'})
        for x in ('energy','battery','localWeights','sensors','hidden','variance','synthetic-nonproduction'):
            self.assertNotIn(x,''.join(self.calls))
        self.config(share=True)
        self.talk('额外虚构题目')
        self.assertIn('不能向外发送',self.calls[2])
        self.assertEqual(self.act('test')['notice'][:4],'连接成功')
        self.assertEqual(self.calls[-1],'7 + 8 = ?')
        self.act('off')
        self.talk('暂停发送')
        self.assertEqual(len(self.calls),5)
        self.act('forget',provider='deepseek')
        self.assertEqual(self.app.db.execute('select count(*) from providers').fetchone()[0],0)
    def test_service_fallback_and_no_actuation(self):
        self.config()
        for code in ('timeout','empty','wrong','json','command'):
            self.mockmode=code
            v=self.talk('仅供测试的话题 '+code)
            self.assertFalse(v['state']['body']['asleep'])
            if code!='command':
                self.assertEqual(v['state']['history'][0]['via'],'本地')
                self.assertTrue(v['notice'])
            else:self.assertEqual(v['state']['history'][0]['reply'],'睡觉')
        self.assertEqual(self.app.store.turns,5)
    def test_cloud_cannot_choose(self):
        self.config()
        self.mockmode='wrong'
        a=self.talk('一段无特殊要求的输入',.75)['state']
        self.assertEqual(a['trend']['audit']['chosen'],1)
        self.assertEqual(a['trend']['audit']['prob'],[.5,.5])
        self.assertEqual(a['history'][0]['via'],'本地')
        b=self.talk('只听我说就好',.97)['state']
        self.assertEqual(b['trend']['audit']['chosen'],0)
        self.assertEqual(b['trend']['audit']['prob'],[1.,0.])
    def test_corruption(self):
        self.talk('时光')
        with self.app.db:self.app.db.execute('update state set digest=?',('bogus',))
        with self.assertRaises(providers.Invalid):self.app.store.reload()
        self.assertEqual(self.app.db.execute('select count(*) from events').fetchone()[0],1)
    def test_local_queries(self):
        self.config()
        for q,part in [('今天星期几','星期'),('2 + 5 × 8','42'),('你有什么变化','还太少'),('你有感情吗','还说不准'),('你叫什么名字','Dorothy')]:
            self.assertIn(part,self.talk(q)['state']['history'][0]['reply'],q)
        self.assertEqual(self.calls,[])
    def test_growth_restore(self):
        for j in range(21):
            text='我最近在观察窗台的植物。' if j%2==0 else '一场校园运动会'
            r=self.talk(text,.9 if j%4<2 else .1)['state']
            self.assertEqual(r['turns'],j+1)
            self.assertEqual(r['updates'],j)
            a=r['trend']['audit']
            self.assertTrue(1<=len(a['active'])<=2)
            self.assertEqual(len(a['sensors']),12)
            self.assertAlmostEqual(sum(a['mixture']),1,places=5)
            self.assertAlmostEqual(sum(a['prob']),1,places=6)
            self.assertAlmostEqual(sum(a['localWeights']),1,places=6)
        self.assertGreaterEqual(r['blocks'],2)
        now=self.now
        draft=self.app.begin('晚上的窗台植物',uniform=.55)['draft']
        first=copy.deepcopy(self.app.wait['meta'])
        self.act('cancel',token=draft['token'])
        self.reset()
        self.now=now
        self.app.begin('晚上的窗台植物',uniform=.55)
        second=self.app.wait['meta']
        for k in ('prob','chosen','mixture','expected','retained','localWeights','active','full_p0','erased_p0'):
            np.testing.assert_allclose(first[k],second[k],atol=1e-7,err_msg=k)
    def test_history_bounds(self):
        for _ in range(36):
            self.act('care',kind='sleep')
            self.act('care',kind='wake')
        a=self.act('history')
        self.assertEqual(len(a['items']),65)
        self.assertTrue(a['more'])
        b=self.act('history',before=a['items'][-1]['id'])
        self.assertEqual(len(b['items']),7)
        self.assertFalse(b['more'])
        self.assertEqual(self.app.store.turns,0)
        self.assertEqual(self.app.store.person.adapter.count,0)
    def test_no_empty_calls(self):
        for t in ('',' ','   \r\n','x\0y','z'*4001):
            with self.assertRaises(providers.Invalid):self.act('begin',text=t)
        for op in ('','unbound','care','edit','config','bad'):
            with self.assertRaises(providers.Invalid):self.act(op)
        self.assertEqual(self.app.store.turns,0)
        self.assertFalse(self.calls)

class AdaptTest(unittest.TestCase):
    def test_learner(self):
        e=Experience()
        x=np.zeros(15);options=np.zeros((5,2));m=np.array([.1,.2])
        base,div,e.last,w=e.forecast(x,options,m)
        np.testing.assert_allclose(base,m,atol=1e-12)
        self.assertTrue(e.observe([.35,-.1]))
        self.assertFalse(e.observe([.35,-.1]))
        pred,_,e.last,_=e.forecast(x,options,m)
        self.assertGreater(pred[0],m[0]);self.assertLess(pred[1],m[1])
        y=Experience.load(e.dump())
        np.testing.assert_equal(y.last[0],e.last[0])
        wrong=e.dump();wrong['score'][2]=float('nan')
        with self.assertRaises(ValueError):Experience.load(wrong)
        wrong=e.dump();wrong['xx'][0][0][1]=9
        with self.assertRaises(ValueError):Experience.load(wrong)

if __name__=='__main__':unittest.main()
