"""No browser or account access; simulated adapter responses and optional Node DOM fixture."""

from contextlib import contextmanager
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import douyin_actions as da


VID = "7500000000000000000"


class Actions(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.answers = dict(public="/user/author", prepare="off", check="off",
                            submit="attempted", receipt="on")
        self.account = "owner"
        self.permitted = True
        self.mouse = []
        self.context = SimpleNamespace(pages=[self], browser=self)
        self.other = SimpleNamespace(
            context=SimpleNamespace(pages=[True]), goto=self.goto, wait_for_timeout=lambda _: None,
            evaluate=lambda _, args: self.answers["public"])
        for name, fake in [("_profile", lambda p, create: p), ("_browser", self.browser)]:
            p = patch.object(da.source, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def goto(self, url, **options):
        self.events.append(url)

    @contextmanager
    def browser(self, profile, visible):
        self.events.append("open")
        yield self

    def new_context(self, **options):
        return SimpleNamespace(new_page=lambda: self.other, close=lambda: self.events.append("closed"))

    def wait_for_timeout(self, _):
        pass

    def evaluate(self, code, args=None):
        if code == da.source._OWNER:
            return "抖音号：" + self.account
        self.assertEqual(code, da._PROBE)
        self.assertEqual(args["expected"], "/user/author")
        self.assertEqual(args["vid"], VID)
        phase = args["phase"]
        self.events.append(phase)
        result = self.answers[phase]
        if isinstance(result, Exception):
            raise result
        return result

    def locator(self, selector):
        self.assertEqual(selector, da._FIELD)
        return SimpleNamespace(fill=lambda text, **kw: self.events.append("fill:" + text))

    def run_once(self, action="like", text="", allowed=None, video_id=VID):
        return da.perform(Path("fake"), "owner", action, video_id, text,
                          allowed or (lambda: self.permitted))

    def test_public_and_owner_checks(self):
        self.account = "owner2"
        with self.assertRaises(ValueError):
            self.run_once()
        self.assertNotIn("prepare", self.events)
        self.account = "owner"
        self.answers["public"] = False
        with self.assertRaises(ValueError):
            self.run_once()
        self.assertNotIn("submit", self.events)

    def test_known_state_no_reverse(self):
        for phase in ("prepare", "submit"):
            for action in ("follow", "like"):
                self.answers["prepare"] = self.answers["submit"] = "off"
                self.answers[phase] = "on"
                self.assertEqual(self.run_once(action), "already")
        self.assertNotIn("receipt", self.events)

    def test_verified_after_reload(self):
        for action in ("follow", "like"):
            self.events.clear()
            self.assertEqual(self.run_once(action), "confirmed")
            self.assertEqual(self.events.count("submit"), 1)
            self.assertEqual(self.events.count("receipt"), 2)
            self.assertEqual(self.events.count("https://www.douyin.com/video/" + VID), 3)

    def test_only_one_comment(self):
        self.assertEqual(self.run_once("comment", "这棵树好高。"), "confirmed")
        self.assertEqual(self.events.count("fill:这棵树好高。"), 1)
        self.assertEqual(self.events.count("submit"), 1)
        self.assertEqual(self.events.count("receipt"), 1)

    def test_permission_cancelled_immediately_before_action(self):
        with self.assertRaises(ValueError):
            self.run_once("comment", "测试", allowed=lambda: "check" not in self.events)
        self.assertNotIn("submit", self.events)

    def test_no_retry_without_evidence(self):
        for phase, result in [("submit", Exception("secret")), ("receipt", False),
                              ("receipt", "pending"), ("receipt", Exception("secret"))]:
            self.answers.update(submit="attempted", receipt="on")
            self.answers[phase] = result
            self.events.clear()
            with self.assertRaises(da.Uncertain) as exc:
                self.run_once("comment", "测试")
            self.assertEqual(str(exc.exception), da._UNCERTAIN)
            self.assertEqual(self.events.count("submit"), 1)

    def test_refuse_before_submission(self):
        for phase in ["prepare", "check"]:
            self.answers[phase] = False
            with self.assertRaises(ValueError):
                self.run_once()
            self.answers[phase] = "off"
        self.assertNotIn("submit", self.events)

    def test_bad_parameters_do_not_open_browser(self):
        for action, text in [("comment", ""), ("comment", "换\n行"), ("like", "x"),
                             ("follow", "x"), ("share", "")]:
            with self.assertRaises(ValueError):
                self.run_once(action, text)
        with self.assertRaises(ValueError):
            self.run_once(video_id="../foo")
        self.assertEqual(self.events, [])

    @unittest.skipUnless(shutil.which("node"), "optional JS DOM test requires Node")
    def test_atomic_dom_checks(self):
        js = r"""
const probe = PROBE_JS;
const vid="7500000000000000000";
const location = new URL("https://www.douyin.com/video/"+vid);
const window = {}; window.top=window;
const innerHeight=700, innerWidth=1100;
const getComputedStyle=()=>({visibility:'visible',opacity:1});
function el(name,text='',children=[]) {
    return {name,innerText:text,children,isConnected:true,
        getBoundingClientRect:()=>({height:200,width:300,left:5,right:305,top:5,bottom:205}),
        querySelectorAll(sel) {
            return this.children.flatMap(n=>[...(sel.split(',').includes(n.name)?[n]:[]),...n.querySelectorAll(sel)]);
        },
        contains(n){return this===n || this.children.some(x=>x.contains(n))},
        closest:()=>null,getAttribute:()=>null,matches:()=>false};
}
let count=0;
const button=el('[data-e2e="video-like"]','点赞');
button.matches=s=>s.startsWith('button');
button.click=()=>count++;
const actions=el('[data-e2e="video-actions"]','',[button]);
const link=el('a[href*="/user/"]');
link.href="https://www.douyin.com/user/author";
const author=el('[data-e2e="video-author"]','',[link]);
const video=el('video');
Object.assign(video,{videoWidth:500,duration:30,currentSrc:'fixture',readyState:4});
const detail=el('[data-e2e="video-detail"]','',[actions,author,video]);
detail.getAttribute=()=>vid;
const document=el('doc','',[detail]);document.elementFromPoint=()=>button;
const submit=()=>probe({vid,action:'like',phase:'submit',expected:'/user/author'});
const assert=v=>{if(!v)throw Error("DOM test")};
assert(submit()==='attempted' && count===1);
button.innerText="取消点赞"; assert(submit()==='on' && count===1);
button.innerText="点赞";
actions.children.push(button); assert(!submit()); actions.children.pop();
document.children.push(el('[role=dialog]')); assert(!submit());document.children.pop();
link.href="https://www.douyin.com/user/other";assert(!submit());
link.href="https://www.douyin.com/user/author";
location.pathname="/video/7500000000000000001";assert(!submit());
assert(count===1);
"""
        result = subprocess.run([shutil.which("node"), "-"], input=js.replace("PROBE_JS", da._PROBE),
                                capture_output=True, encoding="utf8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
