"""No personal files, provider credentials or public endpoints are accessed."""
import unittest,re,json,sqlite3,tempfile,threading,sys,os,math
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,HTTPServer
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'engine'))
import providers as p
from body import Body,command
from episodes import category,grams,distance
from skills import arithmetic,obligation
from language import analysis,assist,offline

class BodyTest(unittest.TestCase):
    def test_only_commands(self):
        for text in ('睡觉','你睡觉吧','快睡觉！','鲸娘，去睡觉','/sleep','睡吧。'):
            self.assertEqual(command(text),'sleep',text)
        for text in ('醒醒','起床','醒一醒','Dorothy，起床啦','/wake'):self.assertEqual(command(text),'wake',text)
        for text in ('吃饭','开饭了','喂食','/feed','多萝西 吃饭吧'):self.assertEqual(command(text),'feed',text)
        for text in ('我去睡觉','别睡觉','不要吃饭','你想不想睡觉？','睡觉？','他说“起床”','我叫醒你了吗','晚安',''):
            self.assertIsNone(command(text),text)
    def test_sleep_and_food(self):
        first=Body(1000.,satiety=.03)
        sleep,msg=first.care('sleep',0)
        self.assertNotIn('饿',msg)
        self.assertTrue(sleep.asleep)
        self.assertIs(sleep,sleep.care('feed',0)[0])
        self.assertIs(sleep,sleep.care('sleep',0)[0])
        with self.assertRaises(ValueError):sleep.sense('你在吗')
        with self.assertRaises(ValueError):sleep.after('还在')
        hours=sleep.project(1000.+86400)
        self.assertTrue(hours.asleep)
        self.assertLess(hours.pressure,sleep.pressure)
        awake=hours.care('wake',3)[0]
        self.assertFalse(awake.asleep);self.assertEqual(awake.reviewed,3)
        self.assertEqual(awake.care('wake',3)[0].nights,1)
        meal=awake.care('feed',3)[0]
        self.assertGreater(meal.satiety,awake.satiety)
        self.assertIs(meal,meal.care('feed',3)[0])
    def test_clock(self):
        b=Body(51.,energy=.5,battery=.3)
        self.assertEqual(b.project(11.),b)
        a=b.project(10000.); other=b.project(7282.).project(10000.)
        for k in ('battery','pressure','energy','strain','satiety','quiet'):
            self.assertAlmostEqual(getattr(a,k),getattr(other,k))
        self.assertLessEqual(a.energy,.9)
    def test_once(self):
        b=Body(1000).sense('输入')
        a=b.after('1234567890')
        self.assertAlmostEqual(b.energy-a.energy,.007)
        self.assertLess(a.battery,b.battery)
        self.assertGreater(a.load,b.load)
        self.assertLess(a.satiety,b.satiety)
        self.assertEqual(b.last_turn,0)
        with self.assertRaises(ValueError):b.after(' ')
    def test_valid_sensors(self):
        for elapsed in (0,100,90000,8640000):
            b=Body(1010).project(1010+elapsed)
            f=b.sensors(.4,[1,7],88,29)
            self.assertEqual(len(f),12);self.assertLessEqual(f[6],f[7])
            self.assertTrue(all(0<=v<=1 for v in f))
            self.assertEqual(f,b.sensors(.4,[7,1],88,29))
    def test_no_nan(self):
        for bad in (float('nan'),1.5,-1.,True):
            with self.assertRaises(ValueError):Body(1,battery=bad)

class LocalTests(unittest.TestCase):
    def test_notes(self):
        self.assertEqual(category('我叫小满'),('name','小满'))
        self.assertEqual(category('请记住：薄荷今天浇水了。')[1],'薄荷今天浇水了')
        for t in ('我叫什么','我不叫小满','我叫你睡觉','假如我叫小满','我叫小满吗？','你记住了吗？','我想睡觉'):
            self.assertIsNone(category(t),t)
    def test_numbers(self):
        self.assertEqual(arithmetic('帮我算一下 2 × 5 + 9 等于多少？').split('= ')[1],'19')
        self.assertEqual(arithmetic('6/2'), '6/2 = 3')
        self.assertIn('没有定义',arithmetic('3 / 0'))
        for x in ('(x+1)','2**200','9e99','min(1, 2)','2+【3】','0' * 200):
            self.assertIsNone(arithmetic(x))
    def test_requests(self):
        self.assertIsNone(obligation('今天发生了很多事'))
        self.assertEqual(obligation('只听我说就好，不用给我建议'),0)
        self.assertEqual(obligation('帮我分析一下原因'),1)
    def test_similar(self):
        self.assertEqual(distance(grams('小溪'),grams('小溪')),1)
        self.assertEqual(distance(set(),grams('小溪')),0)
        self.assertGreater(distance(grams('今天去看海'),grams('今天看海了吗')),0)

class ProviderTest(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.executescript("""create table preferences(provider,enabled,share);
            insert into preferences values('deepseek',0,0);
            create table providers(provider primary key,endpoint,model,secret);""")
        self.key='synthetic-key-never-real'
    def tearDown(self):self.db.close()
    def config(self,pid='deepseek',**kw):
        name,wire,url,model=p.CATALOG[pid]
        if not url:url='https://example.invalid/v1/{model}:generateContent' if wire=='gemini' else 'https://example.invalid/test'
        q=dict(provider=pid,model=model or 'model-demo',url=url,key=self.key,enable=True,share=False)
        q.update(kw);return p.configure(self.db,q)
    def test_vault(self):
        enc=p.vault(self.key.encode())
        self.assertNotIn(self.key.encode(),enc)
        self.assertEqual(p.vault(enc,False).decode(),self.key)
        with self.assertRaises(p.Invalid):p.vault(b'bad',False)
    def test_all_templates(self):
        self.assertEqual(len(p.profiles(self.db)),17)
        for pid,(_,wire,url,model) in p.CATALOG.items():
            with self.subTest(pid=pid):
                self.config(pid)
                def transport(req):
                    j=json.loads(req.data)
                    self.assertNotIn(self.key,req.full_url)
                    self.assertNotIn(self.key,req.data.decode())
                    self.assertEqual(req.method,'POST')
                    self.assertTrue(any(self.key in v for k,v in req.header_items()))
                    if wire=='responses':
                        self.assertFalse(j['store'])
                        return {'output':[{'type':'message','content':[{'type':'output_text','text':'ok'}]}]}
                    if wire=='chat':
                        self.assertEqual(j['messages'][1]['content'],'只发虚构题')
                        return {'choices':[{'message':{'content':'ok'}}]}
                    if wire=='messages':
                        self.assertIn('Anthropic-version',req.headers)
                        return {'content':[{'type':'thinking'},{'type':'text','text':'ok'}]}
                    self.assertNotIn('{model}',req.full_url)
                    return {'candidates':[{'content':{'parts':[{'thought':True,'text':'ignore'},{'text':'ok'}]}}]}
                self.assertEqual(p.complete(self.db,'任务','只发虚构题',transport=transport),'ok')
        self.assertNotIn(self.key,json.dumps(p.profiles(self.db)))
    def test_bad_responses(self):
        for pid in p.CATALOG:
            for obj in ({},None,{'choices':[{'message':{'content':'  '}}]}):
                with self.assertRaises(p.Offline):p.decode(pid,obj)
    def test_no_call(self):
        calls=[]
        self.config(enable=False)
        with self.assertRaises(p.Offline):p.complete(self.db,'a','b',transport=lambda x:calls.append(x))
        self.assertEqual(calls,[])
        self.assertEqual(assist(self.db,'a',1,Body(1),[],calls.append),(None,'本地',''))
        self.assertEqual(calls,[])
    def test_bad_configs(self):
        for addr in ('http://example.invalid/','http://127.0.0.1.example.invalid/a','file:///test','https://user:pass@example.invalid/','https://example.invalid/a?key=3','http://localhost:99999/a'):
            with self.assertRaises(p.Invalid):self.config('custom',url=addr)
        with self.assertRaises(p.Invalid):self.config('glm',url='https://example.invalid/url')
        with self.assertRaises(p.Invalid):self.config('custom4',url='https://example.invalid/url')
        with self.assertRaises(p.Invalid):self.config('local',url='https://example.invalid/url')
        with self.assertRaises(p.Invalid):self.config('openai',key='')
        with self.assertRaises(p.Invalid):self.config('openai',key='one\ntwo')
        self.assertEqual(self.db.execute('select count(*) from providers').fetchone()[0],0)
    def test_new_endpoint_requires_key(self):
        self.config('custom')
        row=self.db.execute('select endpoint,secret from providers').fetchone()
        with self.assertRaises(p.Invalid):self.config('custom',url='https://example.invalid/another',key='')
        self.assertEqual(row,self.db.execute('select endpoint,secret from providers').fetchone())
        self.config('custom',url='https://example.invalid/another',key='',enable=False)
        self.assertFalse(self.db.execute('select length(secret) from providers').fetchone()[0])
    def test_two_calls_no_shared_text(self):
        self.config()
        sent=[]
        def mock(req):
            item=json.loads(json.loads(req.data)['messages'][1]['content'])
            sent.append(item)
            val=json.dumps(dict(understanding='合成问题',material='素材')) if len(sent)==1 else '处理完毕。'
            return {'choices':[{'message':{'content':val}}]}
        response=assist(self.db,'虚构问题',1,Body(20),[],mock)
        self.assertEqual(response[0],'处理完毕。')
        self.assertEqual(len(sent),2)
        self.assertEqual(sent[0],{'current':'虚构问题'})
        self.assertEqual(set(sent[1]),{'current','draft','form','length'})
    def test_malformed_semantics(self):
        for raw in ('', '{}','{"understanding":"xx","material":"z","chosen":0}','[]','not json'):
            with self.assertRaises(p.Offline):analysis(raw)
        fence=chr(96)*3
        self.assertEqual(analysis(fence+'json\n{"understanding":"abc","material":"x"}\n'+fence)['material'],'x')
    def test_loopback_transport(self):
        seen=[]
        class Fixture(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                seen.append((self.path,json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                if self.path=='/redirect':
                    self.send_response(302);self.send_header('Location','/second');self.end_headers();return
                self.send_response(200);self.end_headers()
                self.wfile.write(json.dumps({'choices':[{'message':{'content':'15'}}]}).encode())
        with HTTPServer(('127.0.0.1',0),Fixture) as server:
            t=threading.Thread(target=server.serve_forever,daemon=True)
            t.start()
            try:
                with patch.dict(os.environ,{'no_proxy':'127.0.0.1'}):
                    root='http://127.0.0.1:'+str(server.server_port)
                    self.config('local',url=root+'/ok',key='')
                    self.assertEqual(p.complete(self.db,'只输出结果','7+8'),'15')
                    self.config('local',url=root+'/redirect',key='')
                    with self.assertRaises(p.Offline):p.complete(self.db,'只输出结果','7+8')
                    self.assertEqual([x[0] for x in seen],['/ok','/redirect'])
            finally:server.shutdown();t.join(3)

if __name__=='__main__':unittest.main()
