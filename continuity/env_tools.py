"""Optional components. No installers or outgoing network in the inventory path."""
from dataclasses import dataclass
import ctypes
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

import film

GIB = 2**30
RESERVE = 2*GIB
PACKAGES = {"Edge": "Microsoft.Edge", "FFmpeg": "Gyan.FFmpeg",
            "ComfyUI": "Comfy.ComfyUI-Desktop"}
CORE_SHA = "7d367c579132aaaa3697384b0767d0a80dc9997e8e67025e51431bfb186c42de"
BASE = "https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/7361244d1a5a44bb6d1b3e72b9b2fe3d7bba968e/"
TURBO = "https://huggingface.co/lightx2v/Minimax-h3-Turbo/resolve/ff0edf44b7a96e1b1b4a0c84287dfe9f6a7d133e/"


@dataclass(frozen=True)
class Weight:
    folder: str
    name: str
    size: int
    digest: str

    @property
    def url(self):
        return (TURBO if self.folder=="loras" else BASE+self.folder+"/")+self.name


WEIGHTS = (
    Weight("loras","minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors",2115772012,
           "2d8e2235c2f24c44507ab762f7b48e6f80dcd6cca3d304b9eb80212be2d93fd2"),
    Weight("diffusion_models","minimax_h3_fl2va_pruned_int8_convrot.safetensors",20970379616,
           "e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a"),
    Weight("text_encoders","qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",15687142551,
           "35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6"),
    Weight("vae","minimax_h3_video_vae_fp16.safetensors",5207808496,
           "7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522"),
)


class SetupError(ValueError):
    pass


def require(test, reason):
    if not test:
        raise SetupError(reason)


def winget():
    return Path(os.environ["LOCALAPPDATA"])/"Microsoft/WindowsApps/winget.exe"


@dataclass(frozen=True)
class Version:
    name: str
    current: str=""
    available: str=""
    note: str=""

    def label(self):
        if self.note:
            return self.note
        return self.current+("  →  "+self.available if self.available else "  ·  源未列出更新")


def manager(name):
    require(name in PACKAGES, "组件不在安装清单中")
    exe=winget()
    require(exe.is_file(), "缺少 WinGet，请在 Microsoft Store 更新「应用安装程序」")
    return str(exe)


def probe(name,run=subprocess.run):
    """Read only exact WinGet rows. Don't guess from localized headers or status lines."""
    exe=manager(name)
    args=[exe,"list","--id",PACKAGES[name],"--exact","--source","winget","--disable-interactivity"]
    try:
        r=run(args,stdin=subprocess.DEVNULL,capture_output=True,timeout=30,
              creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError,subprocess.SubprocessError):
        return Version(name,note="未查到版本 · 连接失败或超时")
    code=r.returncode&0xffffffff
    if code==0x8A150014:
        return Version(name,note="未找到 WinGet 对应安装 · 不接管手动版")
    if code:
        return Version(name,note=f"查询失败 · 0x{code:08X}")
    plain=re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]","",r.stdout.decode("utf8","replace"))
    rows=[parts for line in plain.splitlines() if PACKAGES[name] in (parts:=line.split())]
    if len(rows)==1:
        fields=rows[0][rows[0].index(PACKAGES[name])+1:]
        if len(fields) in (1,2) and all(re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,7}",v) and len(v)<=48 for v in fields):
            nums=[tuple(map(int,v.split("."))) for v in fields]
            if len(nums)==1 or nums[1]>nums[0]:
                return Version(name,*fields)
    return Version(name,note="安装记录不唯一或版本不明确 · 请手动核对")


def target_folder(name,base):
    if base is None or name=="Edge":
        return None
    require(name in PACKAGES and base.is_absolute() and len(base.drive)==2 and
            ctypes.windll.kernel32.GetDriveTypeW(base.anchor)==3 and base.is_dir() and base.resolve()==base,
            "安装位置应为本机固定磁盘上的真实目录")
    dest=base/"Dorothy Tools"/name
    require(dest.resolve()==dest and not dest.is_symlink() and not dest.is_junction() and not dest.exists(),
            "安装目录已存在或指向别处，请另选目录，不覆盖")
    require(shutil.disk_usage(base).free>=RESERVE,"目标磁盘至少预留 2 GiB")
    return dest


def install_package(name,run=subprocess.run,*,base=None,operation="install",expected=None):
    exe=manager(name)
    require(operation in ("install","upgrade","repair"),"未知的维护操作")
    require(shutil.disk_usage(os.environ["SystemRoot"]).free >= RESERVE, "系统盘请至少预留 2 GiB 后再试")
    args=[exe,operation,"--id",PACKAGES[name],"--exact","--source","winget",
          "--disable-interactivity","--accept-source-agreements","--accept-package-agreements"]
    if operation=="install":
        args.append("--no-upgrade")
        dest=target_folder(name,base)
        if dest:
            args.extend(["--location",str(dest)])
    else:
        current=probe(name,run)
        require(current.current and current==expected,"安装记录已变化，请重新检查版本")
        version=current.available if operation=="upgrade" else current.current
        require(version,"源没有明确的更新版本")
        args.extend(["--version",version])
    result=run(args, stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
               creationflags=subprocess.CREATE_NO_WINDOW)
    hint="此版本可能不支持原位修复，未改用卸载重装" if operation=="repair" else "请检查网络、磁盘和系统授权后复查"
    require(result.returncode==0, f"WinGet 未完成（0x{result.returncode & 0xffffffff:08X}），"+hint)
    if operation=="upgrade":
        require(probe(name,run).current==version,"系统已返回，请重启组件后重新核对版本")


def find_models():
    local=Path.home()/"Documents/ComfyUI/models"
    drives=[Path(d) for d in os.listdrives() if ctypes.windll.kernel32.GetDriveTypeW(d)==3] if os.name=="nt" else []
    for root in [local]+[d/p for d in drives
                         for p in ("ComfyUI/app/models","ComfyUI/models","ComfyUI_windows_portable/ComfyUI/models")]:
        if root.is_dir():
            return root.resolve()
    return None


def checked(root, path):
    require(path.is_relative_to(root) and not path.is_symlink() and not path.is_junction()
            and path.resolve()==path, "模型目录或文件指向了其他位置，请直接选择真实目录")
    if path.exists():
        require(path.is_file() and path.stat().st_nlink==1, "目标不是独立文件，请检查模型目录")
    return path


def locations(root, item):
    require(root and root.is_absolute() and not str(root).startswith("\\\\") and root.is_dir()
            and root.name.lower()=="models" and root.resolve()==root, "请选择本机 ComfyUI 的 models 目录")
    target=checked(root,root/item.folder/item.name)
    partial=checked(root,target.with_suffix(".dorothy.part"))
    return target,partial


def plan(root):
    missing=[]
    needed=0
    for w in WEIGHTS:
        dst,tmp=locations(root,w)
        if dst.exists():
            require(dst.stat().st_size==w.size, w.folder+" 已有同名文件大小异常，请先自行核对，不覆盖")
            continue
        done=tmp.stat().st_size if tmp.exists() else 0
        require(done<=w.size,"未完成文件大小异常，请核对 "+tmp.name)
        needed+=w.size-done
        missing.append(w)
    return missing,needed


def valid_url(url):
    p=urlsplit(url)
    return (p.scheme=="https" and p.port in (None,443) and not p.username and not p.password
            and (p.hostname=="huggingface.co" or (p.hostname or "").endswith((".huggingface.co",".hf.co"))))


class Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        require(valid_url(newurl),"下载地址异常，已中止")
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def fetch(req):
    require(valid_url(req.full_url),"下载源不匹配")
    return build_opener(Redirect()).open(req,timeout=35)


def stamp(path):
    if not path.exists():
        return None
    st=path.stat()
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns)


def verify(path,item,report,cancel):
    h=hashlib.sha256()
    total=0
    tick=0
    with path.open("rb") as f:
        while chunk:=f.read(4*1024*1024):
            require(not cancel.is_set(),"校验已停止")
            total+=len(chunk)
            h.update(chunk)
            if time.monotonic()>=tick:
                report(f"SHA-256 · {item.folder}  {total/item.size:.1%}")
                tick=time.monotonic()+.4
    return total==item.size and h.hexdigest()==item.digest


def audit_models(root,report,cancel):
    """Return only missing/bad inputs; no writes. File identity binds the repair prompt."""
    issues={}
    for item in WEIGHTS:
        require(not cancel.is_set(),"校验已停止")
        dst,_=locations(root,item)
        before=stamp(dst)
        if not before or before[2]!=item.size or not verify(dst,item,report,cancel):
            issues[item]=before
        require(before==stamp(dst),"校验期间文件有变化，请重新检查")
    require(not cancel.is_set(),"校验已停止")
    return issues


def repair_size(root,issues):
    needed=0
    for item,expected in issues.items():
        require(item in WEIGHTS,"文件不在制片清单")
        dst,tmp=locations(root,item)
        require(stamp(dst)==expected,"文件已发生变化，请重新深度校验")
        done=tmp.stat().st_size if tmp.exists() else 0
        require(done<=item.size,"临时文件长度异常，请核对 "+tmp.name)
        needed+=item.size-done
    return needed


def repair_models(root,issues,report,cancel,opener=fetch):
    needed=repair_size(root,issues)
    require(shutil.disk_usage(root).free>=needed+RESERVE,"模型盘空间不足，不会删除旧文件")
    for item,expected in issues.items():
        download(root,item,report,cancel,opener,expected=expected)


def download(root,item,report,cancel,opener=fetch,*,expected=None):
    """Default is create-only; confirmed repair retains the original on the same volume."""
    dst,tmp=locations(root,item)
    require(stamp(dst)==expected,"目标文件已变化，请重新检查")
    dst.parent.mkdir(exist_ok=True)
    locations(root,item)
    start=tmp.stat().st_size if tmp.exists() else 0
    require(0<=start<=item.size and shutil.disk_usage(root).free>=item.size-start+RESERVE,
            "空间不足或临时文件异常，未开始下载")
    def check():
        require(not cancel.is_set(),"下载已暂停，重新点击即可续传")
    check()
    if start<item.size:
        headers={"Accept-Encoding":"identity"}
        if start:
            headers["Range"]=f"bytes={start}-"
        with opener(Request(item.url,headers=headers)) as response:
            require(valid_url(response.geturl()),"下载源不匹配")
            require((start==0 and response.status==200) or (response.status==206 and
                    response.headers.get("Content-Range")==f"bytes {start}-{item.size-1}/{item.size}"),
                    "服务器未确认续传，已保留进度")
            length=response.headers.get("Content-Length")
            require(length is None or length==str(item.size-start),"下载长度不匹配")
            checked(root,tmp)
            with tmp.open("ab" if tmp.exists() else "xb") as out:
                require(out.tell()==start,"进度已变化，请重新检查")
                total=start
                tick=0
                while True:
                    check()
                    buf=response.read(1024*1024)
                    if not buf:
                        break
                    total+=len(buf)
                    require(total<=item.size,"下载超过预期大小")
                    if time.monotonic()>=tick:
                        require(shutil.disk_usage(root).free>RESERVE,"磁盘余量不足，已暂停")
                        report(f"{item.folder}   {total/item.size:.1%}  ·  {total/GIB:.2f} / {item.size/GIB:.2f} GiB")
                        tick=time.monotonic()+.4
                    out.write(buf)
            require(total==item.size,"连接中断，重新点击可续传")
    report("校验 SHA-256 · "+item.folder)
    check()
    checked(root,tmp)
    initial=stamp(tmp)
    ok=verify(tmp,item,report,cancel)
    require(initial==stamp(tmp),"校验期间临时文件有变化，请重新检查")
    if not ok:
        # Preserve the rejected partial for inspection; a retry starts clean.
        tmp.rename(tmp.with_suffix(f".bad-{time.time_ns()}"))
        raise SetupError("校验失败，已隔离临时文件；核对磁盘后重新下载")
    check()
    locations(root,item)
    require(stamp(dst)==expected,"目标文件已变化，保留已下载的文件")
    if expected is None:
        tmp.rename(dst)  # Windows rename never replaces an existing destination.
        return
    # A hard link retains the original without moving the live path or copying 20 GiB.
    # On filesystems without this guarantee leave both original and verified partial alone.
    backup=checked(root,dst.with_suffix(f".dorothy-backup-{time.time_ns()}"))
    try:
        os.link(dst,backup)
    except OSError:
        raise SetupError("无法原位保留旧文件，请手动备份；已保留校验后的临时文件") from None
    try:
        require(stamp(backup)==expected==stamp(dst) and stamp(tmp)==initial,"文件已变化，请重新核对")
        check()
        tmp.replace(dst)
    except Exception:
        if os.path.samefile(dst,backup):
            backup.unlink()
        raise


def install_models(root,report,cancel):
    missing,needed=plan(root)
    require(shutil.disk_usage(root).free>=needed+RESERVE, "模型盘空间不足，请换盘或释放空间")
    for item in missing:
        download(root,item,report,cancel)
