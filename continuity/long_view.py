"""A per-contact, prospective check of Dorothy's own conversational judgement.

Only accepted, distinguishable desktop actions and the immediate explicit
feedback on them can enter. No mood score, text store, reinforcement target,
new sampling path, private-message goal or outbound activity. Rebuilt during
the same replay used by the growth projection, including a checkpoint restore.
"""
from collections import deque

import reflection as r


BLOCK_DAYS = 90
BLOCKS = 4
FOLLOWUP = 12
LIFETIME = 180 * r.DAY
DAILY_TEST = 3


class Reassessment:
    def __init__(self):
        self.days = deque(maxlen=BLOCK_DAYS*BLOCKS)
        self.discovery = deque(maxlen=r.FRESH)
        self.total = self.dates = 0
        self.active = None
        self.checks = []
        self.completed = self.supported = self.reversed = self.expired = 0
        self.past = deque(maxlen=8)
        self.last_at = 0.

    def _end(self, state):
        entry = self._entry()
        entry["state"] = state
        self.past.appendleft(entry)
        self.completed += int(state!="elapsed")
        self.expired += int(state=="elapsed")
        self.supported += int(state=="supported")
        self.reversed += int(state=="reversed")
        self.active = None
        self.checks.clear()
        self.discovery.clear()

    def _entry(self):
        if not self.active:
            return {}
        return dict(self.active, state="open", observed=len(self.checks), required=FOLLOWUP,
                    tested=[x[1] for x in self.checks],
                    counts=[sum(x[3]==k for x in self.checks) for k in (0,1)],
                    matched=[sum(x[3]==k and x[4]>0 for x in self.checks) for k in (0,1)])

    def observe(self, row):
        origin,receipt,at,motor,mark,parent = row
        if parent or motor not in (0,1) or mark not in (-1,1) or at < self.last_at:
            return
        day = int(at//r.DAY)
        self.last_at = at
        if not self.days or self.days[-1][0]!=day:
            self.days.append([day,0,origin,receipt])
            self.dates += 1
        bucket = self.days[-1]
        if bucket[1]>=4:
            return
        bucket[1]+=1
        bucket[3]=receipt
        self.total+=1
        if self.active and at-self.active["at"]>LIFETIME:
            self._end("elapsed")
        if self.active:
            # Exclude the discovery date entirely. Never stop a test as soon
            # as it starts to look good: score one fixed, disjoint block.
            if day == int(self.active["at"]//r.DAY) or bucket[1]>DAILY_TEST:
                return
            self.checks.append(row)
            if len(self.checks)==FOLLOWUP:
                later = r.screened(self.checks,.05)["shift"]
                state = "uncertain" if not later else (
                    "supported" if int(later<0)==self.active["motor"] else "reversed")
                self._end(state)
            return

        while self.discovery and at-self.discovery[0][2]>LIFETIME:
            self.discovery.popleft()
        self.discovery.append(row)
        if len(self.discovery)<r.MINIMUM:
            return
        # Use the same strong screen as the pooled signal. The two outcomes
        # are symmetric. A future verification cannot alter the original draw.
        if {x[3] for x in self.discovery if at-x[2]<=r.RECENCY}!={0,1}:
            return
        forecast = r.screened(list(self.discovery),.0025)["shift"]
        if forecast:
            self.active = dict(motor=int(forecast<0), at=at, samples=len(self.discovery),
                               sources=[self.discovery[0][0],receipt])
            self.discovery.clear()

    def report(self, now):
        # Reading an idle timeline never advances an experiment. Show a stale
        # test as retired immediately, even without a new message.
        pending = self._entry()
        recent = list(self.past)
        expired = self.expired
        if pending and now-pending["at"]>LIFETIME:
            pending["state"]="elapsed"
            recent.insert(0,pending)
            pending = {}
            expired+=1
        windows = [dict(days=0,count=0) for _ in range(BLOCKS)]
        today = int(now//r.DAY)
        for day,count,_,_ in self.days:
            offset = (today-day)//BLOCK_DAYS
            if 0<=offset<BLOCKS:
                windows[offset]["days"]+=1
                windows[offset]["count"]+=count
        return dict(total=self.total, days=self.dates, windows=windows, windowDays=BLOCK_DAYS,
                    active=pending, past=recent[:8], finished=self.completed,
                    supported=self.supported, reversed=self.reversed, elapsed=expired,
                    latest=[*self.days[-1][2:]] if self.days else [])


def describe(check):
    return "倾听" if check["motor"]==0 else "给出思路"


def line(item):
    if not item["total"]:
        return "还没有能逐次核对的桌面反馈。我不会把聊天次数或多久没见当成我们关系的好坏。"
    head=(f"在 {item['days']} 个记录日里，我积累了 {item['total']} 条能区分回应方式的桌面反馈。")
    if q:=item["active"]:
        return (head+f"我正在核对，先前{describe(q)}得到更多确认的情况还会不会延续。"
                f"已经有 {q['observed']} 条后续反馈，还差 {q['required']-q['observed']} 条。")
    if not item["past"]:
        return head+"我还没找到足够稳定、值得用后来的经历再核对的差别。"
    last=item["past"][0]
    result={"supported":"后来的反馈也支持这次判断。",
            "reversed":"后来的反馈方向恰好相反，我不再沿用那次结论。",
            "uncertain":"后来的反馈没有显示稳定方向，我先搁置那次判断。",
            "elapsed":"后来没有及时积累足够的反馈，这次核对已经搁置。"}[last["state"]]
    return head+f"上一次，我想核对{describe(last)}是不是仍会得到更多确认。"+result
