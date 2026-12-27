"""Local machine controls, separate from the individual, prompts and account grants."""
from dataclasses import asdict, dataclass
import ctypes
import json
import os
from pathlib import Path
import re
import tempfile
import time


def path():
    return Path(os.environ["LOCALAPPDATA"])/"DorothyChannelsPilot"/"maintenance.json"


def minute(s):
    if type(s) is not str or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",s):
        raise ValueError("请按 24 小时制填写时间，如 08:30")
    return int(s[:2])*60+int(s[-2:])


@dataclass(frozen=True)
class Policy:
    auto: bool=False
    mode: str="normal"
    start: str="00:00"
    end: str="00:00"
    idle: int=10
    disk: int=2
    vram: int=6

    def __post_init__(self):
        if self.mode not in ("normal","idle","pause") or type(self.auto) is not bool:
            raise ValueError("请选择调度模式")
        minute(self.start)
        minute(self.end)
        for n,lo,hi,name in ((self.idle,1,240,"空闲分钟"),(self.disk,2,1024,"档案盘空间"),
                             (self.vram,6,256,"空闲显存")):
            if type(n) is not int or not lo<=n<=hi:
                raise ValueError(f"{name}范围 {lo} – {hi}")


def load(file=None):
    target=file or path()
    try:
        with target.open("rb") as fp:
            raw=fp.read(4097)
        if len(raw)>4096:
            raise ValueError
        data=json.loads(raw)
        if type(data) is not dict or data.keys()!=asdict(Policy()).keys():
            raise ValueError
        return Policy(**data)
    except FileNotFoundError:
        return Policy()
    except (OSError,TypeError,ValueError,RecursionError):
        raise ValueError("调度配置异常 · 新任务暂停，请在环境中心重新保存") from None


def save(policy,file=None):
    target=file or path()
    target.parent.mkdir(exist_ok=True)
    tmp=None
    try:
        with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=target.parent,delete=False) as f:
            tmp=Path(f.name)
            json.dump(asdict(policy),f)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(target)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def idle_seconds():
    class LastInput(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint32),("tick",ctypes.c_uint32)]
    stamp=LastInput()
    stamp.size=ctypes.sizeof(stamp)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(stamp)):
        return None
    return ((ctypes.windll.kernel32.GetTickCount()-stamp.tick)&0xffffffff)/1000


def wait_reason(policy,now=None,idle_fn=idle_seconds):
    """Admission control for new local renders. Never changes the behavior selector."""
    if policy.mode=="pause":
        return "已暂停新制片任务"
    a,b=minute(policy.start),minute(policy.end)
    t=time.localtime() if now is None else now
    n=t.tm_hour*60+t.tm_min
    if a!=b and not (a<=n<b if a<b else n>=a or n<b):
        return f"等待本机时段 {policy.start} – {policy.end}"
    if policy.mode=="idle":
        idle=idle_fn()
        if idle is None or idle<policy.idle*60:
            return f"等待电脑空闲 {policy.idle} 分钟"
    return ""
