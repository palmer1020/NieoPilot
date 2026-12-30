"""在后台开一个 python 命令，以后（包括本程序重启后）还能认出它、结束它。"""
import os
import subprocess
import sys
from typing import Optional

from pilot.base import accounts
from pilot.base.config import ROOT
from pilot.base.store import read_json, write_json

# 不弹黑窗口；自成一组，关掉排程时它不会跟着退
FLAGS = 0x08000000 | 0x00000200 if sys.platform == "win32" else 0


def started_at(pid: int) -> Optional[float]:
    """进程什么时候开的；已经没了返回 None。进程号会被重复使用，所以认进程要连时间一起比。"""
    import win32process

    try:
        h = accounts._process(pid)
    except Exception:
        return None
    try:
        if win32process.GetExitCodeProcess(h) != 259:       # 259 = 还在跑
            return None
        return win32process.GetProcessTimes(h)["CreationTime"].timestamp()
    finally:
        h.Close()


class Proc:
    """一个后台进程。code 只有本程序自己开的才知道。"""

    def __init__(self, pid: int, started: Optional[float], popen=None):
        self.pid, self.started, self.popen = pid, started, popen

    def alive(self) -> bool:
        if self.popen is not None:
            return self.popen.poll() is None
        return self.started is not None and started_at(self.pid) == self.started

    @property
    def code(self) -> Optional[int]:
        return self.popen.poll() if self.popen is not None else None

    def kill(self) -> None:
        """强制结束。先核对还是同一个进程。"""
        if not self.alive():
            return
        if self.popen is not None:
            self.popen.kill()
            return
        import win32api
        import win32con

        h = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, self.pid)
        try:
            win32api.TerminateProcess(h, 1)
        finally:
            h.Close()


def start(argv, inst: str, log_path: str) -> Proc:
    """python -m <argv>，输出写进 log_path。"""
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    env = dict(os.environ, NIEO_INSTANCE=inst, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    with open(log_path, "a", encoding="utf-8") as log:
        p = subprocess.Popen([sys.executable, "-u", "-m", *map(str, argv)], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                             stdout=log, stderr=subprocess.STDOUT, creationflags=FLAGS)
    return Proc(p.pid, started_at(p.pid) if sys.platform == "win32" else None, p)


def only_one(lock: str) -> bool:
    """同一件事只许开一份。已经有一份在跑返回 False，否则登记自己。"""
    d = read_json(lock)
    if d.get("started") and d.get("pid") != os.getpid() and started_at(d["pid"]) == d["started"]:
        return False
    write_json(lock, {"pid": os.getpid(), "started": started_at(os.getpid())})
    return True
