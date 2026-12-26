"""Synthetic, local metamorphic tests for two-episode binding."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'engine' if HERE.name == 'tests' else HERE))
try:
    from binding import bind, focus
finally:
    sys.path.pop(0)


class GeneralBindingTests(unittest.TestCase):
    def reject(self, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertIsNone(bind(text))
                self.assertIsNone(focus(text))

    def test_echo_pair_permutation_matrix(self):
        # Not a vocabulary of actors. Change either handle, selected subject,
        # order or assignment; check the whole anonymous pair, not just a hit.
        aliases = (
            ('向羽','谭安'), ('莫晓岚','徐卓'), ('夏雪','岳成远'), ('欧阳思柔','钱晓钟'),
            ('余老师','黎同学'), ('柴师傅','沈经理'), ('赵医生','郑教练'), ('尹教授','江护士'),
            ('冯女士','邱先生'), ('孔同学','阿洛'), ('小竹','老余'), ('欣欣','糖糖'),
            ('小南瓜','小冬瓜'), ('Evan','haru'), ('U','V'), ('Ollie','路宁'))
        frames = (
            ('先是','，再是','挑了{}','下次我再请教{}。'),
            ('先前','；随后','决定拿{}','我正要给{}打电话。'),
            ('起先','。接下来','没用过{}','上周我就见过{}。'),
            ('首先，','，其次，','正练习{}','我刚跟{}通了电话。'),
            ('前些天','，另一次','想着{}','你还记得{}那件事吗？'),
            ('这一次是','；上一次是','把{}放在桌上','我打算去问{}本人。'),
            ('','，而','转述的是{}','过了一会，我刚巧碰到了{}。'),
            ('','\n','没有看到{}','{}呢？'))
        for x,y in aliases:
            for start,sep,stem,end in frames:
                for a,c in ((x,y),(y,x)):
                    for first,second in (('纸船','彩球'),('彩球','纸船')):
                        content = stem.format(first), stem.format(second)
                        events = start+a+content[0]+sep+c+content[1]+'。'
                        for actor,expected in ((a,content),(c,content[::-1])):
                            text = events+end.format(actor)
                            with self.subTest(text=text):
                                self.assertEqual(bind(text),expected)
                                self.assertEqual(focus(text),(actor,expected[0]))

    def test_ascii_tokens_nfkc_and_subject_repetitions(self):
        text = 'Ｋｉｍ拿起蓝笔；Ｃｌａｒａ拿起白纸。我等到了ｋｉｍ。'
        self.assertEqual(bind(text),('拿起蓝笔','拿起白纸'))
        self.assertEqual(focus(text),('Kim','拿起蓝笔'))
        text = 'A收起画板；B拿起相机。我在AI展馆又见到了A。'
        self.assertEqual(bind(text),('收起画板','拿起相机'))
        text = 'Max准备了纸，mAx又拿了笔；Noah准备了纸，NOAH拿了剪刀。我约MAX。'
        self.assertEqual(bind(text),('又拿了笔','拿了剪刀'))
        self.assertEqual(focus(text),('Max','又拿了笔'))
        text = '先前林如说会来，后来林如没来；沈如说会来，后来沈如到了。我准备联系沈如。'
        self.assertEqual(bind(text),('说会来，到了','说会来，没来'))
        self.reject('V买了纸；R买了笔。我想找Vera。','Jan发了信；Tom发了卡。我想找Jane。',
                    'Lea捡到纸；LEA捡到笔。去找Lea。','Al带来纸；Albert带来笔。我找Al。')

    def test_attribution_correction_and_shared_setup(self):
        text = '王嘉答应了，后来没到。更正：王嘉到了；穆言答应了，后来没到。再问王嘉。'
        self.assertEqual(bind(text),('没到，更正:到了','没到'))
        text = '杜老师转述：“他说‘没去’，更正了两次。”；凌师傅转述：“他说‘去了’，后来没有改口。”再问凌师傅。'
        self.assertEqual(bind(text),('转述:“他说‘去了’,后来没有改口。”','转述:“他说‘没去’,更正了两次。”'))
        text = '许老师说过自己不会跳舞；齐同学说过自己会跳舞。还记得许老师吗？'
        self.assertEqual(focus(text),('许老师','说过自己不会跳舞'))
        text = '我和郑同学拿了绿笔，我和蔡医生拿了红笔。过了一会，我决定联系蔡医生。'
        self.assertEqual(bind(text),('我和拿了红笔','我和拿了绿笔'))
        text = '我原本以为顾珍错过了末班车；我原本以为苏维赶上了末班车。我去找苏维。'
        # No independent boundary for both ordinary names in this asymmetric pair.
        self.assertIsNone(bind(text))
        text = '我原本以为顾珍拿了白纸；我原本以为苏维拿了黄纸。我先去找苏维。'
        self.assertEqual(bind(text),('我原本以为拿了黄纸','我原本以为拿了白纸'))

    def test_name_final_or_adverb(self):
        text = '宁月说过会来，后来没来；沈晓刚说过会来，后来到了。'
        self.assertEqual(focus(text+'我想问沈晓刚。'),('沈晓刚','说过会来，后来到了'))
        self.reject(text+'我想问宁月。')
        text = '宁月刚说过会来，后来没来；沈晓刚说过会来，后来到了。我想问宁月。'
        self.assertEqual(bind(text),('刚说过会来，后来没来','刚说过会来，后来到了'))

    def test_unconfirmed_nickname_boundary(self):
        text = '小雨点拿着白纸，小林拿着蓝纸。下次我想找'
        self.assertEqual(bind(text+'小雨点。'),('拿着白纸','拿着蓝纸'))
        # '点' could be part of the nickname. Do not emit it as an event.
        self.reject(text+'小林。','老同学答应过来，新同学没过来。我找老同学。')

    def test_time_location_and_activity_are_not_person_handles(self):
        self.reject(
            '今天上午拿来纸，明天下午拿来笔。我刚见到今天上午。',
            '星期三答应下雨；星期四答应晴天，等星期三。',
            '周末说不上班；下周说可以办理。我问周末。',
            '东门贴了红字，西门贴了蓝字，我又想起东门。',
            '小河旁边放着篮子，小溪旁边放着书。我刚见到小河。',
            '老街安排修灯，小巷安排修路，我接下来去找老街。',
            'A组答应帮我，B组答应接我，我在等B。',
            '甲班约我集合，乙班约我取书，我要去找甲班。',
            '甲方案要用胶水，乙方案要用剪刀，今天我还选乙方。',
            '河边有了新路；海边有了小花，我要去找海边。',
            '骑车让我放松，慢跑让我兴奋，下次我选慢跑。',
            '小提琴选了古典，大提琴选了流行，我接下来找小提琴。',
            '看书让我很开心，唱歌让我兴奋，我又想起看书。',
            '电话说有人在；短信说没人到。接下来选电话。',
            '第一位说他见过，第二位说他没有见过。再问第二位。',
            '老师答应帮忙，医生没答应，我要请教老师。',
            '我老师跟我约好见面，你老师跟我约好接送。我们找我老师。')

    def test_neither_a_third_speaker_nor_a_joint_action_is_one_referent(self):
        self.reject(
            '余老师叫我联系戚师傅；卢医生叫我联系何教授。我想找卢医生。',
            '郑老师说“关老师表示他到过”，白师傅说没看到。我再约郑老师。',
            '余老师与赵老师同行，许医生一个人出发。我想再找余老师。',
            '赵同学在等老周，唐老师在等老张，我还想找赵同学。',
            '李老师一起出发；陈老师没参加。王同学想约李老师。',
            '李老师一起出发；陈老师没参加。王小云让我联系李老师。',
            '小梨去了山上，阿梅出了门。周薇想联系阿梅。',
            '林薇说自己没到；吴晴说自己到了。吴晴建议我再找林薇。',
            'Carol请我帮忙，Rita承诺过来，Hardy问我有没有见过Carol。',
            '林雨说会去，孟山说不去，林雨说不想去。我先找孟山。',
            '罗阳答应明天去，张平答应今天去，陈秀昨天就去了。我准备联系罗阳。',
            '张老师去上课，李老师去喝茶。我想联系李老师的同学。',
            '小江先到，阿宁后到。你知道小江和阿宁谁先来吗？',
            '阿洋先到了，阿沫没去，另一位说他没见过，我想问阿洋。',
            '王经理答应帮忙，先前说会帮我，后来没来。我还想再找王经理。')

    def test_unchosen_new_episode_and_limits(self):
        self.reject(
            '云老师带着纸，胡师傅带着笔。云老师要去另一条街买书。',
            '江华登记了日期，陆青登记了地址。谁登记了日期？',
            '云老师拿了纸；钟老师拿了笔。有人说“去找钟老师”。',
            '周医生选蓝色；沈老师选白色。“周医生呢？',
            '周医生选蓝色；沈老师选白色。还记得沈医生吗？',
            '周医生选蓝色；沈老师选白色。还记得周\u200b医生吗？',
            '周医生说'+'我'*4000+'；沈老师说没到。我想问沈老师。',
            '甲经理说到了。'+'后来，'*60+'乙同学说没到。我问乙同学。')


if __name__ == '__main__':
    unittest.main()
