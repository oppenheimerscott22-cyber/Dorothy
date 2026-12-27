"""Optional components. No installers or outgoing network in the inventory path."""
from dataclasses import dataclass
import ctypes
import hashlib
import os
from pathlib import Path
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


def install_package(name, run=subprocess.run):
    require(name in PACKAGES, "组件不在安装清单中")
    exe=winget()
    require(exe.is_file(), "缺少 WinGet，请在 Microsoft Store 更新「应用安装程序」")
    require(shutil.disk_usage(os.environ["SystemRoot"]).free >= RESERVE, "系统盘请至少预留 2 GiB 后再试")
    args=[str(exe),"install","--id",PACKAGES[name],"--exact","--source","winget",
          "--no-upgrade","--disable-interactivity","--accept-source-agreements","--accept-package-agreements"]
    result=run(args, stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
               creationflags=subprocess.CREATE_NO_WINDOW)
    require(result.returncode==0, f"WinGet 未完成（0x{result.returncode & 0xffffffff:08X}），请检查网络、磁盘和系统授权后复查")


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


def download(root,item,report,cancel,opener=fetch):
    """Stream into an exclusive partial, never execute it or replace a user's file."""
    dst,tmp=locations(root,item)
    require(not dst.exists(),"目标文件已存在，请重新检查")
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
    with tmp.open("rb") as f:
        h=hashlib.sha256()
        while chunk:=f.read(4*1024*1024):
            check()
            h.update(chunk)
    if h.hexdigest()!=item.digest:
        # Preserve the rejected partial for inspection; a retry starts clean.
        tmp.rename(tmp.with_suffix(f".bad-{time.time_ns()}"))
        raise SetupError("校验失败，已隔离临时文件；核对磁盘后重新下载")
    check()
    locations(root,item)
    require(not dst.exists(),"发现同名文件，已停止")
    tmp.rename(dst)  # Windows rename never replaces an existing destination.


def install_models(root,report,cancel):
    missing,needed=plan(root)
    require(shutil.disk_usage(root).free>=needed+RESERVE, "模型盘空间不足，请换盘或释放空间")
    for item in missing:
        download(root,item,report,cancel)
