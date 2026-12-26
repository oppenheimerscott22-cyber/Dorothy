"""Opt-in V5F panel. The desktop, not this process, owns personal state."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import re
import secrets
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hub
import qq_source
import douyin_source
import dy_inbox
import public_watch


class SetupError(ValueError):
    """Only fixed local guidance may be shown in the UI."""


CLOCK = "%Y-%m-%d %H:%M"
PORTS = {"port": "18475", "dy_port": "18476", "qq_api": "3000"}
MASKED = {"secret", "dy_secret", "qq_token", "dy_token", "pub_token"}
PUBLIC = {"like": "点赞", "follow": "关注", "comment": "评论", "publish": "发布原创作品"}


def save(path, data):
    sealed = hub.vault(json.dumps(data, ensure_ascii=False).encode())
    resume = path.with_name("v5f.resume")
    resume.unlink(missing_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as f:
        f.write(sealed)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    if data.get("resume") is True:
        with resume.open("xb"):
            pass


class Panel:
    def __init__(self, root, install, folder, resume=False):
        self.root, self.local, self.folder = root, install / "local", folder
        self.file = folder / "preferences.dpapi"
        if not self.file.exists():
            hub.require(not (folder / "observations.db").exists())
            save(self.file, {"key": secrets.token_hex(32)})
        self.saved = json.loads(hub.vault(self.file.read_bytes(), False))
        self.key = bytes.fromhex(self.saved["key"])
        self.ledger = hub.Ledger(folder, self.key)
        self.live = self.server = self.dm_server = self.worker = self.current = None
        self.degraded = False
        self.next_pulse = 0
        self.messages = queue.SimpleQueue()
        self.qq, self.dy = tk.BooleanVar(), tk.BooleanVar()
        self.dm, self.qq_reply, self.dy_reply = tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar()
        self.resume = tk.BooleanVar()
        self.public = {action: tk.BooleanVar() for action in PUBLIC}
        self.original = tk.BooleanVar()
        self.actions = []
        self.public_status = tk.StringVar()
        self.fields = {k: tk.StringVar() for k in (
            "qq", "peer", "port", "secret", "qq_api", "qq_token", "douyin",
            "dy_peer", "dy_owner", "dy_client", "dy_secret", "dy_port", "dy_token", "dy_expiry",
            "pub_owner", "pub_token", "pub_expiry", "path", "caption")}
        self.status = tk.StringVar(value="未开启 · 先核对个体与联系人")
        self.summary, self.qstate, self.dstate = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.mstate, self.activity = tk.StringVar(), tk.StringVar()
        self.query = tk.StringVar()
        self.build()
        self.qstate.set("QQ   ·   未开启")
        self.mstate.set("抖音私信   ·   未开启")
        self.dstate.set("抖音观看   ·   未开启")
        self.tick()
        self.root.after(3600000, self.prune)
        if (resume and self.matches() and self.saved.get("resume") is True and not self.current.asleep
                and (self.folder / "v5f.resume").is_file()):
            if (self.saved.get("root") == str(self.local.resolve())
                    and self.saved.get("consent") == "V5F"):
                self.qq.set(bool(self.saved.get("qq")))
                self.dy.set(self.saved.get("watch") is True)
                self.dm.set(bool(self.saved.get("dy_peer")))
                self.qq_reply.set(self.saved.get("qq_reply") is True)
                self.dy_reply.set(self.saved.get("dy_reply") is True)
                if self.saved.get("public_consent") == "V5F.1":
                    for action, flag in self.public.items():
                        flag.set(action in self.saved.get("public_actions", []))
                    self.original.set(self.public["publish"].get())
                self.start(resuming=True)
                if self.live and not self.degraded:
                    root.iconify()
            else:
                self.status.set("配置已升级，请重新确认渠道和授权")

    def build(self):
        r = self.root
        r.title("Dorothy  /  多渠道值守 · V5F")
        r.protocol("WM_DELETE_WINDOW", self.close)
        r.columnconfigure(0, weight=1)
        r.rowconfigure(0, weight=1)
        pane = ttk.Frame(r, padding=12)
        pane.grid(sticky="nsew")
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(2, weight=1)
        ttk.Label(pane, text="Dorothy    /    多渠道值守", font=("Microsoft YaHei UI", 14, "bold")).grid(sticky="w")
        ttk.Label(pane, textvariable=self.summary, foreground="#285e59").grid(sticky="w", pady=(3, 8))
        tabs = ttk.Notebook(pane)
        tabs.grid(sticky="nsew")
        qq, dy, public, review, past = (ttk.Frame(tabs, padding=10) for _ in range(5))
        for frame, name in ((qq, " QQ 好友 "), (dy, " 抖音私信与观看 "), (public, " 公开动作 "),
                            (review, " 查阅与暂存 "), (past, " 公开记录与反馈 ")):
            tabs.add(frame, text=name)
        self.forms = (qq, dy, public)
        for frame in self.forms:
            frame.columnconfigure(1, weight=1)
            frame.columnconfigure(3, weight=1)

        def toggle(frame, row, var, title):
            ttk.Checkbutton(frame, text=title, variable=var).grid(
                row=row, columnspan=4, sticky="w", pady=(5, 2))

        def field(frame, row, col, key, label):
            ttk.Label(frame, text=label).grid(row=row, column=col, padx=(5, 7), sticky="w")
            ttk.Entry(frame, textvariable=self.fields[key], show="•" if key in MASKED else "",
                      width=21).grid(row=row, column=col+1, sticky="ew", padx=(0, 5), pady=3)

        def hint(frame, row, title):
            ttk.Label(frame, text=title, foreground="#496661", wraplength=620).grid(
                row=row, columnspan=4, sticky="w", pady=(4, 3))

        toggle(qq, 0, self.qq, "接收专号的 QQ 好友私信 · 只接收指定好友的签名上报")
        field(qq, 1, 0, "qq", "她的 QQ")
        field(qq, 1, 2, "peer", "唯一好友 QQ")
        field(qq, 2, 0, "port", "上报端口")
        field(qq, 2, 2, "secret", "签名密钥")
        hint(qq, 3, "OneBot 上报地址：http://127.0.0.1:上报端口/  ·  签名密钥至少 16 字节。")
        toggle(qq, 4, self.qq_reply, "授权自动回复这位 QQ 好友 · 另需本机 OneBot HTTP API")
        field(qq, 5, 0, "qq_api", "API 端口")
        field(qq, 5, 2, "qq_token", "访问令牌")
        hint(qq, 6, "接收和发送用不同端口。未授权回复时，不保存发送令牌。\n"
             "若同时绑定抖音私信，请确认两个联系人是同一人。")
        field(dy, 0, 0, "douyin", "她的抖音号")
        ttk.Button(dy, text="打开独立扫码窗口（仅观看）", command=self.login).grid(
            row=0, column=2, columnspan=2, sticky="ew", padx=5)
        toggle(dy, 1, self.dy, "限量浏览推荐视频 · 须先扫码，提取文案或字幕")
        toggle(dy, 2, self.dm, "接收指定联系人的抖音私信 · 开放平台回调，与浏览器登录独立")
        field(dy, 3, 0, "dy_owner", "她的 open_id")
        field(dy, 3, 2, "dy_peer", "对方 open_id")
        field(dy, 4, 0, "dy_client", "Client Key")
        field(dy, 4, 2, "dy_secret", "Client Secret")
        field(dy, 5, 0, "dy_port", "回调端口")
        ttk.Label(dy, text="本机路径  " + dy_inbox.PATH).grid(row=5, column=2, columnspan=2, sticky="w")
        toggle(dy, 6, self.dy_reply, "授权自动回复这位抖音联系人 · 需 im.direct_message 授权")
        field(dy, 7, 0, "dy_token", "授权令牌")
        field(dy, 7, 2, "dy_expiry", "本地到期时间")
        hint(dy, 8, "格式：年-月-日 时:分（24 小时制）。公网 HTTPS 回调需自行转发至本机。")
        for index, (action, flag) in enumerate(self.public.items()):
            ttk.Checkbutton(public, text=PUBLIC[action], variable=flag).grid(row=0, column=index, sticky="w")
        hint(public, 1, "点赞、关注、评论须启用观看。发布需独立用户 OAuth（user_info + video.create.bind），发布前复核 OpenID。")
        ttk.Button(public, text="导入评论 TXT", command=self.load_lines).grid(row=2, column=0, sticky="w")
        self.lines = tk.Text(public, wrap="word", width=51, height=3, padx=4, pady=3)
        self.lines.grid(row=2, column=1, columnspan=3, sticky="ew")
        hint(public, 3, "仅输入本人允许公开的原句，UTF-8 一行一句。确认后仅从这份快照选择，不跟随文件改动。")
        field(public, 4, 0, "douyin", "她的抖音号")
        field(public, 4, 2, "pub_owner", "发布 open_id")
        field(public, 5, 0, "pub_token", "发布令牌")
        field(public, 5, 2, "pub_expiry", "本地到期时间")
        ttk.Button(public, text="选择原创 MP4", command=self.choose_work).grid(row=6, column=0, sticky="w")
        ttk.Entry(public, textvariable=self.fields["path"], width=40).grid(
            row=6, column=1, columnspan=3, sticky="ew", pady=2)
        ttk.Label(public, text="作品标题").grid(row=7, column=0, sticky="w")
        ttk.Entry(public, textvariable=self.fields["caption"], width=40).grid(
            row=7, column=1, columnspan=3, sticky="ew", pady=2)
        toggle(public, 8, self.original, "此作品为本人原创，持有全部公开权利，并允许通过上述专号公开发布")
        hint(public, 9, "仅一条 MP4（≤ 50 MB）。授权时间格式：年-月-日 时:分。更换作品后必须重新确认。")
        past.columnconfigure(0, weight=1)
        past.rowconfigure(1, weight=1)
        hint(past, 0, "没有相关经历先做本地预演。选中记录可查看相关字幕及候选句或标题。"
             "预演也可反馈；不把热度、操作成功当成喜欢。每条仅可反馈一次，不向平台发送消息。")
        self.action_list = tk.Listbox(past, width=60, height=7, exportselection=False)
        self.action_list.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(past, command=self.action_list.yview)
        scroll.grid(row=1, column=1, sticky="ns")
        self.action_list.configure(yscrollcommand=scroll.set)
        bar = ttk.Frame(past)
        bar.grid(row=2, column=0, sticky="w", pady=6)
        for text, cmd in (("刷新记录", self.load_actions), ("查看依据", self.action_detail),
                          ("合适", lambda: self.feedback(1)),
                          ("不合适", lambda: self.feedback(-1)), ("核对公开回执", self.review_public)):
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=(0, 8))
        review.columnconfigure(0, weight=1)
        review.rowconfigure(1, weight=1)
        lookup = ttk.Frame(review)
        lookup.grid(sticky="ew", pady=6)
        ttk.Entry(lookup, textvariable=self.query, width=18).pack(side="left", fill="x", expand=True)
        for label, fn in [("查历年原话", self.history), ("查看暂存", self.recent), ("回执核对", self.review),
                          ("清除暂存", self.forget), ("隐藏", self.clear)]:
            ttk.Button(lookup, text=label, command=fn).pack(side="left", padx=(4, 0))
        self.out = ScrolledText(review, wrap="word", height=7, width=74, state="disabled",
                                font=("Microsoft YaHei UI", 10), padx=9, pady=6)
        self.out.grid(sticky="nsew")
        hint(review, 2, "空查询显示最近 5 条。暂存与正式桌面记忆不同，清除暂存不会删除已确认的对话。")

        controls = ttk.Frame(pane)
        controls.grid(sticky="ew", pady=8)
        self.begin = ttk.Button(controls, text="绑定并开启值守", command=self.start)
        self.begin.pack(side="left")
        ttk.Button(controls, text="停止值守", command=self.stop).pack(side="left", padx=6)
        ttk.Button(controls, text="最小化", command=self.minimize).pack(side="left")
        ttk.Label(controls, textvariable=self.status, foreground="#805000", wraplength=380).pack(side="left", padx=8)
        for item in (self.qstate, self.mstate, self.dstate, self.public_status, self.activity):
            ttk.Label(pane, textvariable=item, wraplength=650).grid(sticky="w")
        self.reopen = ttk.Checkbutton(pane, text="下一次启动 Dorothy 时恢复本次绑定、私信与已核准的公开动作",
                                      variable=self.resume, command=self.resume_changed)
        self.reopen.grid(sticky="w", pady=(3, 0))
        ttk.Label(pane, text="V5F 私信只在本地表达。最小化继续值守，关闭退出，停止撤销恢复许可。",
                  foreground="#496661").grid(sticky="w", pady=(4, 0))

    def show(self, text):
        self.out.configure(state="normal")
        self.out.delete("1.0", "end")
        self.out.insert("1.0", text)
        self.out.configure(state="disabled")

    def clear(self):
        self.query.set("")
        self.show("")
        self.action_list.delete(0, "end")
        self.actions = []

    def minimize(self):
        self.clear()
        self.root.iconify()

    def matches(self):
        return (self.current and self.current.binding == (self.saved.get("uid"), self.saved.get("contact"))
                and self.saved.get("root", str(self.local.resolve())) == str(self.local.resolve()))

    def restore(self):
        data = self.saved if self.matches() else {}
        data = {**data.get("inactive", {}), **data}
        self.resume.set(data.get("resume") is True and data.get("consent") == "V5F"
                        and (self.folder / "v5f.resume").is_file())
        for k, var in self.fields.items():
            value = data.get(k, PORTS.get(k, ""))
            if k in ("path", "caption"):
                value = data.get("work", {}).get(k, "")
            if k in ("dy_expiry", "pub_expiry") and value:
                value = datetime.fromtimestamp(value).strftime(CLOCK)
            var.set(str(value))
        self.set_lines(data.get("comment_lines", []))
        for switch in (self.qq, self.dy, self.dm, self.qq_reply, self.dy_reply,
                       *self.public.values(), self.original):
            switch.set(False)

    def set_lines(self, lines):
        self.lines.configure(state="normal")
        self.lines.delete("1.0", "end")
        self.lines.insert("1.0", "\n".join(lines))

    def load_lines(self):
        binding = self.current.binding if self.current else None
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("UTF-8 文本", "*.txt")])
        if path:
            try:
                selected = public_watch.comments(Path(path))
                hub.require(self.ready().binding == binding and not self.live)
                self.set_lines(selected)
                self.status.set("已导入候选原句，请逐条检查")
            except Exception:
                self.status.set("请检查 UTF-8 评论文件及内容")

    def choose_work(self):
        binding = self.current.binding if self.current else None
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("原创视频", "*.mp4")])
        if path and not self.live and self.current and self.current.binding == binding:
            self.fields["path"].set(path)
            self.original.set(False)

    def resume_changed(self):
        # Enabling is applied only after a new start and permission confirmation.
        if not self.resume.get() and self.saved.get("resume"):
            try:
                self.saved["resume"] = False
                save(self.file, self.saved)
                self.status.set("已关闭下次恢复")
            except Exception:
                self.status.set("未能保存恢复设置，请检查目录")

    def prune(self):
        try:
            self.ledger.prune()
        except Exception:
            self.stop()
            self.status.set("暂存维护异常，值守已停止")
        self.root.after(3600000, self.prune)

    def controls(self):
        busy = self.live is not None or self.worker is not None
        for form in self.forms:
            for widget in form.winfo_children():
                if widget is self.lines:
                    widget.configure(state="disabled" if busy else "normal")
                else:
                    widget.state(["disabled" if busy else "!disabled"])
        self.begin.state(["disabled" if busy or not self.current or self.current.asleep else "!disabled"])
        self.reopen.state(["disabled" if busy and not self.resume.get() else "!disabled"])

    def tick(self):
        try:
            current = hub.state(self.local)
        except Exception:
            current = None
        before = self.current
        self.current = current
        if not current or not before or current.binding != before.binding:
            if before:
                self.stop()
                self.status.set("绑定变动或档案忙 · 已停止")
            if current or before:
                self.restore()
            self.clear()
        if current:
            if current.asleep:
                self.clear()
            mode = "睡眠 · 暂停查阅与浏览" if current.asleep else f"精力 {current.energy:.0%}"
            self.summary.set(f"桌面同步   {current.name[:20]}   /   {current.label[:20]}   ·   {current.turns} 轮   ·   {mode}")
        else:
            self.summary.set("未读到桌面档案，请先启动 Dorothy 创建个体。")
        if self.worker and not self.worker.is_alive():
            self.worker = None
        while not self.messages.empty():
            session, target, text = self.messages.get()
            if session is self.live:
                target.set(text)
        if self.live and time.monotonic() >= self.next_pulse:
            try:
                self.refresh()
            except Exception:
                self.stop()
                self.status.set("未能续期值守，已停止")
        self.controls()
        self.root.after(1000, self.tick)

    def refresh(self):
        self.live.pulse()
        self.next_pulse = time.monotonic() + 3
        self.activity.set(self.live.summary())
        if self.saved.get("dy_reply") and self.saved["dy_expiry"] <= time.time() + 60:
            self.mstate.set("抖音私信   ·   回复授权已到期或即将到期，请停止值守后更新令牌与期限")
        if "publish" in self.saved.get("public_actions", ()) and self.saved["pub_expiry"] <= time.time() + 60:
            self.public_status.set("作品发布授权已到期或即将到期，请停止值守后更新发布令牌")

    def ready(self):
        state = hub.state(self.local)
        hub.require(self.current and self.current.binding == state.binding and not state.asleep)
        return state

    def profile(self, state):
        dy = self.fields["douyin"].get().strip()
        hub.require(re.fullmatch("[a-zA-Z0-9_.-]{1,64}", dy))
        return self.folder / ("browser-" + hub.digest(self.key, "browser", state.uid, dy)[:24])

    def run(self, fn):
        self.worker = threading.Thread(target=fn, daemon=True)
        self.worker.start()
        self.controls()

    def login(self):
        if self.worker or self.live:
            return
        try:
            profile = self.profile(self.ready())
        except Exception:
            self.status.set("请核对桌面状态与抖音号")
            return
        self.status.set("扫码后请关闭独立浏览器")
        def task():
            try:
                douyin_source.login(profile)
                msg = "窗口已关闭 · 开启后核验"
            except Exception:
                msg = "扫码未完成，请检查 Edge 和 Playwright"
            self.messages.put((None, self.status, msg))
        self.run(task)

    def selection(self, current, resuming=False):
        data = dict(key=self.key.hex(), uid=current.uid, contact=current.contact, resume=self.resume.get(),
                    lease=secrets.token_hex(16), root=str(self.local.resolve()), consent="V5F",
                    watch=self.dy.get(), qq_reply=self.qq_reply.get(), dy_reply=self.dy_reply.get())
        used = set()

        def take(key, name, pattern=None):
            value = self.fields[key].get().strip()
            if not value or (pattern and not re.fullmatch(pattern, value)):
                raise SetupError("请核对" + name)
            if key in PORTS:
                if not re.fullmatch(r"[1-9][0-9]{3,4}", value) or not 1024 <= int(value) <= 65535:
                    raise SetupError("端口范围：1024 到 65535")
                if value in used:
                    raise SetupError("上报、回调、API 端口须互不相同")
                used.add(value)
            data[key] = value

        if data["qq_reply"] and not self.qq.get():
            raise SetupError("请先勾选接收 QQ 好友私信")
        if data["dy_reply"] and not self.dm.get():
            raise SetupError("请先勾选接收抖音私信")
        actions = data["public_actions"] = sorted(k for k, flag in self.public.items() if flag.get())
        if set(actions).difference({"publish"}) and not data["watch"]:
            raise SetupError("点赞、关注、评论须先启用抖音观看")
        if not (self.qq.get() or self.dm.get() or data["watch"] or actions):
            raise SetupError("请至少选择一个渠道")
        if self.qq.get():
            take("qq", "她的 QQ", r"[1-9][0-9]{0,18}")
            take("peer", "唯一好友 QQ", r"[1-9][0-9]{0,18}")
            if data["qq"] == data["peer"]:
                raise SetupError("QQ 两端不能是同一账号")
            take("port", "上报端口")
            take("secret", "签名密钥")
            if len(data["secret"].encode()) < 16:
                raise SetupError("QQ 签名密钥至少 16 字节")
            if data["qq_reply"]:
                take("qq_api", "OneBot API 端口")
                take("qq_token", "OneBot 访问令牌", r"[!-~]{1,512}")
                data["qq_api"] = int(data["qq_api"])
        if self.dm.get() or data["watch"] or actions:
            take("douyin", "她的抖音号", r"[a-zA-Z0-9_.-]{1,64}")
        if self.dm.get():
            for key, label in (("dy_client", "Client Key"), ("dy_owner", "她的 open_id"),
                               ("dy_peer", "对方 open_id")):
                # Both the callback ID and the sender's Grant.valid must accept the owner.
                take(key, label, r"[\w-]{6,160}" if key == "dy_owner" else r"[a-zA-Z0-9_.-]{1,128}")
            if not re.fullmatch(r"[a-zA-Z0-9_-]{6,128}", data["dy_owner"]):
                raise SetupError("她的 open_id 应为 6–128 位英文、数字、下划线或连字符")
            if data["dy_owner"] == data["dy_peer"]:
                raise SetupError("抖音两端不能是同一账号")
            take("dy_secret", "Client Secret", r"[!-~]{1,1024}")
            take("dy_port", "抖音回调端口")
            if data["dy_reply"]:
                take("dy_token", "抖音授权令牌", r"[!-~]{10,4096}")
                try:
                    when = datetime.strptime(self.fields["dy_expiry"].get().strip(), CLOCK)
                    expires = int(when.timestamp())
                except (ValueError, OverflowError, OSError):
                    raise SetupError("请输入本地时间，例如 2030-01-01 12:00") from None
                if expires <= time.time() + 60:
                    raise SetupError("请更新抖音授权后再启用回复")
                data["dy_expiry"] = expires
        if actions:
            data["public_consent"] = "V5F.1"
        if "comment" in actions:
            try:
                # Never reread a text file during resume, only the approved DPAPI snapshot.
                raw = ("\n".join(self.saved["comment_lines"]) if resuming else self.lines.get("1.0", "end-1c"))
                data["comment_lines"] = public_watch.comments(raw)
                hub.require(data["comment_lines"])
            except Exception:
                raise SetupError("请检查评论候选句：仅限本人允许公开的原句") from None
        if "publish" in actions:
            if not self.original.get():
                raise SetupError("请先确认原创和公开授权")
            take("pub_owner", "发布 open_id", r"[A-Za-z0-9_-]{6,160}")
            take("pub_token", "发布用户 OAuth 令牌", r"(?!bus_act\.|clt\.)[!-~]{10,4096}")
            try:
                expires = int(datetime.strptime(self.fields["pub_expiry"].get().strip(), CLOCK).timestamp())
                hub.require(expires > time.time() + 60)
                data["pub_expiry"] = expires
            except Exception:
                raise SetupError("请核对发布令牌到期时间（年-月-日 时:分）") from None
            try:
                path = Path(self.fields["path"].get().strip())
                data["work"] = public_watch.approve(path, self.fields["caption"].get().strip())
                if resuming:
                    hub.require(data["work"] == self.saved["work"])
            except Exception:
                raise SetupError("请核对原创 MP4 文件、标题和摘要") from None
        return data

    def approve_public(self, data):
        actions = data["public_actions"]
        if not actions:
            return True
        note = ("抖音专号：" + data["douyin"] + "\n允许真实执行：" +
                "、".join(PUBLIC[action] for action in actions))
        if "comment" in actions:
            note += (f"\n评论：仅使用已审阅的 {len(data['comment_lines'])} 条原句，"
                     "我有权公开这些内容。")
        if "publish" in actions:
            work = data["work"]
            note += (f"\n发布 open_id：{data['pub_owner']}\n原创作品：{Path(work['path']).name}"
                     f"\n标题：{work['caption']}\nSHA-256：{work['sha']}\n"
                     "确认此授权对应该专号，持有作品全部权利并允许公开发布。")
        if data["resume"]:
            note += "\n下次启动允许恢复相同权限、相同素材和评论快照。"
        return messagebox.askyesno("确认公开动作授权", note + "\n\n确认授权自动执行以上操作吗？",
                                   parent=self.root, default="no")

    def approve(self, data, current):
        bindings, replies = [], []
        if data.get("qq"):
            bindings.append(f"QQ：{data['qq']} → {data['peer']}")
            if data["qq_reply"]:
                replies.append("QQ")
        if data.get("dy_peer"):
            bindings.append(f"抖音：{data['douyin']}（{data['dy_owner']}）→ {data['dy_peer']}")
            if data["dy_reply"]:
                replies.append("抖音")
        if not replies and len(bindings) < 2:
            return True
        note = (f"桌面个体：{current.name}\n当前联系人：{current.label}\n\n" +
                "\n".join(bindings) + "\n\n请确认各渠道对方就是上面同一个联系人。")
        if replies:
            note += ("\n\n同时授权通过 " + "、".join(replies) +
                     " 真实发送自动私信回复，并将确认的对话写入此桌面个体。"
                     "抖音回复须持有对应应用和专号的私信授权。")
        if data["resume"]:
            note += "\n\n允许下次启动桌面时恢复本次绑定与权限，直至停止值守或关闭恢复。"
        note += "\n\n确认吗？"
        return messagebox.askyesno("核对联系人与私信权限", note, parent=self.root, default="no")

    def start(self, resuming=False, warnings=()):
        if self.worker or self.live:
            return
        try:
            current = self.ready()
            self.degraded = False
            if resuming and self.dy_reply.get() and self.saved.get("dy_expiry", 0) <= time.time()+60:
                self.dy_reply.set(False)
                warnings += ("抖音回复授权已到期或即将到期，暂时只接收；请更新授权",)
            if resuming and self.dy.get() and not (self.profile(current) / "browser").is_dir():
                self.dy.set(False)
                warnings += ("抖音观看需重新扫码",)
            if resuming:
                if not self.dy.get():
                    for key in ("like", "follow", "comment"):
                        self.public[key].set(False)
                if self.public["comment"].get():
                    try:
                        lines = self.saved["comment_lines"]
                        hub.require(lines and public_watch.comments("\n".join(lines)) == lines)
                    except Exception:
                        self.public["comment"].set(False)
                        warnings += ("评论候选已失效，请重新核对",)
                if self.public["publish"].get():
                    try:
                        hub.require(self.saved["pub_expiry"] > time.time()+60)
                        work = self.saved["work"]
                        hub.require(public_watch.approve(Path(work["path"]), work["caption"]) == work)
                    except Exception:
                        self.public["publish"].set(False)
                        self.original.set(False)
                        warnings += ("发布已关闭：请重新核对授权和作品",)
                        # Invalidate the old approval even when publication was the only channel.
                        self.saved["public_actions"] = [k for k in self.saved["public_actions"] if k != "publish"]
                        if not (self.saved.get("watch") or self.saved.get("qq") or self.saved.get("dy_peer")):
                            self.resume.set(False)
                            self.saved["resume"] = False
                        save(self.file, self.saved)
            if warnings and not any(x.get() for x in (self.qq, self.dm, self.dy, self.public["publish"])):
                raise SetupError("未恢复：" + "；".join(warnings))
            data = self.selection(current, resuming)
            profile = None
            if data["watch"]:
                profile = self.profile(current)
                if not (profile / "browser").is_dir():
                    raise SetupError("请先扫码；仅接收抖音私信可取消观看")
            if resuming:
                if (not data["resume"] or not (self.folder / "v5f.resume").is_file() or not self.matches()
                        or not set(data["public_actions"]).issubset(self.saved.get("public_actions", ()))
                        or any(value != self.saved.get(key)
                               and not (key in ("watch", "dy_reply", "qq_reply") and value is False)
                               for key, value in data.items() if key not in ("lease", "public_actions"))):
                    raise SetupError("未恢复：请重新核对绑定和授权")
                # A degraded start cannot erase the user's previous connection details.
                # Inactive settings populate fields only, never the agent's permissions.
                old = {**self.saved.get("inactive", {}), **self.saved}
                inactive = {k: old[k] for k in (*self.fields, "comment_lines", "work")
                            if k in old and k not in data}
                if inactive:
                    data["inactive"] = inactive
            elif not self.approve(data, current) or not self.approve_public(data):
                self.status.set("已取消 · 未开启新值守")
                return
            # The consent dialog runs a nested Tk event loop: re-check the desktop before binding.
            hub.require(self.ready().binding == current.binding)
            active = hub.Hub(self.local, self.ledger, data)
            self.live = active
            if active.qq:
                def incoming(*args):
                    active.incoming(*args)
                    self.messages.put((active, self.qstate, "QQ   ·   最近收到有效上报 " + datetime.now().strftime("%H:%M:%S")))
                try:
                    self.server = qq_source.serve(int(data["port"]), active.qq, [active.peer],
                                                  data["secret"].encode(), incoming)
                except OSError:
                    if not resuming:
                        raise
                    self.stop(disable=False)
                    self.qq.set(False)
                    self.qq_reply.set(False)
                    return self.start(True, warnings + ("QQ 上报端口不可用",))
                self.qstate.set("QQ   ·   本机监听 127.0.0.1:" + data["port"] +
                                (" · 已授权回复" if data["qq_reply"] else " · 只接收"))
            else:
                self.qstate.set("QQ   ·   未开启")
            if data.get("dy_peer"):
                try:
                    self.dm_server = dy_inbox.serve(int(data["dy_port"]), data["dy_client"],
                                                     data["dy_secret"].encode(), data["dy_owner"],
                                                     data["dy_peer"], active.verified_dm)
                except OSError:
                    if not resuming:
                        raise
                    self.stop(disable=False)
                    self.dm.set(False)
                    self.dy_reply.set(False)
                    return self.start(True, warnings + ("抖音回调端口不可用",))
                self.mstate.set("抖音私信   ·   本机监听 127.0.0.1:" + data["dy_port"] +
                                dy_inbox.PATH + (" · 已授权回复" if data["dy_reply"] else " · 只接收"))
            else:
                self.mstate.set("抖音私信   ·   未开启")
            save(self.file, data)
            self.saved = data
            self.refresh()
            self.public_status.set("公开授权   ·   " + ("、".join(PUBLIC[a] for a in data["public_actions"]) or "未开启"))
            if data["watch"] or data["public_actions"]:
                self.dstate.set("抖音   ·   等待精力与额度")
                def report(text):
                    if "核对登录" in text:
                        text += "；登录过期请停止值守后重新扫码"
                    self.messages.put((active, self.dstate, "抖音   ·   " + text))
                def monitor():
                    try:
                        if data["public_actions"]:
                            public_watch.run(active, profile, data, report)
                        else:
                            active.monitor(profile, report)
                    except Exception:
                        report("监测中止，请检查环境")
                self.run(monitor)
            else:
                self.dstate.set("抖音观看   ·   未开启")
            self.degraded = bool(warnings)
            self.status.set("部分恢复：" + "；".join(warnings) if warnings else "值守中 · 最小化可保持运行")
            self.controls()
        except SetupError as exc:
            self.status.set(str(exc))
        except Exception:
            self.stop()
            self.status.set("开启失败，请检查档案、端口和渠道设置")

    def stop(self, disable=True):
        self.clear()
        issue = False
        if self.live:
            try:
                self.live.disarm()
            except Exception:
                issue = True
            self.live.stop.set()
            self.live = None
        for server in (self.server, self.dm_server):
            if server:
                try:
                    server.shutdown()
                except Exception:
                    issue = True
                try:
                    server.server_close()
                except Exception:
                    issue = True
        self.server = self.dm_server = None
        self.status.set("已停止" if not issue else "清理异常，请核对值守状态")
        self.qstate.set("QQ   ·   关闭")
        self.mstate.set("抖音私信   ·   关闭")
        self.dstate.set("抖音观看   ·   关闭")
        self.activity.set("")
        self.public_status.set("")
        self.controls()
        if disable:
            self.resume.set(False)
        if disable and (self.saved.get("resume") or (self.folder / "v5f.resume").exists()):
            self.saved["resume"] = False
            try:
                save(self.file, self.saved)
            except Exception:
                self.status.set("已停，未能保存恢复设置")

    def close(self):
        self.stop(disable=False)
        self.root.destroy()

    def history(self):
        self.show("")
        try:
            rows = hub.desktop_rows(self.local, self.ready(), self.query.get())
            self.show("\n\n".join(f"{datetime.fromtimestamp(ts):%Y-%m-%d}   #{i}   {text}"
                                  for ts, i, text in rows) or "没有匹配的原话")
        except Exception:
            self.status.set("请核对档案，查询限 80 字")

    def recent(self):
        self.clear()
        try:
            self.ready()
            hub.require(self.live)
            rows, counts = self.live.recent()
            summary = "  ".join(f"{k} {n}" for k, n in counts.items()) or "暂无统计"
            self.show("今日（UTC）   " + summary + "\n\n" +
                      "\n\n".join(f"{datetime.fromtimestamp(ts):%m-%d %H:%M}   {kind}   {text}"
                                   for ts, kind, text in rows))
        except Exception:
            self.status.set("请先唤醒并开启值守")

    def public_session(self):
        active = self.live
        hub.require(active and active.dy and self.ready().binding == active.binding)
        return active

    def load_actions(self):
        self.action_list.delete(0, "end")
        self.actions = []
        try:
            active = self.public_session()
            for key, label in public_watch.history(active):
                self.actions.append((active, key))
                self.action_list.insert("end", label)
            if not self.actions:
                self.status.set("当前专号尚无可反馈的公开记录")
        except Exception:
            self.status.set("请先唤醒并开启抖音值守")

    def action_detail(self):
        try:
            index, = self.action_list.curselection()
            active, key = self.actions[index]
            hub.require(active is self.public_session())
            detail = public_watch.detail(active, key)
            hub.require(active is self.public_session() and isinstance(detail, str))
            # A read-only transient: never copy the subtitle to settings, logs or feedback.
            dialog = tk.Toplevel(self.root)
            dialog.withdraw()
            dialog.title("本地依据 · 仅供核对")
            dialog.transient(self.root)
            body = ScrolledText(dialog, wrap="word", width=56, height=12, padx=9, pady=8)
            body.insert("1.0", detail)
            body.configure(state="disabled")
            body.pack(fill="both", expand=True)

            def close():
                if dialog.winfo_exists():
                    body.configure(state="normal")
                    body.delete("1.0", "end")
                    dialog.destroy()

            def check():
                if not dialog.winfo_exists():
                    return
                if (self.live is not active or not self.current or self.current.asleep
                        or self.current.binding != active.binding or self.root.state() == "iconic"):
                    close()
                    return
                dialog.after(500, check)

            ttk.Button(dialog, text="关闭并清除", command=close).pack(pady=5)
            dialog.protocol("WM_DELETE_WINDOW", close)
            dialog.bind("<Escape>", lambda _: close())
            dialog.deiconify()
            dialog.grab_set()
            dialog.after(500, check)
            dialog.after(60000, close)
        except Exception:
            self.status.set("请刷新后选择记录，并确认已唤醒")

    def feedback(self, score):
        try:
            index, = self.action_list.curselection()
            active, key = self.actions[index]
            hub.require(active is self.public_session() and score in (-1, 1))
            label = self.action_list.get(index)
            prompt = "合适" if score > 0 else "不合适"
            if not messagebox.askyesno("一次性反馈", f"{label}\n\n确认反馈「{prompt}」？每条只能反馈一次。",
                                       parent=self.root, default="no"):
                return
            hub.require(active is self.public_session() and (key, label) in public_watch.history(active))
            ok = public_watch.feedback(active, key, score)
            self.load_actions()
            self.status.set("已记录本次反馈" if ok else "记录已处理或已失效")
        except Exception:
            self.status.set("请刷新后选择一条尚未反馈的记录")

    def review_public(self):
        try:
            active = self.public_session()
            items = public_watch.pending(active)
            if not items:
                self.status.set("当前专号没有待核对的公开回执")
                return
            lines = "\n".join(f"{PUBLIC.get(kind, '公开操作')}  ·  {datetime.fromtimestamp(ts):%Y-%m-%d %H:%M:%S}"
                              for _, kind, ts in items)
            note = (f"专号：{active.dy}\n{lines}\n\n请先在抖音核实结果。确认关闭以上待核对项？"
                    "不会重试、撤回或补写。")
            if not messagebox.askyesno("核对公开回执", note, parent=self.root, default="no"):
                return
            hub.require(active is self.public_session() and public_watch.pending(active) == items)
            public_watch.dismiss(active, items)
            self.status.set("已关闭待核对项，未重试或补写")
        except Exception:
            self.status.set("请核对当前专号，待操作结束后再试")

    def review(self):
        self.clear()
        active = self.live
        try:
            binding = self.ready().binding
            hub.require(active and active.binding == binding)
            items = active.review_items()
            if not items:
                self.show("当前绑定没有待核对回执。")
                return
            # Do not include internal receipts or personal text in the confirmation.
            names = {"qq": "QQ", "dy": "抖音私信", "dy_dm": "抖音私信", "抖音私信": "抖音私信"}
            lines = "\n".join(f"{names.get(kind, '私信')}  ·  {datetime.fromtimestamp(ts):%Y-%m-%d %H:%M:%S}"
                              for _, kind, ts in items)
            self.show(f"待核对 {len(items)} 条：\n" + lines)
            note = (lines + "\n\n请先在对应平台核对是否已发送。确认放弃以上 " + str(len(items)) +
                    " 条的同步和重发？此操作不撤回已发送的消息，也不会补写桌面记忆。")
            if not messagebox.askyesno("回执核对 · 放弃同步与重发", note, parent=self.root, default="no"):
                return
            hub.require(active is self.live and self.ready().binding == binding == active.binding)
            hub.require(items == active.review_items())
            active.dismiss(items)
            self.show(f"已放弃 {len(items)} 条的同步与重发，未发送任何消息。")
        except Exception:
            self.clear()
            self.status.set("请检查绑定和精力；发送中请等待 3 分钟后重新核对")

    def forget(self):
        self.clear()
        active = self.live
        if active and messagebox.askyesno("清除渠道暂存", "清除当前绑定渠道的暂存内容？保留去重凭据和计数，桌面记录不变。"):
            try:
                self.ready()
                hub.require(active is self.live)
                self.ledger.forget(active.scopes.values())
                self.show("暂存内容已清除")
            except Exception:
                self.status.set("档案已改变，请重新核对")


def self_test(root):
    from unittest.mock import patch
    from dataclasses import replace
    root.withdraw()
    state = hub.State("0"*32, 1, "合成个体", "合成对话者", 3, False, .8)
    with (tempfile.TemporaryDirectory() as tmp,
          patch.object(hub, "state", return_value=state) as read,
          patch.object(qq_source, "serve") as serve,
          patch.object(dy_inbox, "serve") as incoming,
          patch.object(messagebox, "askyesno", return_value=False) as confirm,
          patch.object(douyin_source, "login") as login,
          patch.object(hub.Hub, "monitor") as monitor):
        base = Path(tmp).resolve()
        panel = Panel(root, base, base)
        root.update_idletasks()
        assert not panel.live and not serve.called
        panel.qq.set(True)
        for k, v in dict(qq="10001", peer="10002", secret="synthetic-key-12345").items():
            panel.fields[k].set(v)
        panel.start()
        assert serve.called and panel.live
        assert not incoming.called and not confirm.called
        assert panel.saved["root"] == str(base / "local") and len(panel.saved["lease"]) == 32
        assert "qq_token" not in panel.saved and not panel.saved["qq_reply"]
        assert panel.live.alive.read_text("ascii") == panel.saved["lease"]
        with patch.object(hub, "desktop_rows", return_value=[(1, 1, "虚构原话")]):
            panel.history()
        assert "虚构原话" in panel.out.get("1.0", "end")
        read.return_value = replace(state, asleep=True)
        panel.tick()
        assert not panel.out.get("1.0", "end").strip()
        read.return_value = replace(state, contact=2)
        panel.tick()
        assert panel.live is None and not panel.fields["secret"].get()
        assert b"synthetic-key" not in panel.file.read_bytes()
        assert serve.return_value.shutdown.called and not (base / "v5f.active").exists()
        panel.dm.set(True)
        for k, v in dict(douyin="test_handle", dy_client="test_client", dy_owner="owner_test",
                         dy_peer="peer_test", dy_secret="synthetic-secret").items():
            panel.fields[k].set(v)
        panel.start()
        assert panel.live and not panel.live.watching and "dy_token" not in panel.saved
        assert not login.called and not monitor.called
        assert incoming.call_args.args[-1] == panel.live.verified_dm
        panel.stop()
        assert incoming.return_value.server_close.called and not panel.saved["resume"]
        panel.qq.set(True)
        panel.qq_reply.set(True)
        panel.dy_reply.set(True)
        for k, v in dict(qq="10001", peer="10002", secret="synthetic-key-12345",
                         qq_token="synthetic-api", dy_token="synthetic-grant",
                         dy_expiry="2000-01-01 12:00").items():
            panel.fields[k].set(v)
        panel.start()
        assert not panel.live and not confirm.called
        panel.fields["dy_expiry"].set(datetime.fromtimestamp(time.time()+3600).strftime(CLOCK))
        panel.start()
        assert not panel.live and confirm.call_count == 1
        confirm.return_value = True
        panel.resume.set(True)
        panel.start()
        assert panel.live and panel.live.permissions == {"qq", "dy"} and confirm.call_count == 2
        assert (base / "v5f.resume").read_bytes() == b""
        assert b"synthetic-grant" not in panel.file.read_bytes()
        lease = panel.saved["lease"]
        panel.stop(disable=False)
        panel.restore()
        panel.qq.set(True)
        panel.dm.set(True)
        panel.dy_reply.set(True)
        panel.qq_reply.set(True)
        panel.start(resuming=True)
        assert panel.live and panel.saved["lease"] != lease and confirm.call_count == 2
        items = (("internal-key", "qq", 10000), ("opaque-id", "抖音私信", 10001))
        with (patch.object(panel.live, "review_items", return_value=items),
              patch.object(panel.live, "dismiss") as dismiss):
            confirm.return_value = False
            panel.review()
            note = confirm.call_args.args[1]
            assert "QQ" in note and "抖音私信" in note and "internal-key" not in note
            assert "opaque-id" not in panel.out.get("1.0", "end") and not dismiss.called
            def switched(*args, **kwargs):
                read.return_value = replace(state, contact=3)
                return True
            confirm.side_effect = switched
            panel.review()
            assert not dismiss.called
            read.return_value = replace(state, contact=2)
            confirm.side_effect = None
            confirm.return_value = True
            panel.review()
            dismiss.assert_called_once_with(items)
        panel.stop(disable=False)
        panel.saved.update(watch=True, dy_expiry=int(time.time()) - 60)
        panel.dy.set(True)
        panel.start(resuming=True)
        assert panel.live and panel.degraded and panel.live.permissions == {"qq"}
        assert panel.dm_server and not monitor.called and not panel.saved["watch"]
        assert "dy_token" not in panel.saved and "扫码" in panel.status.get()
        panel.stop(disable=False)
        incoming.side_effect = OSError()
        panel.start(resuming=True)
        assert panel.live and panel.server and not panel.dm_server and panel.degraded
        assert panel.live.permissions == {"qq"} and "dy_peer" not in panel.saved
        panel.resume.set(False)
        panel.resume_changed()
        assert not panel.saved["resume"] and not (base / "v5f.resume").exists()
        panel.stop()
        assert not (base / "v5f.active").exists()
        panel.start(resuming=True)
        assert not panel.live
        public_test(panel, base, confirm, monitor)
        panel.close()
    print("Isolated Tk panel OK: QQ, DM-only, expiry, consent, DPAPI, sleep, switch, lease, resume, stop, degradation, receipt review")


def public_test(panel, base, confirm, monitor):
    from unittest.mock import patch
    import hashlib

    def approved(path, caption):
        return dict(path=str(path), caption=caption, sha=hashlib.sha256(path.read_bytes()).hexdigest())

    items = (("private-operation-id", "like", 1000),)
    with (patch.object(public_watch, "run") as run,
          patch.object(panel, "run", side_effect=lambda task: task()),
          patch.object(public_watch, "approve", side_effect=approved),
          patch.object(public_watch, "comments", side_effect=lambda text: text.splitlines()),
          patch.object(public_watch, "history", return_value=[("opaque", "本地预演 · 点赞")]),
          patch.object(public_watch, "feedback", return_value=True) as record,
          patch.object(public_watch, "pending", return_value=items),
          patch.object(public_watch, "dismiss") as dismiss):
        panel.restore()
        assert not any(v.get() for v in panel.public.values())
        panel.public["like"].set(True)
        panel.start()
        assert not panel.live
        panel.public["like"].set(False)
        panel.public["publish"].set(True)
        panel.resume.set(True)
        path = base / "合成测试.mp4"
        path.write_bytes(b"synthetic")
        for k, v in dict(douyin="test_handle", pub_owner="synthetic-owner", path=str(path),
                         caption="测试", pub_token="synthetic-publish",
                         pub_expiry=datetime.fromtimestamp(time.time()+3600).strftime(CLOCK)).items():
            panel.fields[k].set(v)
        panel.start()
        assert not panel.live
        panel.original.set(True)
        confirm.return_value = False
        panel.start()
        assert not run.called and not panel.live
        confirm.return_value = True
        panel.start()
        assert panel.live and run.call_args.args[1] is None and not monitor.called
        assert panel.saved["public_actions"] == ["publish"] and "dy_token" not in panel.saved
        assert b"synthetic-publish" not in panel.file.read_bytes()
        panel.load_actions()
        panel.action_list.selection_set(0)
        panel.feedback(+1)
        record.assert_called_once_with(panel.live, "opaque", +1)
        confirm.return_value = False
        panel.review_public()
        assert not dismiss.called and items[0][0] not in confirm.call_args.args[1]
        confirm.return_value = True
        panel.review_public()
        dismiss.assert_called_once_with(panel.live, items)
        panel.stop(disable=False)
        panel.start(resuming=True)
        assert panel.live and run.call_count == 2
        panel.stop(disable=False)
        path.write_bytes(b"changed")
        panel.start(resuming=True)
        assert not panel.live and run.call_count == 2 and "publish" not in panel.saved["public_actions"]
        assert not (base / "v5f.resume").exists()
        panel.resume.set(True)
        panel.dy.set(True)
        (panel.profile(panel.current) / "browser").mkdir(parents=True)
        for value in panel.public.values():
            value.set(True)
        panel.original.set(True)
        panel.set_lines(["窗台上有一盆薄荷。"])
        panel.start()
        assert panel.live and panel.saved["public_actions"] == sorted(PUBLIC)
        panel.stop(disable=False)
        panel.set_lines(["另一段内容"])
        panel.saved["pub_expiry"] = 1
        panel.start(resuming=True)
        assert panel.live and panel.saved["public_actions"] == ["comment", "follow", "like"]
        assert run.call_args.args[2]["comment_lines"] == ["窗台上有一盆薄荷。"]
        assert "pub_token" not in panel.saved and panel.saved["inactive"]["pub_owner"] == "synthetic-owner"
        panel.stop()
    print("Public panel OK: independent grants, deny, snapshot, resume, expiry, changed media, feedback, review")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("install", nargs="?", type=Path, default=HERE.parents[1] / "Dorothy")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    root = tk.Tk()
    if args.self_test:
        return self_test(root)
    import msvcrt
    folder = Path(os.environ["LOCALAPPDATA"]) / "DorothyChannelsPilot" / "v1"
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "instance.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            Panel(root, args.install.resolve(), folder, args.resume)
        except Exception:
            root.withdraw()
            messagebox.showerror("Dorothy", "请检查是否已打开值守窗口，或当前 Windows 用户的本地配置是否可读。")
            root.destroy()
            return
        root.mainloop()


if __name__ == "__main__":
    main()
