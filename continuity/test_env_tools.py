"""Tiny offline fixtures: no network, accounts, system installers or real models."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import env_tools as t


class Stream(BytesIO):
    def __init__(self, data, start=0):
        super().__init__(data[start:])
        self.status=206 if start else 200
        self.headers={"Content-Length":str(len(data)-start),
                      "Content-Range":f"bytes {start}-{len(data)-1}/{len(data)}"}

    def geturl(self):
        return "https://huggingface.co/sample"


class EnvTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()/"models"
        self.root.mkdir()
        self.raw=b"synthetic blob"
        self.w=replace(t.WEIGHTS[0],size=len(self.raw),digest=sha256(self.raw).hexdigest())
        self.enterContext(patch.object(t.shutil,"disk_usage",return_value=SimpleNamespace(free=10*t.GIB)))
        self.dst,self.part=t.locations(self.root,self.w)
        self.dst.parent.mkdir()
        self.stop=Event()

    def get(self, response):
        self.open=Mock(return_value=response)
        t.download(self.root,self.w,lambda _:None,self.stop,self.open)

    def test_catalog_matches_fixed_graph(self):
        graph=t.film.workflow("fixture","0"*32,1)
        names={v for n in graph.values() for v in n["inputs"].values()
               if isinstance(v,str) and v.endswith(".safetensors")}
        self.assertEqual(names,{w.name for w in t.WEIGHTS})
        for w in t.WEIGHTS:
            self.assertRegex(w.digest,r"^[0-9a-f]{64}$")
            self.assertTrue(t.valid_url(w.url))
        self.assertEqual(t.plan(self.root)[1],sum(w.size for w in t.WEIGHTS))

    def test_verified_download_and_no_overwrite(self):
        self.get(Stream(self.raw))
        self.assertFalse(self.part.exists())
        with self.assertRaises(t.SetupError):
            self.get(Stream(self.raw))
        self.open.assert_not_called()
        self.assertEqual(self.dst.read_bytes(),self.raw)

    def test_resume_validates_remaining_length_and_hash(self):
        self.part.write_bytes(self.raw[:5])
        with patch.object(t,"WEIGHTS",(self.w,)):
            self.assertEqual(t.plan(self.root)[1],len(self.raw)-5)
        self.get(Stream(self.raw,5))
        self.assertEqual(self.open.call_args.args[0].get_header("Range"),"bytes=5-")
        self.assertEqual(self.dst.read_bytes(),self.raw)

    def test_ignored_range_does_not_append(self):
        self.part.write_bytes(self.raw[:4])
        with self.assertRaises(t.SetupError):
            self.get(Stream(self.raw))
        self.assertEqual(self.part.read_bytes(),self.raw[:4])

    def test_corrupt_and_partial_are_not_installed(self):
        with self.assertRaises(t.SetupError):
            self.get(Stream(b"x"*len(self.raw)))
        self.assertFalse(self.dst.exists())
        self.assertFalse(self.part.exists())
        with self.assertRaises(t.SetupError):
            self.get(Stream(self.raw[:4]))
        self.assertFalse(self.dst.exists())

    def test_cancel_and_low_space_prevent_network(self):
        self.stop.set()
        with self.assertRaises(t.SetupError):
            self.get(Stream(self.raw))
        self.open.assert_not_called()
        self.stop.clear()
        t.shutil.disk_usage.return_value.free=0
        with self.assertRaises(t.SetupError):
            self.get(Stream(self.raw))
        self.open.assert_not_called()

    def test_wrong_root_and_conflicts(self):
        with self.assertRaises(t.SetupError):
            t.plan(self.root.parent)
        self.dst.write_bytes(self.raw)
        with self.assertRaises(t.SetupError):
            t.plan(self.root)
        self.assertEqual(self.dst.read_bytes(),self.raw)

    def test_install_uses_fixed_id_no_shell(self):
        run=Mock(return_value=SimpleNamespace(returncode=0))
        with patch.object(t,"winget",return_value=Path(__file__)):
            for name,ident in t.PACKAGES.items():
                t.install_package(name,run)
                args,=run.call_args.args
                self.assertIn(ident,args)
                self.assertIn("--exact",args)
                self.assertIn("--no-upgrade",args)
                self.assertFalse(run.call_args.kwargs.get("shell"))
            with self.assertRaises(t.SetupError):
                t.install_package("unlisted",run)
            run.return_value.returncode=1
            with self.assertRaises(t.SetupError):
                t.install_package("FFmpeg",run)

    def test_untrusted_redirects(self):
        for url in ["http://huggingface.co/x","https://huggingface.co.example.net/",
                    "https://127.0.0.1/x","https://user@huggingface.co"]:
            self.assertFalse(t.valid_url(url))
