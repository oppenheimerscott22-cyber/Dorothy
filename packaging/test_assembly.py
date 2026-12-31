"""No runtime, account, network or real package. Check the release boundary."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"continuity"))
import build_v5f as builder


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        self.folder=self.root/"staged"
        (self.folder/"engine").mkdir(parents=True)
        (self.folder/"engine"/"ipc.py").write_text("# fixture\n","utf8")
        self.out=self.root/"result"
        self.enterContext(patch.object(builder.portable,"OUT",self.out))
        self.name="Dorothy-"+builder.TAG+"-windows-x64.zip"
        self.file=self.out/self.name
        self.digest=self.out/(self.name+".sha256")

    def test_failure_does_not_publish_or_overwrite(self):
        def fail(path,preview):
            self.assertTrue(path.is_file())
            self.assertFalse(preview)
            self.assertNotEqual(path,self.file)
            if self.file.exists():
                self.assertEqual(self.file.read_bytes(),b"old")
                self.assertEqual(self.digest.read_bytes(),b"old digest")
            raise ValueError("desktop test failed")
        with patch.object(builder,"verify_archive",side_effect=fail):
            with self.assertRaisesRegex(ValueError,"desktop test failed"):
                builder.package(self.folder)
            self.assertEqual(list(self.out.iterdir()),[])
            self.file.write_bytes(b"old")
            self.digest.write_bytes(b"old digest")
            with self.assertRaisesRegex(ValueError,"desktop test failed"):
                builder.package(self.folder)
            self.assertEqual(self.file.read_bytes(),b"old")
            self.assertEqual(self.digest.read_bytes(),b"old digest")
            self.assertEqual(set(self.out.iterdir()),{self.file,self.digest})

    def test_byte_change_after_check_prevents_digest(self):
        def mutate(path,_):
            path.write_bytes(b"changed")
        with patch.object(builder,"verify_archive",side_effect=mutate), self.assertRaises(AssertionError):
            builder.package(self.folder)
        self.assertFalse(self.file.exists() or self.digest.exists())

    def test_preview_and_standard_do_not_share_artifact(self):
        with patch.object(builder,"verify_archive") as checks, contextlib.redirect_stdout(io.StringIO()):
            builder.package(self.folder)
            marker=self.folder/"engine"/"isolated.preview"
            marker.write_text("fixture","ascii")
            with self.assertRaises(AssertionError):
                builder.package(self.folder)
            builder.package(self.folder,preview=True)
        self.assertEqual([call.args[1] for call in checks.call_args_list],[False,True])
        preview=self.out/self.name.replace("-windows","-preview-windows")
        for path in (self.file,preview):
            self.assertEqual(path.with_suffix(".zip.sha256").read_text("ascii"),
                             builder.portable.sha(path)+"  "+path.name+"\n")
            with zipfile.ZipFile(path) as z:
                self.assertEqual("Dorothy/engine/isolated.preview" in z.namelist(),path==preview)

    def test_never_pack_existing_data(self):
        for label in ("local",".dorothy-updates",".dorothy-preview"):
            with self.subTest(label=label):
                item=self.folder/label
                item.mkdir()
                with self.assertRaises(AssertionError):
                    builder.package(self.folder)
                item.rmdir()
        for label in ("history.db","key.dpapi","archive.dory","local.log","program.lnk"):
            with self.subTest(label=label):
                item=self.folder/label
                item.write_bytes(b"do not publish")
                with self.assertRaises(AssertionError):
                    builder.package(self.folder)
                item.unlink()
        self.assertEqual(list(self.out.iterdir()),[])

    def test_preview_destination_must_be_new_and_separate(self):
        with patch.object(builder.shell,"wire",builder.wire_preview), patch.object(builder.portable,"assemble") as build:
            for folder in (self.folder,self.folder/"other",self.root/"missing"/"other"):
                with self.assertRaises(ValueError):
                    builder.preview(folder)
            build.assert_not_called()


if __name__=="__main__":
    unittest.main()
