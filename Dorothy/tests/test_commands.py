"""Interpret explicit commands without silently converting speech into profile edits."""
import sys,os,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
import ipc
import episodes as ep
from core import Desktop,checksum,reference_query
from body import command
from local_cpu import open_model,torch

class Boundaries(unittest.TestCase):
    def test_unambiguous_names(self):
        for raw,result in [('我叫阿白','阿白'),('我叫张三丰','张三丰'),('叫我雨','雨'),('请叫我 Code 2','Code 2'),
                           ('/name 星星和月亮','星星和月亮'),('我的名字是长风与纸飞机','长风与纸飞机'),
                           ('以后叫我“小小的鲸鱼”','小小的鲸鱼'),('请记住：我叫小满。','小满')]:
            self.assertEqual(ep.category(raw),('name',result),raw)
        self.assertTrue(ep.category('记住：我叫了辆车')[0].startswith('note:'))

    def test_narration_never_changes_the_name(self):
        for clause in ('我叫了辆出租车','我叫同学去图书馆还书','我叫人帮忙','叫我帮你','我叫小月来',
                '我叫醒他','我叫小满给我带饭','叫我吃饭','我叫她来','我叫他睡觉它显示饿了',
                '我叫外卖','我叫了车','我叫医生','我叫你明天去','我叫小刘帮忙','我叫一声',
                '我的名字是个秘密','我的名字是什么','我叫他去睡觉','我叫了一份奶茶','我叫过朋友',
                '她说我叫小满','我叫小满的时候','假如我叫小月','我不叫小月','我叫你起来','我叫车',
                '我叫小明去','叫我起床','我叫什么？','我叫你名字','我叫小月打电话'):
            self.assertIsNone(ep.category(clause),clause)

    def test_library_is_not_a_narrative_prefix(self):
        for clause in ('查资料的时候遇到了一件有意思的事。','查资料的时候','查资料之前要做什么',
                       '搜资料真难','查阅资料发现了问题','/finder','我在搜资料','“查资料：星星”'):
            self.assertIsNone(reference_query(clause),clause)
        for prefix in ('查资料','搜资料','查阅资料：','搜资料 ','/find ','／ＦＩＮＤ：','查资料，'):
            self.assertEqual(reference_query(prefix+'香樟树'),'香樟树',prefix)
        for clause in ('查资料：','/find','搜资料'):self.assertEqual(reference_query(clause),'')

    def test_care_only_when_addressed(self):
        for key in ('我刚才叫她去睡觉','你吃饭了吗','你可别睡觉','我叫小鲸起床','睡觉？','我今晚不睡觉',
                    '如果我说醒醒','他说“醒醒”','我准备睡觉了，晚安。','吃饭的时候睡着了'):
            self.assertIsNone(command(key),key)
        for raw,k in [('多萝西，请醒醒。','wake'),('Dorothy，睡觉吧！','sleep'),('小鲸，吃饭','feed')]:
            self.assertEqual(command(raw),k)

    def test_desktop_receipt_keeps_first_name_and_narrative_turn(self):
        model=open_model();torch.set_num_threads(1)
        with tempfile.TemporaryDirectory(prefix='dorothy-commands-',dir=os.environ.get('TEMP')) as t:
            user=Desktop(t,model,clock=lambda:1763000000.,active=True,transport=lambda req:self.fail('cloud'))
            try:
                def talk(text):
                    draft=user.begin(text,uniform=.87)['draft']
                    user.confirm(draft['token'],checksum(draft['reply']))
                    return draft['reply']
                talk('我叫小满')
                talk('我叫了辆出租车')
                talk('我叫同学去图书馆还书')
                talk('查资料的时候遇到了一件有意思的事。')
                self.assertIn('小满',talk('我叫什么？'))
                self.assertEqual(user.db.execute('select pinned,excluded from events where id=1').fetchone(),(1,0))
                self.assertIn('reference',user.begin('查资料：香樟树'))
                self.assertEqual(user.store.turns,5)
                self.assertEqual(user.store.person.adapter.count,4)
                talk('以后叫我小月')
                self.assertIn('小月',talk('我叫什么？'))
            finally:user.close()

if __name__=='__main__':unittest.main()
