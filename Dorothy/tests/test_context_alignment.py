"""The available action and the text renderer must interpret context identically."""
import sys
import unittest
import sqlite3
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine'))
from dialogue import _STOP, _company, plan
from episodes import norm
from skills import intent
from turn_shape import Choice, _wording_key


class ContextDecision(unittest.TestCase):
    def test_shared_quotes_do_not_seed_cadence(self):
        db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        for serial in range(64):
            shapes=set()
            for passage in ('一张车票','这个清晨','我很开心','我很紧张'):
                pool=[f'「{passage}」。我听着。',f'「{passage}」。你想继续说吗？']
                choice=Choice(db,0,None,serial)
                line=choice.choose(pool[0],pool)
                self.assertIn(line,pool)
                self.assertEqual(set(choice.offered),set(pool))
                self.assertEqual(choice.initial(line),line)
                self.assertIsNotNone(choice.committed(line))
                shapes.add(line.replace(passage,'原话'))
            self.assertEqual(len(shapes),1)
        contrast=('「周四」以后呢？','「周五」之前。')
        self.assertEqual(_wording_key(contrast),contrast)

    def test_only_hesitation_is_not_a_later_request(self):
        for raw in ('我不知道怎么办，先别说话。','我想不出该怎么安排，先陪我一会儿。',
                    '我不知道该怎么解决，听我说就好。'):
            with self.subTest(text=raw):
                self.assertEqual(plan(None,raw),(0,True))
                self.assertTrue(_company(norm(raw),intent(raw)))
        for raw in ('请你帮我整理一下计划，陪我一会儿。','陪我一会儿，现在帮我分析一下怎么办。',
                    '我不知道怎么办，帮我想个办法，先陪我一会儿。'):
            with self.subTest(text=raw):
                self.assertEqual(intent(raw).mode,1)
                self.assertFalse(_company(norm(raw),intent(raw)))

    def test_not_necessarily_a_change_of_subject(self):
        for s in ('别提建议','不要提问','别提醒我','不要再提意见'):
            self.assertIsNone(_STOP.search(s))
        for s in ('别提刚才的事','不要再提这件事','先换个话题'):
            self.assertIsNotNone(_STOP.search(s))


if __name__=='__main__':
    unittest.main()
