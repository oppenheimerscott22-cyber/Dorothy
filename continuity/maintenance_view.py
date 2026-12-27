"""Maintenance pages share the inventory's single non-blocking worker."""
from pathlib import Path
import shutil
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import env_tools as tools
import render_policy as scheduler

BG="#f3f5f0"
INK="#193f35"
MUTED="#47655b"
MODES={"资源满足时":"normal","仅电脑空闲时":"idle","暂停新制片":"pause"}


def scroll_page(tabs,title):
    page=ttk.Frame(tabs)
    tabs.add(page,text="  "+title+"  ")
    canvas=tk.Canvas(page,bg=BG,highlightthickness=0)
    scroll=ttk.Scrollbar(page,command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right",fill="y")
    canvas.pack(side="left",fill="both",expand=True)
    inner=tk.Frame(canvas,bg=BG,padx=18,pady=6)
    win=canvas.create_window((0,0),window=inner,anchor="nw")
    inner.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>",lambda e:canvas.itemconfigure(win,width=e.width))
    tabs.winfo_toplevel().bind("<MouseWheel>",
        lambda e:canvas.yview_scroll(-int(e.delta/120),"units") if page.winfo_ismapped() else None,add="+")
    return inner


def line(frame,text,bold=False):
    w=tk.Label(frame,text=text,anchor="w",justify="left",wraplength=555,bg=BG,
               fg=INK if bold else MUTED,font=("Microsoft YaHei UI",10,"bold" if bold else "normal"))
    w.pack(fill="x",pady=(12,5) if bold else (4,4))
    return w


def row(frame):
    f=tk.Frame(frame,bg="white",padx=10,pady=9)
    f.pack(fill="x",pady=(0,2))
    return f


def button(frame,text,cmd):
    b=ttk.Button(frame,text=text,command=cmd)
    b.pack(side="right",padx=(5,0))
    return b


class Maintenance:
    def __init__(self,owner,tabs,settings):
        self.c,self.file=owner,settings
        self.versions={}
        self.dest=None
        self.issues=None
        self.first=True
        self.auto=tk.BooleanVar()
        self.bad_config=False
        try:
            p=scheduler.load(settings) if settings else scheduler.Policy()
        except ValueError:
            p=scheduler.Policy(mode="pause")
            self.bad_config=True
        self.auto.set(p.auto)
        page=scroll_page(tabs,"组件维护")
        line(page,"01   版本与修复  ·  Windows 程序包管理器",True)
        f=row(page)
        self.check=button(f,"检查版本",self.check_versions)
        self.auto_box=ttk.Checkbutton(f,text="打开环境中心时自动查版本",variable=self.auto,command=self.save_auto)
        self.auto_box.pack(side="left")
        self.rows={}
        for name in tools.PACKAGES:
            f=row(page)
            repair=button(f,"修复",lambda n=name:self.change(n,"repair"))
            update=button(f,"升级",lambda n=name:self.change(n,"upgrade"))
            tk.Label(f,text=name,width=10,bg="white",fg=INK,anchor="w").pack(side="left")
            v=tk.StringVar(value="尚未查询")
            tk.Label(f,textvariable=v,bg="white",fg=MUTED,anchor="w",wraplength=240,
                     justify="left").pack(side="left",fill="x",expand=True)
            self.rows[name]=v,update,repair
        line(page,"仅查清单里的 3 个包。查版本会访问 WinGet 源，不上传档案；升级和修复逐项确认。手动版请用原渠道维护。")
        line(page,"02   新安装位置  ·  FFmpeg 和 ComfyUI",True)
        f=row(page)
        self.reset=button(f,"默认",lambda:self.choose(True))
        self.choose_btn=button(f,"选择目录",self.choose)
        self.target=tk.StringVar(value="本次安装使用系统默认位置")
        tk.Label(f,textvariable=self.target,bg="white",fg=MUTED,anchor="w",wraplength=300,
                 justify="left").pack(side="left",fill="x",expand=True)
        line(page,"选择后到「本机检测」安装。只向安装程序请求新位置，实际位置取决于安装程序；不搬迁现有软件、账号和模型。Edge 始终使用系统位置。")
        line(page,"03   视频权重  ·  MiniMax H3",True)
        f=row(page)
        self.repair=button(f,"修复异常项",self.repair_models)
        self.audit=button(f,"深度校验",self.verify)
        self.health=tk.StringVar()
        self.reset_health()
        tk.Label(f,textvariable=self.health,bg="white",fg=MUTED,anchor="w",wraplength=310,
                 justify="left").pack(side="left",fill="x",expand=True)
        line(page,"深度校验逐个读取文件并比对 SHA-256，可暂停。只修复已核对的异常项，下载校验后原位更换，旧权重保留在原目录。")
        page=scroll_page(tabs,"资源调度")
        line(page,"本机制片  ·  只限制新任务",True)
        line(page,"这些设置只决定何时有足够资源开始渲染，不决定她是否创作、创作什么，或是否发布。不会中断已提交的任务。")
        self.mode=tk.StringVar(value=next(n for n,m in MODES.items() if m==p.mode))
        f=row(page)
        for label in MODES:
            ttk.Radiobutton(f,text=label,variable=self.mode,value=label).pack(side="left",padx=9)
        self.fields={}
        for key,label,tip in (("start","开始时间","本机时间，24 小时制 HH:MM"),
                              ("end","结束时间","允许跨午夜；起止相同表示全天"),
                              ("idle","空闲分钟","仅空闲模式使用，1 – 240"),
                              ("disk","档案盘余量","GiB · 至少 2"),
                              ("vram","可用显存","GiB · 至少 6")):
            f=row(page)
            tk.Label(f,text=label,width=14,bg="white",fg=INK,anchor="w").pack(side="left")
            v=self.fields[key]=tk.StringVar(value=str(getattr(p,key)))
            ttk.Entry(f,textvariable=v,width=9).pack(side="left",padx=5)
            tk.Label(f,text=tip,bg="white",fg=MUTED,wraplength=270,justify="left").pack(side="left",padx=8)
        line(page,"保留原有队列、可用内存 7 GiB、可提交内存 24 GiB、节点和工具校验。仅对本机 Dorothy 生效，不修改系统电源方案。")
        f=row(page)
        self.apply=button(f,"保存调度",self.save)
        self.preview=tk.StringVar(value="配置异常 · 已暂停，请重新保存" if self.bad_config else self.summary(p))
        tk.Label(f,textvariable=self.preview,bg="white",fg=INK,anchor="w",wraplength=395,
                 justify="left").pack(side="left",fill="x",expand=True)

    @staticmethod
    def summary(p):
        return scheduler.wait_reason(p) or "当前时段允许 · 仍需通过资源预检"

    def save_auto(self):
        try:
            from dataclasses import replace
            if self.file is None:
                raise ValueError
            scheduler.save(replace(scheduler.load(self.file),auto=self.auto.get()),self.file)
            self.c.status.set("自动查版本已开启 · 下次打开时生效" if self.auto.get() else "已关闭自动查询")
        except (ValueError,OSError):
            self.auto.set(not self.auto.get())
            self.c.status.set("设置未写入 · 请先保存有效调度")

    def save(self):
        try:
            if self.file is None:
                raise ValueError("未设置保存位置")
            v={k:x.get().strip() for k,x in self.fields.items()}
            for k in ("idle","disk","vram"):
                if not v[k].isascii() or not v[k].isdigit() or len(v[k])>4:
                    raise ValueError("资源和空闲时间请填写正整数")
                v[k]=int(v[k])
            p=scheduler.Policy(auto=self.auto.get(),mode=MODES[self.mode.get()],**v)
            scheduler.save(p,self.file)
            self.bad_config=False
            self.preview.set(self.summary(p))
            self.c.scan("调度已保存 · 下次预检生效")
        except (ValueError,OSError) as e:
            self.c.status.set(str(e) if isinstance(e,ValueError) else "设置写入失败，请检查权限")

    def controls(self):
        busy=bool(self.c.job)
        manager=tools.winget().is_file()
        def enable(btn,ok=True):
            btn.configure(state="normal" if ok and not busy else "disabled")
        for btn in (self.reset,self.choose_btn,self.apply):
            enable(btn)
        enable(self.auto_box,not self.bad_config)
        enable(self.check,manager)
        for name,(_,up,fix) in self.rows.items():
            v=self.versions.get(name,tools.Version(name))
            enable(up,manager and v.available)
            enable(fix,manager and v.current)
        enable(self.audit,bool(self.c.models))
        enable(self.repair,bool(self.issues))

    def choose(self,reset=False):
        if reset:
            self.dest=None
            self.target.set("本次安装使用系统默认位置")
            return
        folder=filedialog.askdirectory(parent=self.c.root,title="新装组件的父目录",mustexist=True)
        if folder:
            self.dest=Path(folder)
            self.target.set(str(self.dest/"Dorothy Tools"))

    def report(self,note):
        self.c.events.put(("progress",None,note))

    def check_versions(self):
        def work():
            out={}
            for name in tools.PACKAGES:
                self.report("正在核对 "+name+" · WinGet")
                out[name]=tools.probe(name)
            return out
        self.versions.clear()
        for v,_,_ in self.rows.values():
            v.set("查询中…")
        self.c.start("查版本",work,"正在核对组件版本…")

    def change(self,name,op):
        current=self.versions[name]
        label="升级" if op=="upgrade" else "修复"
        change=current.label() if op=="upgrade" else current.current
        msg=(f"通过 WinGet {label} {tools.PACKAGES[name]}  ·  {change}\n"
             "请先退出相关程序。仅处理这一个包；不支持原位修复时不会自动卸载。\n"
             +("转码程序变更后，创作需要重新授权。\n" if name=="FFmpeg" else "")+
             "确认接受源与包的条款并继续？可能弹出系统确认。")
        if messagebox.askyesno(label+" "+name,msg,parent=self.c.root,default="no"):
            self.invalidate(name)
            self.c.start(label+name,lambda:tools.install_package(name,operation=op,expected=current))

    def invalidate(self,name):
        self.versions.pop(name,None)
        self.rows[name][0].set("请重新检查版本")

    def reset_health(self):
        self.issues=None
        self.health.set("未做全量校验 · 先在本机检测页选择 models")

    def verify(self):
        self.reset_health()
        self.health.set("正在读取视频权重…")
        self.c.start("校验",lambda:tools.audit_models(self.c.models,self.report,self.c.cancel),"准备逐个校验…")

    def repair_models(self):
        issues=self.issues
        try:
            size=tools.repair_size(self.c.models,issues)
            if shutil.disk_usage(self.c.models).free<size+tools.RESERVE:
                raise tools.SetupError(f"模型盘需 {size/tools.GIB:.2f} GiB，另留 2 GiB，不删除旧文件")
        except (OSError,tools.SetupError) as e:
            self.c.status.set(str(e))
            return
        files="\n".join(("+ " if value is None else "↺ ")+w.name for w,value in issues.items())
        msg=(f"将从 Hugging Face 下载 {size/tools.GIB:.2f} GiB 到 {self.c.models}\n{files}\n"
             "请先停止相关渲染。校验通过后才更换，原件留作 .dorothy-backup-*；"
             "不支持硬链接的磁盘不会原位更换。确认了解模型许可并继续？")
        if messagebox.askyesno("修复 H3 权重",msg,parent=self.c.root,default="no"):
            self.reset_health()
            self.c.start("权重修复",lambda:tools.repair_models(self.c.models,issues,self.report,self.c.cancel),
                         "下载并校验异常项…")

    def finish(self,job,ok,value,note):
        if job=="检测" and self.first:
            self.first=False
            if self.auto.get() and ok and tools.winget().is_file():
                self.check_versions()
                return True
        if job=="查版本":
            if ok:
                self.versions=value
                count=sum(bool(v.available) for v in value.values())
                note=f"已查询 · {count} 项可升级，详情见组件维护"
            for name,(v,_,_) in self.rows.items():
                v.set(value[name].label() if ok else "查询未完成")
            self.c.status.set(note)
        elif job=="校验":
            if ok:
                self.issues=value
                failed=[("缺少 " if s is None else "不匹配 ")+w.folder for w,s in value.items()]
                self.health.set(" · ".join(failed) or "4 / 4 项 SHA-256 校验通过")
                note=f"深度校验完成 · {len(failed)} 项需处理"
            else:
                self.health.set("校验未完成，请重试")
            self.c.status.set(note)
        else:
            return False
        self.controls()
        return True
