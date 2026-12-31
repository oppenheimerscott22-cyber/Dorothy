"""Windows: exercise a locally built, isolated preview, *not* an installed app.

Run only on your own new build. Extract through the normal package guard into
a disposable directory. Do not use the host's profile, grants or shortcuts.
"""
from contextlib import closing
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import updater


def window(proc, label):
    # Only the window belonging to the process just started by this check.
    user=ctypes.WinDLL("user32",use_last_error=True)
    callback=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    user.EnumWindows.argtypes=[callback,wintypes.LPARAM]
    user.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowTextW.argtypes=[wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
    found=[]
    @callback
    def visit(hwnd,_):
        pid=wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if pid.value==proc.pid:
            title=ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd,title,len(title))
            if title.value==label:
                found.append(hwnd)
        return True
    user.EnumWindows(visit,0)
    return found[0] if len(found)==1 else None


def launch(home, env, expected=None):
    start=subprocess.STARTUPINFO()
    start.dwFlags|=subprocess.STARTF_USESHOWWINDOW
    start.wShowWindow=subprocess.SW_HIDE
    proc=subprocess.Popen([home/"Dorothy.exe","--no-focus"],cwd=home,env=env,
                          startupinfo=start,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        local=home/".dorothy-preview"/"local"
        label="Dorothy · "+(home/"version.txt").read_text("ascii").strip()+" 独立验收版"
        until=time.monotonic()+120
        while time.monotonic()<until:
            assert proc.poll() is None, "preview exited before ready"
            handle=window(proc,label)
            if handle and (local/"index.db").is_file():
                try:
                    with closing(sqlite3.connect((local/"index.db").as_uri()+"?mode=ro",uri=True,timeout=.1)) as con:
                        uid,=con.execute("select uid from current").fetchone()
                    path=local/(uid+".db")
                    if path.is_file() and path.resolve().parent==local:
                        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=.1)) as db:
                            row=db.execute("select turns from state where id=1").fetchone()
                        if row==(0,):
                            break
                except (sqlite3.Error,TypeError):
                    pass
            time.sleep(.15)
        else:
            raise TimeoutError("fresh isolated preview did not become ready")
        if expected is not None:
            assert uid==expected
        assert not (home/"local").exists() and not (home/".dorothy-updates").exists()
        assert window(proc,label)==handle
        post=ctypes.WinDLL("user32",use_last_error=True).PostMessageW
        post.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
        assert post(handle,0x0010,0,0)  # WM_CLOSE to this exact preview only
        assert proc.wait(timeout=60)==0
        return uid
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(15)


def run(archive):
    assert __debug__ and os.name=="nt" and archive.name.endswith("-preview-windows-x64.zip")
    with zipfile.ZipFile(archive) as z:
        assert z.read("Dorothy/engine/isolated.preview").startswith(b"Dorothy preview ")
        assert b"PREVIEW_ONLY = True" in z.read("Dorothy/engine/hub.py")
    with tempfile.TemporaryDirectory(prefix="Dorothy 独立验收 ") as tmp:
        root=Path(tmp).resolve()
        home=root/"Dorothy"
        with archive.open("rb") as stream:
            updater.unpack(stream,home)
        base=root/"mock-user"
        base.mkdir()
        env=dict(os.environ,LOCALAPPDATA=str(base),APPDATA=str(base),TMP=str(root),TEMP=str(root),
                 DOTNET_BUNDLE_EXTRACT_BASE_DIR=str(root/"bundle"))
        # An incomplete child must not borrow the parent's model or profile.
        partial=home/"partial"
        partial.mkdir()
        shutil.copyfile(home/"Dorothy.exe",partial/"Dorothy.exe")
        bad=root/"bad"
        r=subprocess.run([partial/"Dorothy.exe","--verify-ui",bad],cwd=partial,env=env,
                         creationflags=subprocess.CREATE_NO_WINDOW,timeout=120)
        assert r.returncode!=0 and (bad/"startup.error").is_file() and not (bad/"local").exists()
        assert not (home/"local").exists() and not (home/".dorothy-preview").exists()
        original=launch(home,env)
        # Simulate a lost auxiliary marker without touching the original ZIP.
        marker=home/"engine"/"isolated.preview"
        assert marker.resolve()==marker and marker.is_relative_to(root)
        marker.rename(marker.with_suffix(".missing"))
        launch(home,env,original)
        assert not (base/"DorothyChannelsPilot").exists()
        assert not (home/".dorothy-preview"/"DorothyChannelsPilot"/"v1"/"preferences.dpapi").exists()
        print("PASS: incomplete child stopped; no marker, isolated profile, cold restart, zero turns and no channel grant")


if __name__=="__main__":
    if not __debug__ or len(sys.argv)!=2:
        raise SystemExit("Pass a locally built preview ZIP")
    run(Path(sys.argv[1]).resolve(strict=True))
