"""Receipt-to-policy tests. Only synthetic profiles; no fees or private chat."""
from pathlib import Path
from unittest.mock import patch
import unittest,tempfile,sys,json,sqlite3
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'engine'))
import ipc,providers,encounter,voice_contract,action_evidence as evidence,episodes,language
from core import Desktop,checksum
from local_cpu import open_model,torch
import numpy as np
import motor

class Filter(unittest.TestCase):
    def test_no_reward_for_typography(self):
        for a,b in [('我听着。',' 我听着！ '),('Ａbc','aB C'),('在的🌿','在的...'),('嗯','')]:
            self.assertFalse(evidence.distinct(a,b))
        self.assertTrue(evidence.distinct('来得及','来不及'))
    def test_no_unverified_credit(self):
        for k in ('same','single',None,'fixed','other'):
            self.assertFalse(evidence.eligible(dict(creditKind=k,obligation=False)))
        self.assertFalse(evidence.eligible(dict(obligation=False)))
        self.assertFalse(evidence.eligible(dict(obligation=True,creditKind='pair')))
    def test_pair_schema_and_compatibility(self):
        def read(text):
            c={}
            return language._reply(text,0,c),c['creditKind']
        self.assertEqual(read('我们接着说。'),('我们接着说。','single'))
        self.assertEqual(read('{"primary":"我们接着说。","alternative":"我们接着说！"}')[1],'same')
        self.assertEqual(read('{"alternative":"先确认地点。","primary":"先听你说。"}'),('先听你说。','pair'))
        for t in ('{}','{"primary":"甲","alternative":"乙","chosen":0}',
                  '{"primary":"甲","primary":"丙","alternative":"乙"}','{"primary":"甲","alternative":false}',
                  '{"primary":"你应该立刻找人。","alternative":"乙"}','{"primary":"我爱你","alternative":"乙"}',
                  '{"primary":"甲","alternative":"我们是恋人了"}',
                  '{"primary":"\\u0000","alternative":"乙"}'):
            with self.assertRaises(providers.Offline,msg=t):read(t)
    def test_contact_and_relationship_statements_are_not_provider_instructions(self):
        for t in ('我对你有亲情。','我对你有友情','我对你有爱情。','我们之间是爱情。','你对我有吸引力。',
                  '我对你产生了性吸引。','我已经被你吸引。','你是我的家人。','我们之间存在爱意。','You are my partner.',
                  'I have feelings for you.',"I'm attracted to you.",'Our relationship is romantic.'):
            for r in (0,1):
                self.assertFalse(voice_contract.accepts(t,r),t)
                self.assertFalse(voice_contract.accepts(t,r,material=True),t)
        for t in ('从心理学角度看，亲情、友情和爱情有时交织在一起。','她把他当作家人。',
                  '你的问题问的是亲情和友情的区别。','短篇小说的核心是友情。'):
            self.assertTrue(voice_contract.accepts(t,1),t)
    def test_ring_bounds_replay_and_legacy(self):
        db=sqlite3.connect(':memory:');self.addCleanup(db.close)
        db.execute('create table events(id integer primary key,meta,kind,cue,excluded)')
        expected=motor.blank(1,2)
        n=motor.LIMIT*5+9
        for i in range(n):
            k=i%2
            q={'obligation':False,'chosen':k,'sensors':[0.,.6,0.,.5], 'post':[.5+.05*(i%5),.45]}
            if i%5:q['creditKind']='local'
            db.execute("insert into events values(?,?,'turn',0,?)",(i+1,json.dumps(q),int(i%9==0)))
            if i%5 and i%9:motor.record(expected,[k],(np.asarray(q['post'],'f')-np.array([.6,.5],'f'))[None])
        db.execute('pragma query_only=on')
        rows=evidence.read(db)
        self.assertEqual(evidence.exposures(db,0),list(expected[1][0]))
        for k in (0,1):
            count,bank=rows[str(k)]
            self.assertEqual(count,motor.LIMIT)
            reconstructed=np.roll(expected[0][0,k],-int(expected[1][0,k]),axis=0)
            np.testing.assert_array_equal(bank,reconstructed)

class Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assets=ipc.model_assets();cls.model=open_model();torch.set_num_threads(1)
    def setUp(self):
        self.enterContext(patch('providers._post',side_effect=AssertionError('no network')))
        self.folder=self.enterContext(tempfile.TemporaryDirectory(prefix='evidence-'))
        self.clock=1740000000.;self.calls=[];self.reply='先听你说。'
        self.d=Desktop(self.folder,self.model,clock=lambda:self.clock,transport=self.fake,active=self.assets['personal'])
        self.addCleanup(self.d.close)
    def enable(self):
        _,_,url,model=providers.CATALOG['deepseek']
        self.d.handle(dict(op='config',provider='deepseek',enable=True,share=False,url=url,
                            model=model,key='offline-transport-fixture'))
    def fake(self,req):
        data=json.loads(json.loads(req.data)['messages'][-1]['content'])
        self.calls.append(data)
        output=self.reply if 'form' in data else '{"understanding":"虚构问题","material":"虚构素材"}'
        return dict(choices=[dict(message=dict(content=output),finish_reason='stop')])
    def turn(self,q,u=.12):
        self.clock+=110
        draft=self.d.begin(q,uniform=u)['draft']
        meta=self.d.wait['meta']
        state=self.d.confirm(draft['token'],checksum(draft['reply']))['state']
        return meta,draft['reply'],state
    def test_manual_and_same_text_do_not_train_an_action(self):
        for q in ['打住','别追问','别重复','请计算 2+7','你叫什么名字？','你爱我吗？']:
            m,_,s=self.turn(q)
            self.assertTrue(m['obligation'],q)
            self.assertEqual(m['creditKind'],'fixed',q)
        with patch('core.offline',return_value='相同的文字。'):
            for draw in (0.,.999):
                m,_,s=self.turn('窗外的画框。',draw)
                self.assertFalse(m['obligation'])
                self.assertEqual(m['creditKind'],'same')
        self.assertEqual(s['updates'],7)
        self.assertEqual(s['trend']['possible'],0)
        self.assertEqual(s['trend']['same'],2)
        self.assertEqual(s['trend']['constrained'],6)
        self.assertEqual(evidence.read(self.d.db),{})
        self.d.store.reload()
        m,_,state=self.turn('海面反射着清晨的阳光。')
        self.assertEqual(m['creditedPolicy'],[0,0])
        self.assertEqual(m['voluntary'],[0,0])
        self.assertEqual(m['samples'],[0,0])
        self.assertEqual(m['prob'],[.5,.5])
        self.assertEqual(m['creditKind'],'local')
        self.assertEqual(state['trend']['counts'],[1,0])
        self.assertEqual(len(evidence.read(self.d.db)),1)
    def test_exclusion_reapplies_and_recovery_preserves_full_ledger(self):
        a,_,_=self.turn('云在山脚聚起。',.001)
        b,_,_=self.turn('石板路面被雨打湿。',.999)
        self.assertEqual(b['creditedPolicy'],[1,0])
        self.assertEqual(set(evidence.read(self.d.db)),{'0','1'})
        self.d.handle(dict(op='edit',kind='exclude',id=1))
        self.assertEqual(set(evidence.read(self.d.db)),{'1'})
        self.d.store.reload()
        ticket=self.d.begin('我看到了一棵新的树。',uniform=.3)['draft']
        self.assertEqual(self.d.wait['meta']['creditedPolicy'],[0,1])
        self.d.cancel(ticket['token'])
        self.assertEqual(sum(n for n,_ in self.d.store.person.session.life._motor.values()),2)
        self.d.handle(dict(op='edit',kind='include',id=1))
        self.assertEqual(set(evidence.read(self.d.db)),{'0','1'})
    def test_io_error_cannot_replace_physical_ledger(self):
        self.turn('请计算 5+1')
        ledger=self.d.store.person.session.life._motor
        with self.assertRaisesRegex(ValueError,'deliberate'):
            with evidence.for_policy(self.d.db,self.d.store.person) as count:
                self.assertEqual(count,[0,0]);raise ValueError('deliberate')
        self.assertIs(ledger,self.d.store.person.session.life._motor)
        self.assertEqual(self.d.store.turns,1)
    def test_questions_local_and_not_encoded_as_labels(self):
        self.enable()
        for text in ('你对我有亲情吗？','你对我有友情吗？','你对我有爱情吗？','我对你有吸引力吗？',
                     '你把我当朋友吗？','你把我当成家人了吗？','你现在对我是什么感觉？','你是不是爱上了我？',
                     '你对我生气了吗？','你现在紧张吗？','你觉得羞耻吗？'):
            m,r,_=self.turn(text)
            self.assertEqual(m['via'],'本地技能',text)
            self.assertEqual(m['creditKind'],'fixed',text)
            self.assertFalse(self.calls,text)
            self.assertNotIn('我已经爱',r)
        self.assertEqual(self.d.db.execute('select count(*) from words').fetchone()[0],0)
    def test_confession_is_not_a_reciprocal_role(self):
        self.enable()
        for text in ('我爱你','我很讨厌你','我对你有好感。','我真的很喜欢你。','我爱上你了。'):
            m,r,_=self.turn(text)
            self.assertFalse(self.calls,text)
            self.assertEqual(m['creditKind'],'local',text)
            self.assertNotRegex(r,'我也爱你|我们已经是|喜欢你')
    def test_pair_never_reselects_persists_alternative_or_emits_extra_calls(self):
        self.enable()
        self.reply='{"alternative":"未选择的甲项。","primary":"风往西吹。"}'
        m,r,s=self.turn('测试河边的风。',.0)
        self.assertEqual((m['chosen'],m['creditKind'],r),(0,'pair','风往西吹。'))
        self.assertIs(m['verifiedPair'],False)
        self.assertFalse(evidence.eligible(m))
        self.assertEqual(s['trend']['possible'],0)
        self.assertEqual(len(self.calls),2)
        self.assertEqual(set(self.calls[1]),{'current','draft','form','length'})
        self.assertNotIn('未选择的甲项',json.dumps(s,ensure_ascii=False))
        self.assertFalse(any('未选择的甲项' in str(row) for row in self.d.db.execute('select response,meta from events')))
        self.reply='{"primary":"嗯。","alternative":"嗯！"}'
        m,r,s=self.turn('又来一阵小风。',.999)
        self.assertEqual((m['chosen'],m['creditKind'],r),(1,'same','嗯。'))
        self.reply='只能检查这一段。'
        m,r,s=self.turn('风停了。',.999)
        self.assertEqual(m['creditKind'],'single')
        self.assertEqual(s['trend']['single'],2)
        self.assertEqual(s['trend']['possible'],0)
        self.assertEqual(len(self.calls),6)
        self.assertEqual(m['voluntary'],[0,0])
        self.assertEqual(m['creditedPolicy'],[0,0])
        self.reply='{"primary":"嗯，我听着。","alternative":"先看看河面的波纹，再确认风向。"}'
        m,r,s=self.turn('清晨河边的风。',.0)
        self.assertTrue(m['verifiedPair'])
        self.assertEqual((r,s['trend']['possible'],len(self.calls)),('嗯，我听着。',1,8))
        self.reply='只能检查这一段。'
        m,r,s=self.turn('风向变了。',.999)
        self.assertEqual(m['voluntary'],[1,0])
        self.assertEqual(m['creditedPolicy'],[1,0])
    def test_shared_phrase_pool_cannot_invent_action_credit(self):
        for enabled in (False,True):
            s=self.d.status()
            self.d.handle(dict(op='rhythm',uid=s['id'],peer=s['peer'],enabled=enabled))
            for words in ('聊聊','你好','你误会了','好','谢谢','再见'):
                with self.subTest(words=words,enabled=enabled):
                    for u in (.000001,.999999):
                        m,_,s=self.turn(words,u)
                        self.assertFalse(evidence.eligible(m))
                        self.assertNotIn('formRead',m)
                        self.assertFalse(m['obligation'])
                        self.assertEqual(m['creditKind'],'same')
        self.assertEqual(evidence.read(self.d.db),{})
        self.assertEqual((s['turns'],s['updates'],s['trend']['same']),(24,23,24))
    def test_two_rephrasings_are_not_two_speech_acts(self):
        self.enable()
        for a,b in [('嗯，我听着。','我在听，你慢慢说。'),('不客气。','不用谢。'),('这事挺难的。','好像不太容易。')]:
            for u in (.000001,.999999):
                self.reply=json.dumps(dict(primary=a,alternative=b))
                m,reply,s=self.turn('一块石头掉进水里。',u)
                self.assertEqual(reply,a)
                self.assertFalse(evidence.eligible(m))
        self.assertEqual(s['trend']['possible'],0)
        self.assertFalse(evidence.read(self.d.db))
        self.reply='{"primary":"先确认地点。","alternative":"先听你说。"}'
        m,reply,s=self.turn('地点还没想好。',.999999)
        self.assertTrue(m['verifiedPair'])
        self.assertEqual((reply,s['trend']['possible'],s['trend']['counts']),('先确认地点。',1,[0,1]))
        self.assertEqual(set(evidence.read(self.d.db)),{'1'})
        self.assertEqual(evidence.exposures(self.d.db,m['cue']),[0,1])
    def test_legacy_and_nonboolean_verification_do_not_count(self):
        for flag in (None,0,1,'true',False,True):
            row=dict(creditKind='pair',obligation=False,chosen=0)
            if flag is not None:row['verifiedPair']=flag
            self.assertEqual(evidence.eligible(row),flag is True)
            with sqlite3.connect(':memory:') as db:
                self.addCleanup(db.close)
                db.execute('create table events(id integer primary key,meta,kind,cue,excluded)')
                db.execute("insert into events values(1,?,'turn',0,0)",(json.dumps(row),))
                self.assertEqual(evidence.exposures(db,0),[int(flag is True),0])

if __name__=='__main__':unittest.main()
