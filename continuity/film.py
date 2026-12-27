"""Strict loopback MiniMax H3 renderer. No model-provided URLs, file paths or workflow nodes."""
from contextlib import closing
import ctypes
import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
from urllib.parse import urlencode

import render_policy


class Busy(ValueError):
    pass


class Deferred(Busy):
    """The scheduler deliberately held the job *before* any prompt submission."""


def require(ok,msg="视频文件或工作流不符合发布条件"):
    if not ok:
        raise Busy(msg)


def _digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def tools():
    # Pin the selected post-processor and its sibling probe on first approval.
    exe=shutil.which("ffmpeg.exe")
    if not exe and os.environ.get("LOCALAPPDATA"):
        # A custom install may still have WinGet links before PATH is refreshed.
        link=Path(os.environ["LOCALAPPDATA"])/"Microsoft/WinGet/Links/ffmpeg.exe"
        if link.is_file() and link.resolve().with_name("ffprobe.exe").is_file():
            exe=link
    if not exe and os.environ.get("LOCALAPPDATA"):
        # WinGet may have installed the portable bundle after this desktop started.
        base=Path(os.environ["LOCALAPPDATA"])/"Microsoft/WinGet/Packages"
        matches=sorted(base.glob("Gyan.FFmpeg_Microsoft.Winget.Source_*/ffmpeg-*/bin/ffmpeg.exe"))
        exe=next((x for x in reversed(matches) if x.resolve()==x and x.with_name("ffprobe.exe").is_file()),None)
    require(exe,"请先安装 FFmpeg（含 ffprobe 和 drawtext）")
    exe=Path(exe).resolve()
    probe=exe.with_name("ffprobe.exe")
    require(exe.is_absolute() and exe.parent!=Path.cwd() and not str(exe).startswith("\\\\")
            and probe.is_file() and probe.resolve()==probe,"请核对 FFmpeg 和 ffprobe")
    return {"path":str(exe),"hash":_digest(exe),"probe":_digest(probe)}


def workflow(prompt,tag,seed):
    require(re.fullmatch("[a-f0-9]{32}",tag))
    def node(kind,**inputs):
        return {"class_type":kind,"inputs":inputs}
    # No Load* media inputs, no audio decoder and no external nodes.
    return {
      "1":node("UNETLoader",unet_name="minimax_h3_fl2va_pruned_int8_convrot.safetensors",weight_dtype="default"),
      "2":node("LoraLoaderModelOnly",model=["1",0],lora_name="minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors",strength_model=.6),
      "3":node("CLIPLoader",clip_name="qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",type="minimax",device="default"),
      "4":node("VAELoader",vae_name="minimax_h3_video_vae_fp16.safetensors"),
      "6":node("MiniMaxH3ImageToVideo",clip=["3",0],vae=["4",0],prompt=prompt,
               width=352,height=608,length=124),
      "7":node("RandomNoise",noise_seed=seed),
      "8":node("KSamplerSelect",sampler_name="res_multistep"),
      "9":node("BasicScheduler",model=["2",0],scheduler="simple",steps=8,denoise=1.0),
      "10":node("BasicGuider",model=["2",0],conditioning=["6",0]),
      "11":node("SamplerCustomAdvanced",noise=["7",0],guider=["10",0],sampler=["8",0],sigmas=["9",0],latent_image=["6",1]),
      "12":node("VAEDecode",samples=["11",0],vae=["4",0]),
      "14":node("CreateVideo",images=["12",0],fps=24.0),
      "15":node("SaveVideo",video=["14",0],filename_prefix="Dorothy/"+tag,
                format="mp4",**{"format.codec":"h264"}),
    }


def api(path,body=None,*,media=False):
    cap=50_000_000 if media else 4*1024*1024
    with closing(HTTPConnection("127.0.0.1",8188,timeout=25 if media else 6)) as conn:
        conn.request("GET" if body is None else "POST",path,
                     None if body is None else json.dumps(body).encode(),{"Content-Type":"application/json"})
        with conn.getresponse() as response:
            require(response.status==200,"请核对本机 ComfyUI 8188 服务及节点版本")
            buf=response.read(cap+1)
            require(0<len(buf)<=cap)
    return buf if media else json.loads(buf)


def memory():
    class Memory(ctypes.Structure):
        _fields_=[("length",ctypes.c_uint32),("load",ctypes.c_uint32)]+[
            (k,ctypes.c_uint64) for k in ("total","free","page","commit","virtual","free_virtual","ext")]
    x=Memory()
    x.length=ctypes.sizeof(x)
    require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(x)))
    return x.free/2**30,x.commit/2**30


def check_models(wf):
    require(isinstance(wf,dict) and "nodes" not in wf and "links" not in wf and
            all(type(v.get("inputs")) is dict and v.get("class_type") for v in wf.values()))
    for index,field in (("1","unet_name"),("2","lora_name"),("3","clip_name"),("4","vae_name")):
        node=wf[index]
        kind=node["class_type"]
        info=api("/object_info/"+kind)
        require(kind in info and node["inputs"][field] in info[kind]["input"]["required"][field][0],
                "ComfyUI 缺少 "+node["inputs"][field])
    for kind in ("MiniMaxH3ImageToVideo","CreateVideo","SaveVideo"):
        require(kind in api("/object_info/"+kind),"ComfyUI 缺少 "+kind)


def admission():
    try:
        policy=render_policy.load()
        reason=render_policy.wait_reason(policy)
    except (OSError,ValueError) as error:
        raise Deferred(str(error)) from None
    if reason:
        raise Deferred(reason)
    return policy


def limits(policy,ram,commit,gpu,disk):
    return (("可用物理内存",ram,7),("可提交内存",commit,24),
            ("可用显存",gpu,policy.vram),("档案盘",disk,policy.disk))


def ready(folder,pinned):
    policy=admission()
    require(pinned==tools(),"FFmpeg 已变化，请重新授权")
    stats=api("/system_stats")
    q=api("/queue")
    require(not q["queue_running"] and not q["queue_pending"],"渲染队列忙，稍后再试")
    check_models(workflow("check","0"*32,0))
    ram,commit=memory()
    gpu=max((x["vram_free"]/2**30 for x in stats["devices"] if x.get("type")=="cuda"),default=0)
    for name,value,minimum in limits(policy,ram,commit,gpu,shutil.disk_usage(folder).free/2**30):
        require(value>=minimum,f"{name} {value:.1f} GiB，至少需要 {minimum} GiB，等待资源")


def submit(shot,tag,allowed):
    wf=workflow(shot,tag,secrets.randbits(50))
    q=api("/queue")
    require(not q["queue_running"] and not q["queue_pending"] and allowed())
    admission()
    result=api("/prompt",{"prompt":wf,"client_id":tag})
    job=result["prompt_id"]
    require(re.fullmatch("[0-9a-fA-F-]{32,36}",job) and not result.get("node_errors"))
    return job


def output(job,tag,allowed):
    require(re.fullmatch("[0-9a-fA-F-]{32,36}",job) and re.fullmatch("[a-f0-9]{32}",tag))
    require(allowed())
    entry=api("/history/"+job).get(job)
    if not entry:
        return None
    require(entry["status"]["status_str"]=="success" and entry["status"]["completed"] is True,
            "视频渲染失败，未上传")
    files=entry["outputs"]["15"]
    matches=[f for group in ("images","videos","gifs") for f in files.get(group,[])
             if f.get("type")=="output" and f.get("subfolder")=="Dorothy"
             and re.fullmatch(tag+r"_\d+_?\.mp4",f.get("filename",""))]
    require(len(matches)==1 and allowed())
    result=api("/view?"+urlencode({k:matches[0][k] for k in ("filename","type","subfolder")}),media=True)
    require(result[4:8]==b"ftyp" and allowed())
    return result


def finish(raw,directory,tag,pinned,allowed):
    # Preserve the rendered frames, discard metadata and audio and visibly label AI work.
    require(re.fullmatch("[0-9a-f]{32}",tag) and 12<len(raw)<=50_000_000 and raw[4:8]==b"ftyp")
    require(tools()==pinned and allowed())
    exe=Path(pinned["path"])
    fonts=Path(os.environ["SystemRoot"])/"Fonts"
    require((fonts/"arial.ttf").is_file() and directory.resolve()==directory)
    directory.mkdir(exist_ok=True,parents=True)
    def process(args):
        return subprocess.run(args,capture_output=True,stdin=subprocess.DEVNULL,cwd=fonts,
                              timeout=120,check=True,creationflags=subprocess.CREATE_NO_WINDOW).stdout
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        src=Path(tmp)/"raw.mp4"
        dst=Path(tmp)/"finish.mp4"
        src.write_bytes(raw)
        vf=("fps=24,scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,"
            "drawtext=fontfile=arial.ttf:text='AI GENERATED':fontcolor=white:fontsize=23:"
            "box=1:boxcolor=black@0.62:boxborderw=7:x=24:y=30")
        process([exe,"-nostdin","-v","error","-protocol_whitelist","file","-f","mov","-i",src,
                 "-map","0:v:0","-an","-sn","-dn","-map_metadata","-1","-map_chapters","-1",
                 "-t","8","-vf",vf,"-c:v","libx264","-pix_fmt","yuv420p","-crf","18",
                 "-threads","3","-movflags","+faststart",dst])
        details=json.loads(process([exe.with_name("ffprobe.exe"),"-v","error","-show_entries",
            "stream=codec_name,codec_type,width,height,nb_frames:format=duration","-of","json",dst]))
        stream,=details["streams"]
        require(stream["codec_type"]=="video" and stream["codec_name"]=="h264"
                and stream["width"]==720 and stream["height"]==1280
                and int(stream["nb_frames"])>=48 and 2<=float(details["format"]["duration"])<=8.1
                and 4096<=dst.stat().st_size<=50_000_000 and allowed())
        digest=_digest(dst)
        target=directory/(tag+".mp4")
        require(not target.exists() and target.resolve()==target)
        dst.rename(target)
    return target,digest
