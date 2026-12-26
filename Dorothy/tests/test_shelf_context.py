"""Distinct retail cues versus an anecdote; a correction is not a duplicate."""
from pathlib import Path
import re,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
import inbox as i

class Context(unittest.TestCase):
    def test_retail_evidence_is_joint(self):
        ordinary=[
          "我在小店挑了一盒彩笔，结账的时候有人送两个小朋友去车站。",
          "我昨天在店铺下单了两瓶水，店主还多送一瓶。",
          "如何识别‘直播间下单多送一件’这样的营销话术，先核对明细。",
          "今天去书店看了橱窗展览，又去对面的商场挑了顶帽子。",
          "博物馆本周五开放，观众凭票从入口处进入展厅。"
]
        for s in ordinary:self.assertEqual(i._risk(s),'',s)
        for s in [
          "家人们赶紧来直播间，拍下两件再加送一套旅行装。",
          "小店换季回馈，下单买春装即可省十五元。",
          "兄弟们尺码选好，助理刚调整价格，直接下单。"
]+[ordinary[1]+'你们也快来下单吧！',
                ordinary[2]+'家人们赶紧来小店下单，再送一盒配件。']:
            self.assertEqual(i._risk(s),'推广',s)
    def test_information_over_hesitation(self):
        plain=lambda s:re.sub(r'[\W_]+','',s)
        filler='总之就是说那个啥反正怎么说呢，一时半会儿想不起来了。'
        self.assertTrue(i._clutter(plain(filler)))
        self.assertFalse(i._clutter(plain('怎么说呢，反正总之，那个啥，周二在展厅见面。')))
    def test_short_change_needs_a_second_review(self):
        logs=[
          "本周三的河流生物观察活动定在桃花广场举行，集合后请领取水壶。",
          "本次报名上限为二十人。活动当天下午到桥边领取个人入场卡。",
          "此次采集持续六小时，期间请不要打开密封的保温箱并记录气温变化。",
          "展厅里藏品的温度应当保持在摄氏18度上下，避免出现骤变。"
]
        for s,(a,b) in zip(logs,[('桃花','紫藤'),('二十','二十五'),('六','七'),('18','19')],strict=True):
            first,other,copy=map(i._Signature,(s,s.replace(a,b),s.replace('，','，  ')))
            for x,y in [(first,other),(other,first)]:
                self.assertEqual(i._relation(x,y),'revision',s)
                self.assertNotEqual(x.facts,y.facts)
            self.assertEqual(i._relation(first,copy),'duplicate')

if __name__=='__main__':unittest.main()
