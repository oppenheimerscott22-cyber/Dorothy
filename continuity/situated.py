"""2.3/2.4: conditional evidence, not a second policy or a second transcript.

Search for one unambiguous *partition* using the visible words only. Look
at motor IDs and verified feedback only after selecting the partition.
A confirmed private reply cannot turn into a goal or a public action.
"""
from collections import deque
import math
import re

import atlas
import reflection as r
from consolidation import MIX

HEX = re.compile(r"[a-f0-9]{64}")
MAX_AGE, RECENCY = r.MAX_AGE, r.RECENCY
MIN_COMMON_DAYS = 3
CUE = re.compile(r"[\u3400-\u9fff]{3}|[a-z]{5,24}")
EXTRAS = {"sleep24", "scene24", "link24", "feedback24"}


def _digest(value):
    return type(value) is str and HEX.fullmatch(value) is not None


def _number(x, lo, hi):
    return type(x) in (float, int) and lo <= x <= hi and math.isfinite(x)


def valid_extras(m, text):
    """Validate optional metadata on import and replay. Old receipts have none."""
    keys = EXTRAS.intersection(m)
    if not keys:
        return True
    private = m.get("channel") is not None
    if "link24" in m:
        if (m.get("channel") not in ("qq", "dy") or not _digest(m["link24"])
                or not _digest(m.get("channelProof")) or not _number(m.get("receivedAt"), 0., 2**48)):
            return False
    if "feedback24" in m:
        return (keys == {"link24","feedback24"} and m["feedback24"] is True
                and m.get("obligation") is False and m.get("creditKind") == "same"
                and m.get("v2") == {"skip":True} and "v22" not in m and bool(r.live_explicit(text)))
    if (type(m.get("v2")) is not dict or "h" not in m["v2"]
            or type(m.get("v22")) is not dict or "net" not in m["v22"]):
        return False
    if "sleep24" in m:
        s = m["sleep24"]
        if not (type(s) is dict and set(s) == {"reference","weight"}
                and type(s["reference"]) is list and len(s["reference"]) == 2
                and all(_number(v,-.2,.2) for v in s["reference"])
                and type(s["weight"]) is float and s["weight"] == MIX):
            return False
    if "scene24" in m:
        c = m["scene24"]
        if not (type(c) is dict and set(c) == {"inside","outside","days","recent","linked"}
                and all(type(c[k]) is int and r.MINIMUM <= c[k] <= r.FRESH for k in ("inside","outside"))
                and type(c["days"]) is int and MIN_COMMON_DAYS <= c["days"] <= min(c["inside"],c["outside"])
                and type(c["recent"]) is bool and type(c["linked"]) is int
                and 0 <= c["linked"] <= c["inside"]+c["outside"]
                and (not private or "link24" in m)):
            return False
    return True


def _supported(rows):
    return r.screened(rows,.05)["shift"]


def _clock_only(rows, stamp):
    """Abstain if recurrent time slots alone exactly explain the feedback.

    Hour of day comes from the settled response in UTC. Each slot needs
    at least three distinct dates. This narrow veto does not identify a
    causal relationship or remove arbitrary unobserved confounders.
    """
    cells = {}
    for row in rows:
        t,_ = stamp(row)
        day,hour = divmod(int(t//3600),24)
        days,sign = cells.setdefault(hour,(set(),row[4]))
        if sign != row[4]:
            return False
        days.add(day)
    return len(cells)>1 and all(len(days)>=3 for days,_ in cells.values())


def _compare(inside, outside, now, anchors):
    shared = {int(x[2]//r.DAY) for x in inside} & {int(x[2]//r.DAY) for x in outside}
    if (len(shared) < MIN_COMMON_DAYS or any(
            {x[3] for x in sample if 0 <= now-x[2] <= RECENCY} != {0,1}
            for sample in (inside,outside))):
        return 0.,0
    # A morning/evening split, or one channel per subject, can masquerade
    # as a topic preference. Require comparable situations on several days.
    # Use delivery times of the original responses, not feedback delay.
    def stamp(row):
        return anchors[row[0]] if anchors is not None else (row[2],None)
    overlap = ({},{})
    for left in inside:
        t,route = stamp(left)
        day = int(t//r.DAY)
        motor = left[3]
        if day not in shared:
            continue
        for right in outside:
            u,other = stamp(right)
            if motor == right[3] and route == other and int(u//r.DAY)==day and abs(t-u) <= 3*3600:
                # At most one pair per day and motor. Resolve ties by time
                # and event id BEFORE comparing outcomes, never by sign.
                match = (abs(t-u), min(left[0],right[0]), max(left[0],right[0]))
                if day not in overlap[motor] or match < overlap[motor][day][0]:
                    overlap[motor][day] = (match, left[4]-right[4])
    common = overlap[0].keys() | overlap[1].keys()
    if len(common) < MIN_COMMON_DAYS or min(map(len,overlap)) < 2:
        return 0.,0
    a = _supported(inside)
    if not a or a*_supported(outside) >= 0:
        return 0.,0
    if _clock_only(inside+outside,stamp):
        return 0.,0
    # Reject aggregate reversals caused entirely by channel/time allocation
    # (Simpson's paradox). Matched evidence must support BOTH directions.
    for expected, matches in zip((a,-a),overlap):
        if expected * sum(diff for _,diff in matches.values()) <= 0:
            return 0.,0
    return a,len(common)


def contrast(rows, group, now, linked_ids, *, anchors=None):
    """Paired contrasts must coexist in time and survive separate halves.

    The smaller trailing window lets a reversal win before a long window
    completely fills up. It gets no boost from the earlier window.
    """
    a,b = [],[]
    for row in rows:
        (a if row[0] in group else b).append(row)
    if min(len(a),len(b)) < r.MINIMUM:
        return None
    a,b = a[-r.FRESH:],b[-r.FRESH:]
    long,days = _compare(a,b,now,anchors)
    recent = False
    if max(len(a),len(b)) > r.MINIMUM:
        short,n = _compare(a[-r.MINIMUM:],b[-r.MINIMUM:],now,anchors)
        if short and long*short < 0:
            return None
        if short and not long:
            a,b = a[-r.MINIMUM:],b[-r.MINIMUM:]
            long,days,recent = short,n,True
    if not long:
        return None
    details = dict(inside=len(a), outside=len(b), days=days, recent=recent,
                   linked=sum(row[0] in linked_ids for row in a+b))
    return long,details


def _eligible(marks,now):
    # Share the desktop daily budget across all opted-in incoming routes;
    # do not multiply learning by sending the same statement everywhere.
    quota = {}
    rows = []
    for row in marks:
        _,_,t,action,_,parent = row
        if parent or action not in (0,1) or not 0 <= now-t <= MAX_AGE:
            continue
        day = int(t//r.DAY)
        if quota.get(day,0) >= 4:
            continue
        quota[day] = quota.get(day,0)+1
        rows.append(row)
    return rows


class Context:
    """One projection per individual/contact. Only rebuilt from visible turns."""
    def __init__(self):
        self.private = deque(maxlen=r.MAX_MARKS)
        self.pending = None
        self.recent = deque(maxlen=64)

    def action(self, i, at, m):
        # The caller already checked eligibility, provenance and de-duplication.
        if "link24" in m:
            start = m.get("inputAt",at)
            if (_number(start,0.,at) and 0 <= m["receivedAt"] <= start and start-m["receivedAt"] <= 300
                    and not m["v22"].get("goal")):
                self.pending = (i,at,m["chosen"],m["channel"],m["link24"])
        self.recent.append((i,m.get("scene24"),m.get("sleep24",{}).get("weight",0.)))

    def feedback(self, i, at, text, m, index):
        # No blind retroactive classification. Only an opted-in, displayed
        # acknowledgement immediately following the same verified private route.
        left,self.pending = self.pending,None
        if not left or left[0]+1 != i or not index.valid(left[0]) or not index.valid(i):
            return
        start = m.get("inputAt",at)
        ts = m["receivedAt"]
        if (left[3:] != (m["channel"],m["link24"]) or
                not _number(start,0.,at) or not left[1] < ts <= start <= left[1]+r.FEEDBACK_GAP
                or start-ts > 300 or index.nodes[i].channel != left[3]
                or index.nodes[left[0]].channel != left[3]):
            return
        self.private.append((left[0],i,at,left[2],r.explicit(text),0))

    def rows(self, mirror, now, idx=None):
        ordered = sorted([*mirror.marks,*self.private],key=lambda x:x[1])
        if idx is not None:
            ordered = [row for row in ordered if idx.valid(row[0]) and idx.valid(row[1])
                       and idx.nodes[row[0]].plain_topic]
        return _eligible(ordered[-r.MAX_MARKS:],now)

    def select(self, mirror, idx, text, now):
        if (len(self.private)+len(mirror.marks) < 2*r.MINIMUM or not r.plain_topic(text)
                or atlas.unsafe(text) or atlas.directive(text)
                or atlas.fact(text) or atlas.RECALL.fullmatch(text)):
            return None
        rows = self.rows(mirror,now,idx)
        if len(rows) < 2*r.MINIMUM:
            return None
        seen = {term:set() for term in atlas.features(text)
                if CUE.fullmatch(term) and len(set(term))>=2 and not r._COMMON.search(term)}
        if not seen:
            return None
        linked = {x[0] for x in self.private}
        anchors = {}
        for src,mark,*_ in rows:
            if not idx.valid(src) or not idx.valid(mark):
                return None
            node = idx.nodes[src]
            anchors[src] = (node.at,node.channel)
            if (node.channel is not None) != (src in linked) or idx.nodes[mark].channel != node.channel:
                return None
            for term in node.terms.intersection(seen):
                seen[term].add(src)
        # Overlapping trigrams giving the same candidate count only once.
        # Ambiguity is decided before inspecting confirmation directions.
        candidates = {frozenset(v) for v in seen.values()
                      if r.MINIMUM <= len(v) <= len(rows)-r.MINIMUM}
        if len(candidates)!=1:
            return None
        return contrast(rows, candidates.pop(), now, linked, anchors=anchors)

    def report(self, mirror, now, idx=None):
        rows = self.rows(mirror,now,idx)
        uses = [(i,c) for i,c,_ in self.recent if c]
        return dict(window=len(rows), required=2*r.MINIMUM, private=len(self.private),
                    compared=len(self.recent), matches=len(uses),
                    shared=sum(c["linked"]>0 for i,c in uses),
                    sleepUses=sum(bool(w) for _,_,w in self.recent),
                    latest=dict(id=uses[-1][0],**uses[-1][1]) if uses else {})
