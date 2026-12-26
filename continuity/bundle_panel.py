"""Windows release helper: add only the panel dependencies to a clean build."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


_CACHE = Path(__file__).resolve().parents[1] / ".portable-cache" / "panel-wheels"
_WHEELS = {
    "greenlet-3.5.6-cp314-cp314-win_amd64.whl":
        "f8f0bd690e1a41294ac87905e8121c81a3761ec2583c768f13467428606c8c7a",
    "playwright-1.66.1-py3-none-win_amd64.whl":
        "da81808829484d9986f571d8cf85781d12e9d747e44a77c2bc2abd5ae13e31db",
}
_TK = ("__init__", "__main__", "colorchooser", "commondialog", "constants",
       "dialog", "dnd", "filedialog", "font", "messagebox", "scrolledtext",
       "simpledialog", "ttk")


def _require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def _wheel(filename, digest, packages):
    name, version = filename.split("-")[:2]
    wheel = _CACHE / filename
    if not wheel.exists():
        subprocess.run([sys.executable, "-I", "-B", "-m", "pip", "--isolated", "download",
                        "--only-binary=:all:", "--no-deps", "--no-cache-dir",
                        "--index-url", "https://pypi.org/simple", "-d", str(_CACHE),
                        f"{name}=={version}"], check=True, timeout=600)
    with wheel.open("rb") as file:
        _require(hashlib.file_digest(file, "sha256").hexdigest() == digest, "wheel checksum: " + filename)
        file.seek(0)
        with zipfile.ZipFile(file) as archive:
            for info in archive.infolist():
                path = info.filename
                if info.is_dir() or path.startswith(("greenlet/tests/", "greenlet-3.5.6.data/headers/")):
                    continue
                parts = path.split("/")
                _require(info.orig_filename == path and parts[0] in (name, f"{name}-{version}.dist-info")
                         and len(parts) > 1 and all(p and p not in (".", "..") and "\\" not in p
                                                    and not os.path.isreserved(p) for p in parts),
                         "unexpected wheel member")
                target = packages.joinpath(*parts)
                _require(target.resolve() == target, "unexpected destination")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)


def install(folder: Path):
    """Requires the matching full CPython build; never copy installed site-packages."""
    _require(os.name == "nt" and sys.maxsize > 2**32 and sys.version_info[:3] == (3, 14, 7),
             "panel build needs Windows x64 CPython 3.14.7 with Tcl/Tk 9")
    root = folder.resolve()
    rt, notices = root / "runtime", root / "notices"
    packages = rt / "packages"
    _require((rt / "python314.dll").is_file() and (rt / "libtommath.dll").is_file()
             and not (root / "local").exists(), "expected a fresh portable build")
    for path in (rt, notices, packages):
        _require(path.resolve() == path, "unexpected runtime destination")
        path.mkdir(exist_ok=True)
    base = Path(sys.base_prefix).resolve()
    tk = packages / "tkinter"
    tk.mkdir()
    for module in _TK:
        name = module + ".py"
        src = base / "Lib" / "tkinter" / name
        _require(src.resolve() == src, "unexpected tkinter source")
        shutil.copyfile(src, tk / name)
    # libtommath.dll is already in the embedded runtime. zlib1.dll is not.
    for name in ("_tkinter.pyd", "tcl90.dll", "tcl9tk90.dll", "zlib1.dll"):
        src = base / "DLLs" / name
        _require(src.resolve() == src and not (rt / name).exists(), "unexpected Tcl/Tk component")
        shutil.copyfile(src, rt / name)
    for lib, dll in (("tcl", "tcl90.dll"), ("tk", "tcl9tk90.dll")):
        with zipfile.ZipFile(rt / dll) as archive:
            (notices / (lib + "-license.terms")).write_bytes(archive.read(lib + "_library/license.terms"))
    _CACHE.mkdir(parents=True, exist_ok=True)
    for filename, digest in _WHEELS.items():
        _wheel(filename, digest, packages)
    # Keep the full wheel licenses and bundled driver notices in their original
    # locations. Include the common zlib license for CPython's app-local DLL too.
    node = (packages / "playwright" / "driver" / "LICENSE").read_text("utf-8")
    start = node.index("Copyright (C) 1995-", node.index("- zlib, located at deps/zlib"))
    stop = node.index('"""', start)
    (notices / "zlib-license.txt").write_text("zlib1.dll (Tcl dependency)\n" + node[start:stop].strip() + "\n",
                                                encoding="utf-8")
    print("Panel runtime: Tcl/Tk 9, Playwright and greenlet", flush=True)
