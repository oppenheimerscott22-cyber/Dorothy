"""No live installation, download, account or render job in these tests."""
from dataclasses import replace
import datetime
from hashlib import sha256
import os
from pathlib import Path
import time
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import env_tools as t
import render_policy as policy
import film
from test_env_tools import Stream


def answer(s="",code=0):
    return SimpleNamespace(returncode=code,stdout=s.encode())


class ManagerTests(TestCase):
    def setUp(self):
        self.enterContext(patch.object(t,"winget",return_value=Path(__file__)))
        self.enterContext(patch.object(t.shutil,"disk_usage",return_value=SimpleNamespace(free=10*t.GIB)))

    def test_probe_exact_localized_and_no_shell(self):
        run=Mock(return_value=answer("名称 ID 版本 可用\r\n--\n编解码工具 Gyan.FFmpeg 9.0.1   9.1\r\n"))
        self.assertEqual(t.probe("FFmpeg",run),t.Version("FFmpeg","9.0.1","9.1"))
        self.assertFalse(run.call_args.kwargs.get("shell"))
        self.assertNotIn("--accept-source-agreements",run.call_args.args[0])
        self.assertEqual(run.call_args.args[0][1:5],["list","--id","Gyan.FFmpeg","--exact"])
        run.return_value=answer("\x1b[0mMicrosoft Edge Microsoft.Edge 157.0.1.8")
        self.assertEqual(t.probe("Edge",run),t.Version("Edge","157.0.1.8"))

    def test_unknown_and_ambiguous_fail_closed(self):
        for r in (answer("FF Gyan.FFmpeg 9\nFF Gyan.FFmpeg 10"),
                  answer("FF Gyan.FFmpegExtra 9 10"),answer("FF Gyan.FFmpeg 9 --all"),
                  answer("FF Gyan.FFmpeg 9 8"),answer("FF Gyan.FFmpeg Unknown"),
                  answer(code=-1978335212),answer(code=20)):
            v=t.probe("FFmpeg",Mock(return_value=r))
            self.assertTrue(v.note)
            self.assertFalse(v.current or v.available)
        self.assertFalse(t.probe("FFmpeg",Mock(side_effect=TimeoutExpired("list",1))).current)

    def test_upgrade_expected_and_recheck(self):
        v=t.Version("FFmpeg","9.0.1","9.1")
        old=answer("FF Gyan.FFmpeg 9.0.1 9.1")
        new=answer("FF Gyan.FFmpeg 9.1")
        run=Mock(side_effect=[old,answer(),new])
        t.install_package("FFmpeg",run,operation="upgrade",expected=v)
        cmd=run.call_args_list[1].args[0]
        self.assertEqual(cmd[1],"upgrade")
        self.assertEqual(cmd[-2:],["--version","9.1"])
        self.assertNotIn("--all",cmd)
        self.assertNotIn("--force",cmd)
        run=Mock(return_value=new)
        with self.assertRaises(t.SetupError):
            t.install_package("FFmpeg",run,operation="upgrade",expected=v)
        run.assert_called_once()
        run=Mock(side_effect=[old,answer(),old])
        with self.assertRaisesRegex(t.SetupError,"重启"):
            t.install_package("FFmpeg",run,operation="upgrade",expected=v)

    def test_no_uninstall_fallback(self):
        run=Mock(side_effect=[answer("FF Gyan.FFmpeg 9"),answer(code=12)])
        with self.assertRaisesRegex(t.SetupError,"原位"):
            t.install_package("FFmpeg",run,operation="repair",expected=t.Version("FFmpeg","9"))
        self.assertEqual([c.args[0][1] for c in run.call_args_list],["list","repair"])

    def test_fresh_only_nonexisting_target(self):
        with TemporaryDirectory(prefix="位置 ") as folder:
            base=Path(folder).resolve()
            run=Mock(return_value=answer())
            t.install_package("Edge",run,base=base)
            self.assertNotIn("--location",run.call_args.args[0])
            t.install_package("FFmpeg",run,base=base)
            dest=base/"Dorothy Tools"/"FFmpeg"
            self.assertEqual(run.call_args.args[0][-2:],["--location",str(dest)])
            dest.mkdir(parents=True)
            for bad in (base,Path("relative")):
                with self.assertRaises(t.SetupError):
                    t.install_package("FFmpeg",run,base=bad)


class PolicyTests(TestCase):
    def test_clock_boundary_and_idle(self):
        p=policy.Policy(start="22:00",end="06:10",mode="idle")
        for h,m,wait in ((21,59,True),(22,0,False),(0,0,False),(6,9,False),(6,10,True)):
            at=datetime.datetime(2026,1,1,h,m).timetuple()
            self.assertEqual(bool(policy.wait_reason(p,at,lambda:600)),wait)
        self.assertTrue(policy.wait_reason(policy.Policy(mode="idle"),idle_fn=lambda:599))
        self.assertTrue(policy.wait_reason(policy.Policy(mode="idle"),idle_fn=lambda:None))
        self.assertFalse(policy.wait_reason(policy.Policy()))
        self.assertTrue(policy.wait_reason(policy.Policy(mode="pause")))

    def test_config_bounds_and_recovery(self):
        for values in ({"start":"24:00"},{"end":"04:60"},{"disk":1},{"auto":"true"},
                       {"idle":True},{"mode":"test"},{"vram":5}):
            with self.assertRaises(ValueError):
                policy.Policy(**values)
        with TemporaryDirectory() as folder:
            file=Path(folder)/"cfg"
            self.assertEqual(policy.load(file),policy.Policy())
            file.write_text('{"partial":true}')
            with self.assertRaises(ValueError):
                policy.load(file)
            policy.save(policy.Policy(mode="pause",auto=True),file)
            self.assertEqual(policy.load(file),policy.Policy(mode="pause",auto=True))
            self.assertEqual(len(list(file.parent.iterdir())),1)

    def test_paused_no_side_effect_and_check_again_at_submit(self):
        with (patch.object(policy,"load",return_value=policy.Policy(mode="pause")),
              patch.object(film,"tools") as tools,
              patch.object(film,"api",return_value={"queue_running":[],"queue_pending":[]}) as api):
            with self.assertRaisesRegex(film.Busy,"暂停"):
                film.ready(Path.cwd(),{})
            tools.assert_not_called()
            api.assert_not_called()
            with self.assertRaisesRegex(film.Busy,"暂停"):
                film.submit("test","0"*32,lambda:True)
            api.assert_called_once_with("/queue")

    def test_gate_respects_stricter_gpu(self):
        with (patch.object(policy,"load",return_value=policy.Policy(vram=12)),
              patch.object(film,"tools",return_value={}),patch.object(film,"check_models"),
              patch.object(film,"memory",return_value=(10,28)),
              patch.object(film,"api",side_effect=[{"devices":[{"type":"cuda","vram_free":9*t.GIB}]},
                                                  {"queue_running":[],"queue_pending":[]}])):
            with self.assertRaisesRegex(film.Busy,"可用显存"):
                film.ready(Path.cwd(),{})


class PanelLifecycleTests(TestCase):
    def test_scheduler_restart_opt_in_and_invalid_config(self):
        import tkinter as tk
        import env_center as center
        base=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=str(base)))
        path=policy.path()
        path.parent.mkdir()
        self.enterContext(patch.object(t,"find_models",return_value=None))
        self.enterContext(patch.object(t,"winget",return_value=Path(__file__)))
        self.enterContext(patch.object(center,"measure",return_value=({"内存":"ok"},{})))
        self.enterContext(patch.object(t,"install_package",side_effect=AssertionError))
        probe=self.enterContext(patch.object(t,"probe",side_effect=lambda s:t.Version(s,"1","2")))
        def pump(c):
            deadline=time.monotonic()+6
            while c.job and time.monotonic()<deadline:
                c.root.update()
                time.sleep(.015)
            self.assertFalse(c.job)
        for again in (False,True):
            root=tk.Tk()
            root.withdraw()
            c=center.Center(root,base,path.parent/"video-models.txt")
            try:
                c.scan()
                pump(c)
                m=c.maintenance
                if not again:
                    probe.assert_not_called()
                    m.mode.set("暂停新制片")
                    m.apply.invoke()
                    pump(c)
                    with self.assertRaises(film.Deferred):
                        film.admission()
                    m.auto_box.invoke()
                    self.assertEqual(policy.load(),policy.Policy(auto=True,mode="pause"))
                else:
                    self.assertEqual(probe.call_count,3)
                    self.assertTrue(m.auto.get())
                    self.assertEqual(m.mode.get(),"暂停新制片")
                    m.auto_box.invoke()
                    m.mode.set("资源满足时")
                    m.fields["start"].set("24:00")
                    m.apply.invoke()
                    self.assertEqual(policy.load().mode,"pause")
                    m.fields["start"].set("00:00")
                    m.apply.invoke()
                    pump(c)
                    self.assertEqual(film.admission(),policy.Policy())
            finally:
                c.close()


class RepairTests(TestCase):
    def setUp(self):
        folder=self.enterContext(TemporaryDirectory())
        self.root=Path(folder).resolve()/"models"
        self.root.mkdir()
        self.data=b"checked"
        self.w=replace(t.WEIGHTS[0],size=7,digest=sha256(self.data).hexdigest())
        self.enterContext(patch.object(t,"WEIGHTS",(self.w,)))
        self.enterContext(patch.object(t.shutil,"disk_usage",return_value=SimpleNamespace(free=10*t.GIB)))
        self.stop=Event()
        self.report=lambda _:None
        self.dst,self.part=t.locations(self.root,self.w)
        self.dst.parent.mkdir()
        self.dst.write_bytes(b"altered")
        self.issues=t.audit_models(self.root,self.report,self.stop)

    def fix(self,data=None):
        t.repair_models(self.root,self.issues,self.report,self.stop,Mock(return_value=Stream(data or self.data)))

    def test_repair_same_length_corruption_retains_original(self):
        self.assertEqual(t.repair_size(self.root,self.issues),7)
        self.fix()
        self.assertEqual(self.dst.read_bytes(),self.data)
        old,=list(self.dst.parent.glob("*.dorothy-backup-*"))
        self.assertEqual(old.read_bytes(),b"altered")
        self.assertEqual(t.audit_models(self.root,self.report,self.stop),{})

    def test_missing_file_create_only(self):
        self.dst.unlink()
        self.issues=t.audit_models(self.root,self.report,self.stop)
        self.assertEqual(self.issues,{self.w:None})
        self.fix()
        self.assertEqual(self.dst.read_bytes(),self.data)
        self.assertFalse(list(self.dst.parent.glob("*.dorothy-backup-*")))

    def test_wrong_bytes_changed_file_or_cancel_never_replace(self):
        with self.assertRaises(t.SetupError):
            self.fix(b"wrong!!")
        self.stop.set()
        with self.assertRaises(t.SetupError):
            self.fix()
        self.assertEqual(self.dst.read_bytes(),b"altered")
        self.stop.clear()
        self.dst.write_bytes(b"another update")
        with self.assertRaises(t.SetupError):
            self.fix()
        self.assertEqual(self.dst.read_bytes(),b"another update")

    def test_unsupported_volume_keeps_good_partial(self):
        with patch.object(os,"link",side_effect=OSError):
            with self.assertRaises(t.SetupError):
                self.fix()
        self.assertEqual(self.dst.read_bytes(),b"altered")
        self.assertEqual(self.part.read_bytes(),self.data)

    def test_locked_file_not_replaced(self):
        with patch.object(Path,"replace",side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.fix()
        self.assertEqual(self.dst.read_bytes(),b"altered")
        self.assertEqual(self.part.read_bytes(),self.data)
        self.assertEqual(self.dst.stat().st_nlink,1)
