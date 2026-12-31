"""Windows environment center: local inventory, explicit optional installs only."""
import argparse
import ctypes
import msvcrt
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import time
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import winreg

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import env_tools as tools
import film
import hub
import render_policy
from maintenance_view import Maintenance,scroll_page

G=tools.GIB
TITLE="Dorothy  /  环境管理中心"+(" · 独立验收" if hub.preview() else "")
HELP=(str(HERE.parent/"使用说明.txt") if hub.preview() else
      "https://github.com/oppenheimerscott22-cyber/Dorothy/blob/main/continuity/README.md")


def processor():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return winreg.QueryValueEx(k,"ProcessorNameString")[0].strip()
    except OSError:
        return "Windows x64"


def gpu():
    exe=Path(os.environ["SystemRoot"])/"System32/nvidia-smi.exe"
    try:
        result=subprocess.run([str(exe),"--query-gpu=name,memory.free,memory.total",
                               "--format=csv,noheader,nounits"],timeout=6,capture_output=True,
                              check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        rows=[line.rsplit(",",2) for line in result.stdout.decode().splitlines()]
        name,free,total=max(rows,key=lambda x:int(x[1]))
        return f"{name} · 空闲 {int(free)/1024:.1f} / {int(total)/1024:.1f} GiB"
    except (OSError,ValueError,subprocess.SubprocessError):
        return "未读到 NVIDIA 显存 · 不影响基础聊天"


def language(local):
    try:
        uid=hub.active(local)[0]
        with hub.reader(local/(uid+".db")) as db:
            row=db.execute("""select enabled,p.provider,length(p.secret) from preferences c
                left join providers p on c.provider=p.provider limit 1""").fetchone()
        if row and row[0] and row[1] and (row[1]=="local" or row[2]):
            return "已配置 · 未联网验证"
        return "未启用或配置未完成 · 桌面「模型」中设置"
    except Exception:
        return "未读到当前配置 · 请先在桌面打开档案"


def measure(home,models,app=HERE.parent):
    ram,commit=film.memory()
    total=ctypes.c_ulonglong()
    ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(total))
    disks=[Path(os.environ["SystemRoot"]),home,Path(os.environ["LOCALAPPDATA"])]
    if models:
        disks.append(models)
    free={d.drive:shutil.disk_usage(d).free/G for d in disks if d.exists()}
    model=app/"model/V4F/full.npz"
    try:
        core=film._digest(model)==tools.CORE_SHA and all((app/x).is_file() for x in
              ("runtime/python.exe","engine/ipc.py","engine/panel.py","engine/core.py"))
    except OSError:
        core=False
    where=[Path(os.environ[k]) for k in ("ProgramFiles(x86)","ProgramFiles","LOCALAPPDATA") if k in os.environ]
    edge=any((base/"Microsoft/Edge/Application/msedge.exe").is_file() for base in where)
    local=Path(os.environ["LOCALAPPDATA"])
    desktop=any((local/"Programs"/name/"ComfyUI.exe").is_file() for name in ("ComfyUI","comfyui-electron"))
    try:
        film.tools()
        ffmpeg=True
    except (OSError,ValueError):
        ffmpeg=False
    status={"处理器":f"{processor()} · {os.cpu_count()} 逻辑核",
            "内存":f"物理空闲 {ram:.1f} / {total.value/2**20:.1f} GiB   ·   可提交 {commit:.1f} GiB",
            "磁盘可用":"   ·   ".join(f"{d}  {v:.1f} GiB" for d,v in free.items()),
            "显卡":gpu(),
            "本地核心":"运行文件在位 · V4F 权重校验通过" if core else "文件不完整 · 请重新解压，保留 local",
            "语言服务":language(home/"local"),
            "WinGet":"已找到 · 安装或查询时联网" if tools.winget().is_file() else "缺失 · 请从 Microsoft Store 安装「应用安装程序」",
            "Edge":"已找到 · 抖音观看需另行扫码" if edge else "未找到 · 仅抖音观看需要",
            "FFmpeg":"已找到 FFmpeg / ffprobe" if ffmpeg else "未找到完整工具组 · 仅制片需要"}
    running=False
    try:
        stats=film.api("/system_stats")
        running=isinstance(stats.get("devices"),list)
    except Exception:
        pass
    status["ComfyUI"]=("服务在线 · 127.0.0.1:8188" if running else
        ("发现程序或模型目录" if desktop or models else "未检测到服务")+" · 请在 8188 端口启动")
    try:
        missing,size=tools.plan(models)
        status["视频权重"]=(f"缺 {len(missing)} 项 · 待下载 {size/G:.2f} GiB" if missing else "4 项大小匹配 · 未重新计算摘要")
    except tools.SetupError as e:
        status["视频权重"]=str(e)
    except OSError:
        status["视频权重"]="目录不可读，请重新选择"
    if running:
        try:
            film.check_models(film.workflow("check","0"*32,0))
            status["视频权重"]+=" · 服务已识别"
            if not models:
                status["视频权重"]="服务已识别全部权重和关键节点"
            vram=max((d["vram_free"]/G for d in stats["devices"] if d.get("type")=="cuda"),default=0)
            policy=render_policy.load()
            low=[f"{name}需 {minimum} GiB" for name,value,minimum in
                 film.limits(policy,ram,commit,vram,free[local.drive]) if value<minimum]
            waiting=render_policy.wait_reason(policy)
            if waiting:
                low.append(waiting)
            q=film.api("/queue")
            if q["queue_pending"] or q["queue_running"]:
                low.append("渲染队列忙")
            if not ffmpeg:
                low.append("缺少转码工具")
            status["制片检查"]=" · ".join(low) or "资源达到预检门槛 · 未提交视频任务"
        except (film.Busy,ValueError) as e:
            status["制片检查"]=str(e)
        except Exception:
            status["制片检查"]="未识别兼容节点，请检查 ComfyUI 版本和模型目录"
    else:
        status["制片检查"]="等待本机服务 · 不影响日常使用"
    installed={"Edge":edge,"FFmpeg":ffmpeg,"ComfyUI":running or desktop}
    return status,installed


class Center:
    def __init__(self,root,home,selection=None):
        self.root,self.home=root,home
        self.models=tools.find_models()
        self.selection=selection
        if selection and selection.is_file():
            try:
                previous=Path(selection.read_text("utf8"))
                if (previous.is_absolute() and len(previous.drive)==2 and
                        ctypes.windll.kernel32.GetDriveTypeW(previous.anchor)==3 and
                        previous.name.lower()=="models" and previous.is_dir()):
                    self.models=previous.resolve()
            except (OSError,ValueError):
                pass
        self.events=queue.Queue()
        self.cancel=threading.Event()
        self.job=None
        self.installed={}
        root.title(TITLE)
        root.configure(bg="#f3f5f0")
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.geometry(f"820x{min(790,max(500,root.winfo_screenheight()-110))}")
        root.minsize(645,465)
        root.columnconfigure(0,weight=1)
        root.rowconfigure(1,weight=1)
        top=ttk.Frame(root,padding=(20,15))
        top.grid(row=0,column=0,columnspan=2,sticky="ew")
        ttk.Label(top,text="环境管理中心",font=("Microsoft YaHei UI",17,"bold")).pack(side="left")
        self.refresh=ttk.Button(top,text="重新检测",command=self.scan)
        self.refresh.pack(side="right")
        self.tabs=ttk.Notebook(root)
        self.tabs.grid(row=1,column=0,columnspan=2,sticky="nsew")
        main=scroll_page(self.tabs,"本机检测")
        main.columnconfigure(1,weight=1)
        self.maintenance=Maintenance(self,self.tabs,selection.with_name("maintenance.json") if selection else None)
        self.values={}
        self.buttons={}
        self.labels=[]
        for row,name in enumerate(("01   电脑与基础运行","处理器","内存","显卡","磁盘可用","本地核心",
                "02   可选组件  ·  基础聊天无需安装","语言服务","WinGet","Edge","FFmpeg","ComfyUI",
                "03   MiniMax H3  ·  本机制片","模型目录","视频权重","制片检查")):
            if name.startswith("0"):
                tk.Label(main,text=name,anchor="w",bg="#f3f5f0",fg="#245946",
                         font=("Microsoft YaHei UI",10,"bold")).grid(row=row,columnspan=3,sticky="ew",pady=(12,6))
                continue
            tk.Label(main,text=name,bg="white",fg="#193f35",width=12,anchor="w",padx=10).grid(
                     row=row,column=0,sticky="nsew",pady=(0,1))
            v=self.values[name]=tk.StringVar(value="检测中…")
            label=tk.Label(main,textvariable=v,bg="white",fg="#364b45",anchor="w",justify="left",pady=7,wraplength=430)
            label.grid(row=row,column=1,sticky="nsew",pady=(0,1))
            self.labels.append(label)
            if name in tools.PACKAGES or name in ("模型目录","视频权重","WinGet"):
                text={"模型目录":"选择目录","视频权重":"补齐权重","WinGet":"应用商店"}.get(name,"一键安装")
                b=ttk.Button(main,text=text,command=lambda n=name:self.action(n))
                b.grid(row=row,column=2,padx=(6,0),pady=2)
                self.buttons[name]=b
        main.bind("<Configure>",lambda e:self.wrap(e.width),add="+")
        tk.Label(main,text="本页只检查本机，不发送聊天或密钥。QQ 需 OneBot，抖音私信需回调网关，账号和发布权限仍需自行授权。",
                 anchor="w",justify="left",wraplength=560,bg="#f3f5f0",fg="#536762").grid(
                     row=16,columnspan=3,pady=12,sticky="ew")
        bot=ttk.Frame(root,padding=(18,10))
        bot.grid(row=2,column=0,columnspan=2,sticky="ew")
        self.status=tk.StringVar()
        ttk.Label(bot,textvariable=self.status,wraplength=430).pack(side="left",fill="x",expand=True)
        ttk.Button(bot,text="配置说明",command=lambda:os.startfile(HELP)).pack(side="right")
        self.pause=ttk.Button(bot,text="暂停任务",command=self.cancel.set)
        self.pause.pack(side="right",padx=6)
        self.poll()

    def wrap(self,width):
        value=max(200,width-300)
        if getattr(self,"width",0)!=value:
            self.width=value
            for label in self.labels:
                label.configure(wraplength=value)

    def controls(self):
        for name,b in self.buttons.items():
            off=self.job or self.installed.get(name) or (name in tools.PACKAGES and not tools.winget().is_file())
            b.configure(state="disabled" if off else "normal")
            if name in tools.PACKAGES:
                b.configure(text="已检测" if self.installed.get(name) else "一键安装")
        self.refresh.configure(state="disabled" if self.job else "normal")
        self.pause.configure(state="normal" if self.job in ("视频权重","校验","权重修复") else "disabled")
        self.maintenance.controls()

    def scan(self,note=""):
        self.values["模型目录"].set(str(self.models or "请选择 ComfyUI 的 models 文件夹"))
        self.start("检测",lambda:measure(self.home,self.models),note)

    def start(self,name,task,note=""):
        if self.job:
            return
        self.job=name
        self.cancel.clear()
        self.controls()
        self.status.set(note or ("正在检测本机…" if name=="检测" else "正在处理 "+name+"，请留意系统确认窗口"))
        def work():
            try:
                self.events.put(("done",task(),note if name=="检测" else ""))
            except tools.SetupError as exc:
                self.events.put(("error",None,str(exc)))
            except Exception:
                self.events.put(("error",None,"操作未完成，请检查网络、目录权限和空间后重试"))
        threading.Thread(target=work,daemon=True).start()

    def poll(self):
        while not self.events.empty():
            kind,value,note=self.events.get()
            if kind=="progress":
                self.status.set(note)
                continue
            before,self.job=self.job,None
            if before=="检测" and value:
                data,self.installed=value
                for k,v in data.items():
                    self.values[k].set(v)
            self.controls()
            if self.maintenance.finish(before,kind=="done",value,note):
                continue
            if before!="检测":
                if kind=="done" and before.startswith("修复"):
                    note="WinGet 修复命令已完成 · 请重启组件并验证功能"
                if kind=="done" and before.startswith("升级"):
                    note="组件升级后版本核对通过 · 请重启对应程序"
                if kind=="done" and before=="权重修复":
                    note="异常项已校验并修复 · 请刷新 ComfyUI 模型列表"
                self.scan(note or "已完成 · 如未识别，请重启对应程序后重新检测")
            else:
                self.status.set(note or "检测完成 · 安装前会再次确认")
        self.poll_id=self.root.after(120,self.poll)

    def action(self,name):
        if self.job:
            return
        if name=="WinGet":
            try:
                os.startfile("ms-windows-store://pdp/?ProductId=9NBLGGH4NNS1")
            except OSError:
                self.status.set("请在 Microsoft Store 搜索「应用安装程序」")
            return
        if name=="模型目录" or (name=="视频权重" and not self.models):
            folder=filedialog.askdirectory(parent=self.root,title="选择 ComfyUI 的 models 文件夹",mustexist=True)
            if not folder:
                return
            target=Path(folder).resolve()
            if target.name.lower()!="models" or len(target.drive)!=2 or ctypes.windll.kernel32.GetDriveTypeW(target.anchor)!=3:
                self.status.set("请选择本机固定磁盘上的 ComfyUI models 文件夹")
                return
            self.models=target
            self.maintenance.reset_health()
            if self.selection:
                try:
                    with self.selection.with_suffix(".tmp").open("x",encoding="utf8") as fp:
                        fp.write(str(target))
                    self.selection.with_suffix(".tmp").replace(self.selection)
                except OSError:
                    pass  # still usable during this session
            if name=="模型目录":
                self.scan()
                return
        if name=="视频权重":
            try:
                missing,size=tools.plan(self.models)
                free=shutil.disk_usage(self.models).free
            except (tools.SetupError,OSError) as exc:
                messagebox.showerror("目录检查",str(exc),parent=self.root)
                return
            if not missing:
                self.scan("已有全部同名且大小匹配的文件，不覆盖")
                return
            if free<size+tools.RESERVE:
                messagebox.showwarning("空间不足",f"需下载 {size/G:.2f} GiB，另预留 2 GiB；当前仅余 {free/G:.2f} GiB。请选择其他模型盘。",parent=self.root)
                return
            msg=(f"从 Hugging Face 下载 {len(missing)} 项，约 {size/G:.2f} GiB\n"
                 f"目标：{self.models}\nComfy-Org/MiniMax-H3 与 lightx2v/Minimax-h3-Turbo\n"
                 "仅用于本机制片。请确认已了解模型许可，现有文件不会覆盖。继续吗？")
            if messagebox.askyesno("补齐视频权重",msg,parent=self.root,default="no"):
                self.maintenance.reset_health()
                self.start(name,lambda:tools.install_models(self.models,
                    lambda msg:self.events.put(("progress",None,msg)),self.cancel))
        elif name in tools.PACKAGES:
            base=self.maintenance.dest
            try:
                dest=tools.target_folder(name,base)
            except (OSError,tools.SetupError) as e:
                self.status.set(str(e))
                return
            msg=(f"通过 WinGet 官方源安装 {tools.PACKAGES[name]}。\n"
                 f"请求位置：{dest or '系统默认'}，实际由安装程序决定。\n"
                 "确认接受源与包的许可条款并继续安装？可能需要 Windows 确认。不会升级已安装的版本。")
            if messagebox.askyesno("确认安装 "+name,msg,parent=self.root,default="no"):
                self.maintenance.invalidate(name)
                self.start(name,lambda:tools.install_package(name,base=base))

    def close(self):
        if self.job and self.job!="检测":
            self.status.set("请先暂停校验、下载，或等待组件维护完成。")
        else:
            self.root.after_cancel(self.poll_id)
            self.root.destroy()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("home",type=Path,nargs="?",default=HERE.parent)
    parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args()
    root=tk.Tk()
    if args.self_test:
        root.withdraw()
        from unittest.mock import patch
        with (patch.object(tools,"find_models",return_value=None),
              patch.object(tools,"winget",return_value=HERE/"env_center.py"),
              patch.object(tools,"install_package") as package,
              patch.object(messagebox,"askyesno",return_value=False),
              patch(__name__+".measure",return_value=({"内存":"ok"},{}))):
            center=Center(root,args.home)
            center.scan()
            limit=time.monotonic()+5
            while center.job and time.monotonic()<limit:
                root.update()
                time.sleep(.01)
            assert center.values["内存"].get()=="ok" and not center.job
            center.buttons["FFmpeg"].invoke()
            package.assert_not_called()
            with patch.object(tools,"probe",side_effect=lambda s:tools.Version(s,"1.0","2.0")):
                m=center.maintenance
                m.check.invoke()
                while center.job and time.monotonic()<limit:
                    root.update()
                    time.sleep(.01)
                assert not center.job and len(m.versions)==3
                assert "2.0" in m.rows["FFmpeg"][0].get()
                m.rows["FFmpeg"][1].invoke()
                m.rows["FFmpeg"][2].invoke()
                package.assert_not_called()
            center.close()
        print("Environment panel: worker, version check, upgrade/repair cancel OK")
        return
    home=hub.panel_home(args.home)
    lockdir=Path(os.environ["LOCALAPPDATA"])/"DorothyChannelsPilot"
    lockdir.mkdir(exist_ok=True)
    with (lockdir/"setup.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            root.destroy()
            return
        center=Center(root,home,lockdir/"video-models.txt")
        center.scan()
        root.mainloop()


if __name__=="__main__":
    main()
