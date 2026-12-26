from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from contextlib import contextmanager

import douyin_source as d


def video(index, t, title="文案", subs="字幕"):
    return dict(id=str(7500000000000000000 + index), t=t, duration=20, title=title, subs=subs)


class Fake:
    def __init__(self):
        self.owner = "抖音号：TEST_01"
        self.context = self.mouse = self
        self.pages = [self]
        self.steps = []
        self.clips = iter(video(i, t) for i in range(4) for t in [0, .5, 1, 1.5, 2])
        self.open = False

    @contextmanager
    def browser(self, path, visible):
        self.steps.append(("open", visible))
        path.mkdir(exist_ok=True)
        self.open = True
        try:
            yield self
        finally:
            self.open = False

    def goto(self, url, **kw):
        self.steps.append(url)

    def evaluate(self, script):
        if script == d._OWNER:
            return self.owner
        assert script == d._VIDEO
        return next(self.clips)

    def wait_for_timeout(self, _):
        self.steps.append("wait")

    def wait_for_event(self, event, timeout):
        self.steps.append((event, timeout))

    def move(self, x, y):
        self.steps.append("move")

    def wheel(self, dx, dy):
        self.steps.append("wheel")


class Trial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.profile = Path(tmp.name).resolve() / "专号"
        self.page = Fake()
        fake = patch.object(d, "_browser", self.page.browser)
        fake.start()
        self.addCleanup(fake.stop)
        self.items = []
        d.login(self.profile)

    def watch(self, allowed=lambda: True):
        return d.watch(self.profile, "TEST_01", allowed, lambda *x: self.items.append(x))

    def test_login_and_bounded_progress(self):
        self.assertEqual(self.page.steps, [("open", True), d._SELF, ("close", 0)])
        self.assertEqual(self.watch(), 3)
        self.assertEqual(self.page.steps.count("wheel"), 2)
        self.assertEqual(self.items, [(video(i, 0)["id"], "文案", "字幕") for i in range(3)])
        self.assertFalse(self.page.open)

    def test_reject_nonempty_browser_or_unknown_directory(self):
        p = self.profile.parent / "ordinary"
        p.mkdir()
        (p / "Default").mkdir()
        for op in [lambda: d.login(p), lambda: d.watch(p, "TEST_01", lambda: True, print)]:
            with self.assertRaisesRegex(RuntimeError, d._PRIVATE):
                op()
        self.assertFalse((p / d._MARK).exists())

    def test_owner_mismatch_ambiguous_or_missing(self):
        for label in [None, False, "TEST_01", "抖音号: test_01", "抖音号: TEST_010", "抖音号：TEST_01 其他"]:
            self.page.owner = label
            with self.assertRaisesRegex(RuntimeError, d._ID):
                self.watch()
        self.assertNotIn(d._FEED, self.page.steps)
        self.assertEqual(self.items, [])

    def test_cancel_before_browser_and_during_playback(self):
        self.assertEqual(self.watch(lambda: False), 0)
        self.assertNotIn(("open", False), self.page.steps)
        self.assertEqual(self.watch(lambda: self.page.steps.count("wait") < 3), 0)
        self.assertFalse(self.page.open)
        self.assertEqual(self.items, [])

    def test_cancel_after_first(self):
        self.assertEqual(self.watch(lambda: not self.items), 1)
        self.assertNotIn("wheel", self.page.steps)

    def test_stop_on_stall_switch_seek_or_invalid_video(self):
        for seq in [
            [video(1, 0)] * 22, [False], [video(1, 0), None],
            [video(1, 0), video(2, 1)], [video(1, 0), video(1, 7)],
            [video(1, 1), video(1, .5)], [dict(video(1, 0), id="not-id")],
        ]:
            self.page.clips = iter(seq)
            with self.assertRaisesRegex(RuntimeError, d._PAUSED):
                self.watch()
            self.assertFalse(self.page.open)
            self.assertEqual(self.items, [])

    def test_skip_empty_and_distinguish_fields(self):
        self.page.clips = iter(video(i, t, title, sub) for i, (title, sub) in
                               enumerate([("", ""), ("描述", ""), ("", "对白")]) for t in [0, 1, 2])
        self.assertEqual(self.watch(), 2)
        self.assertEqual([x[1:] for x in self.items], [("描述", ""), ("", "对白")])

    def test_repeated_id_not_recorded(self):
        self.page.clips = iter([video(1, 0), video(1, 1), video(1, 2)] + [video(1, 3)] * 22)
        with self.assertRaisesRegex(RuntimeError, d._PAUSED):
            self.watch()
        self.assertEqual(len(self.items), 1)

    def test_hide_browser_errors(self):
        with patch.object(self.page, "evaluate", side_effect=ValueError("private")):
            with self.assertRaises(RuntimeError) as exc:
                self.watch()
            self.assertEqual(str(exc.exception), d._ERROR)
        self.assertFalse(self.page.open)

    @unittest.skipUnless(shutil.which("node"), "optional JS DOM fixture needs Node.js")
    def test_dom_guards(self):
        # Exercise both JS probes in a tiny local fixture (no browser or network).
        script = r"""
const owner = OWNER_JS;
const sample = VIDEO_JS;
const location = new URL("https://www.douyin.com/user/self");
const window = {}; window.top = window;
const innerHeight = 700, innerWidth = 1100;
const getComputedStyle = () => ({visibility:"visible",opacity:1});
let labelInComment = false, nodes = {};
function el(name,text=""){
    return {name,innerText:text,isConnected:true,
        getBoundingClientRect:()=>({height:600,width:600,left:5,right:605,top:5,bottom:605}),
        querySelectorAll: sel => Object.values(nodes).filter(n=>
            n.name==="video" ? sel==="video" : sel.includes(n.name)),
        contains: () => true,
        closest: sel=> labelInComment && sel.includes("comment") ? {} : null};
}
const document = el("unused");
const expect = (ok)=>{if(!ok)throw Error("invalid DOM result")};
nodes.root = el('data-e2e="user-info"');
nodes.edit = el('button',"编辑资料");
nodes.nick = el('data-e2e="nickname"',"抖音号：TEST_01");
expect(!owner());
nodes.id = el('data-e2e="user-id"',"抖音号：TEST_01");
expect(owner()==="抖音号：TEST_01");
labelInComment=true; expect(!owner()); labelInComment=false;
delete nodes.edit; expect(!owner());
location.pathname="/";
nodes={};
const root = el("feed");
root.getAttribute=()=> "7500000000000000001";
const v = el("video");
nodes.video = Object.assign(v,{readyState:4,videoWidth:500,currentSrc:"fixture",duration:30,currentTime:1});
v.closest=sel=>sel.includes("feed-item") ? root : null;
nodes.title=el('data-e2e="video-desc"',"desc");
nodes.caption=el('data-e2e="subtitle"',"sub");
expect(sample().title==="desc" && sample().subs==="sub");
v.paused=true; expect(!sample());v.paused=false;
location.pathname="/live";expect(!sample());
location.pathname="/";nodes.other=el("video");expect(!sample());
"""
        result = subprocess.run([shutil.which("node"), "-"], input=script.replace(
            "OWNER_JS", d._OWNER).replace("VIDEO_JS", d._VIDEO), encoding="utf8",
            capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
