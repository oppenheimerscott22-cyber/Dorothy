"""Synthetic boundaries and final-reference repairs; no profile or model."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'engine' if HERE.name == 'tests' else HERE))
try:
    from binding import bind, focus
finally:
    sys.path.pop(0)


class BindingEdgeTests(unittest.TestCase):
    def test_neither_outside_initiative_nor_a_fragment_is_a_personal_experience(self):
        prefix='小齐答应借我白板；小郑答应借我胶带。'
        for start in ('叔叔要','值班员建议先','下周手工组提议再','本周六赵同学决定','组委会要求先去'):
            self.declined(prefix+start+'联系小齐。')
        self.accepted(prefix+'下周我想联系小齐。','小齐','答应借我白板','答应借我胶带')
        self.accepted(prefix+'我写错了，不是小齐，我要找的是小郑。','小郑','答应借我胶带','答应借我白板')
        self.declined('宋阳一开始说拿来车票。丁蓝一开始说拿来门票。我想问宋阳。')
        self.accepted('甲答应替我买胶带；乙答应替我买信纸。再请乙。','乙','答应替我买信纸','答应替我买胶带')

    def accepted(self,text,name,first,second):
        self.assertEqual(bind(text),(first,second),text)
        self.assertEqual(focus(text),(name,first),text)

    def declined(self,*texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertIsNone(bind(text))
                self.assertIsNone(focus(text))

    def test_prefaces_are_not_speakers_and_repairs_do_not_leak(self):
        # Same two complete events regardless of the chosen actor,
        # placement, lettering or whether a withdrawn request precedes it.
        pairs = (('苏以安','乔清'), ('谢奕','余帆和'), ('宁宁','昭昭'),
                 ('小余','阿月'), ('易师傅','傅老师'), ('庄同学','徐医生'),
                 ('方经理','林学姐'), ('Milo','海晴'), ('T','N'), ('左航','Rhea'))
        queries = (
            '散会后我想联系{who}。','今晚我准备再问{who}。',
            '这周我想请教{who}本人。','周一下午，我想找{who}。',
            '午饭后，我想给{who}打电话。','下周五我想向{who}请教。',
            '刚才我准备和{who}谈谈。','月底你打算去见{who}吗？',
            '我想请教的是：{who}。','周末，我想问{other}，不对，是{who}。',
            '我想联系{other}，不是，我想联系{who}。',
            '上回我说的是{other}。更正为{who}。',
            '我办完事要找的不是{other}，而是{who}。',
            '我想约的不是{other}而是{who}。',
            '这次我想问{who}，不是问{other}。',
            '下回我不找{other}，改找{who}。',
            '不对，今晚我想再问{who}。','不是，我想约{who}。',
            '我想问{other}，我说错了，我其实想约{who}。',
            '我想问{other}，等等，还是问{who}。')
        for x,y in pairs:
            for a,c in ((x,y),(y,x)):
                for left,right in (('拿了黄笔','拿了蓝袋'),('拿了蓝袋','拿了黄笔')):
                    prefix = a+left+'；'+c+right+'。'
                    for target,old,chosen,other in ((a,c,left,right),(c,a,right,left)):
                        for tail in queries:
                            text = prefix+tail.format(who=target,other=old)
                            with self.subTest(text=text):
                                self.accepted(text,target,chosen,other)

    def test_independent_labels_can_delimit_unrelated_predicates(self):
        tail = '下课后我决定去找许方。'
        for style in ('：',' —— ',' | ',' '):
            self.accepted(f'宁杉{style}摆了两把椅子；许方{style}拿着纸袋。'+tail,
                          '许方','拿着纸袋','摆了两把椅子')
        self.accepted('先说宁杉：摆了两把椅子；再说许方：拿着纸袋。'+tail,
                      '许方','拿着纸袋','摆了两把椅子')
        self.accepted('1、宁杉——摆了两把椅子；2、许方——拿着纸袋。'+tail,
                      '许方','拿着纸袋','摆了两把椅子')
        self.declined('宁杉摆了两把椅子；许方拿着纸袋。'+tail,
                      '宁杉：摆了两把椅子；许方：拿着纸袋。我决定找邓新。',
                      '星期二：摆了两把椅子；星期五：拿着纸袋。我决定问星期二。',
                      '操场：摆了两把椅子；书店：拿着纸袋。我想请教书店。')

    def test_corrections_inside_the_event_are_preserved(self):
        x = '答应送来白纸，后来没来，不对，她来了'
        y = '答应送来蓝笔，后来没来'
        self.accepted(f'郑老师{x}；林师傅{y}。我要约林师傅，不是，我要约郑老师。',
                      '郑老师',x,y)
        text = '任医生说“我不是迟到，而是没去”；迟同学说“我准时到了”。下回我想找迟同学，不对，还是找任医生。'
        self.accepted(text,'任医生','说“我不是迟到,而是没去”','说“我准时到了”')
        self.declined('郑老师拿了白纸；林师傅拿了蓝笔，不对。我要联系林师傅。',
                      '郑老师拿了白纸；林师傅拿了蓝笔。这次要请教的不是林师傅。')

    def test_unnamed_scope_and_joint_predicates_stay_ambiguous(self):
        self.declined(
            '冯雨按时到了，安和挑好了纸。我想去见冯雨。',
            '余晴拿了盒子，江明和简远拿了袋子。午后我想问余晴。',
            '沈辉读了这本书，唐颖读了那本书。何夏又读了另一本。现在我想问唐颖。',
            '姚同学与洪老师参加了活动，游医生一个人过去。我想请教姚同学。',
            '周五下午去了食堂，周日早上去了车站。我想联系周五下午。')

    def test_a_second_speaker_or_unresolved_choice_is_not_a_correction(self):
        for a,c in (('柳澄','章远'),('阿和','小杭'),('戴师傅','宋同学'),('Lori','Ari')):
            prefix = f'{a}拿了粉笔；{c}拿了画架。'
            for tail in (
                '他下午想约{a}。','今晚她想约{a}。','我朋友想联系{a}。',
                '周末我姐姐准备找{a}。','有人说我想约{a}。',
                '我听谁说我想约{a}？','前几天尹珂说自己想约{a}。',
                '我说她想找{a}。','她说：“我想约{c}，不是，是{a}。”',
                '我想约{c}，不对，班主任想问{a}。','我想问{c}，不对，我也想问{a}。',
                '我想约{c}，还是约{a}？','我想找{a}，不是找{a}。',
                '不是{a}，不是{c}。','我先问了{c}，后来又问了{a}。',
                '我本来想约沈童，不对，我想找{a}。','我想找{c}，不对，是{a}的弟弟。',
                '我想找{c}，不对，我再问{a}还是{c}？','我想约{c}，不对，我想问{a}和{c}。',
                '明天我想约{c}，不对，我想问{a}，不，我还是问{c}。',
                '{a}又去买书了。','{a}今天要去咖啡馆。'):
                self.declined(prefix+tail.format(a=a,c=c))


if __name__ == '__main__':
    unittest.main()
