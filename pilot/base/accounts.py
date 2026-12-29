"""多开：每个号只认自己的游戏窗口和自己的日志。

谁启动或先认到的游戏进程就登记给谁（logs/instances.json），别的号不会再认它。
自己的窗口没了就返回 0 等着，不去抢别人的。
各号的米米号写在 pilot/local.json 的 "uids"（{"main": "...", "alt": "..."}），不写也能用。
"""
import glob
import json
import os
import time
from typing import List, Optional, Tuple

from pilot.base import screens
from pilot.base.config import ROOT, load_local
from pilot.base.log_lines import login_uid
from pilot.base.stop import instance

GAME_EXES = {"nieo.exe", "nieo_breathe.exe"}
GAME_LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "nieo", "log")
LOGS_DIR = os.path.join(ROOT, "logs")
REGISTRY = os.path.join(LOGS_DIR, "instances.json")
LAUNCH_LOCK = os.path.join(LOGS_DIR, "launch.lock")

Window = Tuple[int, int, tuple]     # (hwnd, pid, rect)

_pinned_pid = 0                     # 本程序自己启动的游戏


def _process(pid: int):
    import win32api
    import win32con

    return win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)


def _process_name(pid: int) -> str:
    import win32process

    h = _process(pid)
    try:
        return os.path.basename(win32process.GetModuleFileNameEx(h, 0))
    finally:
        h.Close()


def _process_start(pid: int) -> float:
    import win32process

    h = _process(pid)
    try:
        return win32process.GetProcessTimes(h)["CreationTime"].timestamp()
    finally:
        h.Close()


def game_windows() -> List[Window]:
    """所有游戏主窗口，最小化的也算，它的 rect 是还原后的位置。"""
    import win32gui
    import win32process

    out = []

    def visit(h, _):
        try:
            if not win32gui.IsWindowVisible(h) or win32gui.GetParent(h):
                return True
            pid = win32process.GetWindowThreadProcessId(h)[1]
            if _process_name(pid).lower() not in GAME_EXES:
                return True
            r = win32gui.GetWindowPlacement(h)[4] if win32gui.IsIconic(h) else win32gui.GetWindowRect(h)
            if r[2] - r[0] >= 400 and r[3] - r[1] >= 300 and win32gui.GetWindowText(h) != "设置":
                out.append((h, pid, r))
        except Exception:
            pass    # 枚举途中窗口关掉了
        return True

    win32gui.EnumWindows(visit, None)
    return out


def registry() -> dict:
    """{号: 游戏进程号}"""
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            return {k: int(v) for k, v in json.load(f).items()}
    except (OSError, ValueError):
        return {}


def claim(pid: int) -> None:
    """把这个游戏进程登记给本号。"""
    reg = {k: v for k, v in registry().items() if v != pid}
    reg[instance()] = pid
    os.makedirs(LOGS_DIR, exist_ok=True)
    tmp = f"{REGISTRY}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(reg, f)
    os.replace(tmp, REGISTRY)


def pin_pid(pid: int) -> None:
    """本程序刚启动了这个游戏，以后优先认它。"""
    global _pinned_pid
    _pinned_pid = pid
    claim(pid)


def log_for_pid(pid: int) -> Optional[str]:
    """游戏每次启动都新建一个日志：取进程启动后 60 秒内最早创建的那个。"""
    try:
        started = _process_start(pid)
    except Exception:
        return None     # 进程已经没了
    best = None
    for path in glob.glob(os.path.join(GAME_LOG_DIR, "log-*.log")):
        # 用文件创建时间。文件名里的时间跟着时区走，改过系统时区就对不上
        delay = os.path.getctime(path) - started
        if -5 <= delay <= 60 and (best is None or delay < best[0]):
            best = (delay, path)
    return best[1] if best else None


def uid_of(pid: int) -> Optional[str]:
    """这个游戏里登录的是哪个米米号，没登录返回 None。"""
    path = log_for_pid(pid)
    if not path:
        return None
    uid = None
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            uid = login_uid(line) or uid
    return uid


def _choose(wins: List[Window]) -> Optional[Window]:
    """从所有游戏窗口里挑本号的，拿不准就返回 None。"""
    me = instance()
    by_pid = {w[1]: w for w in wins}
    reg = registry()
    for pid in (_pinned_pid, reg.get(me)):
        if pid in by_pid:
            return by_pid[pid]

    uids = load_local().get("uids", {})
    logged = {pid: uid_of(pid) for pid in by_pid}
    taken = {pid for who, pid in reg.items() if who != me}
    other_uids = {uid for who, uid in uids.items() if who != me}
    wins = [w for w in wins if w[1] not in taken and logged[w[1]] not in other_uids]
    mine = [w for w in wins if uids.get(me) and logged[w[1]] == uids[me]]
    if len(mine) == 1:
        return mine[0]

    displays = screens.monitors()
    my_screen = screens.slots_for(me, displays)[1]
    other_screens = {screens.slots_for(i, displays)[1] for i in screens.INSTANCES if i != me} - {my_screen}
    if len(wins) > 1:
        on_mine = [w for w in wins if screens.monitor_of(w[2], displays) == my_screen]
        if on_mine:
            return on_mine[0]
        if _pinned_pid:
            return None
    rest = [w for w in wins if screens.monitor_of(w[2], displays) not in other_screens]
    return rest[0] if len(rest) == 1 else None


def bound_hwnd() -> int:
    """本号的游戏窗口句柄，找不到返回 0。认到后登记。"""
    w = _choose(game_windows())
    if w is None:
        return 0
    if registry().get(instance()) != w[1]:
        claim(w[1])
    return w[0]


def instance_log() -> Optional[str]:
    """本号的游戏日志。多开时认不出就返回 None，绝不拿别的号的来用。"""
    wins = game_windows()
    hwnd = bound_hwnd() if wins else 0
    for w in wins:
        if w[0] == hwnd:
            path = log_for_pid(w[1])
            if path:
                return path
    if instance() != "main" or len({w[1] for w in wins}) > 1:
        return None
    files = glob.glob(os.path.join(GAME_LOG_DIR, "log-*.log"))
    return max(files, key=os.path.getctime) if files else None


class launch_lock:
    """同一时间只让一个号启动游戏，持有到新窗口放到自己屏上为止。锁超过 120 秒算残留。"""

    def __init__(self, timeout_s: float = 180.0):
        self.timeout_s = timeout_s
        self.held = False

    def __enter__(self):
        os.makedirs(LOGS_DIR, exist_ok=True)
        end = time.time() + self.timeout_s
        while True:
            try:
                fd = os.open(LAUNCH_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{instance()} {os.getpid()}".encode())
                os.close(fd)
                self.held = True
                return self
            except OSError:     # 锁被占着；Windows 上对方正在删时报的是 PermissionError
                self._drop_stale()
            if time.time() > end:
                raise TimeoutError(f"等 {self.timeout_s:.0f} 秒还没轮到启动游戏：{LAUNCH_LOCK}")
            time.sleep(0.5)

    @staticmethod
    def _drop_stale():
        try:
            if time.time() - os.path.getmtime(LAUNCH_LOCK) > 120:
                os.remove(LAUNCH_LOCK)
        except OSError:
            pass

    def __exit__(self, *exc):
        if self.held:
            try:
                os.remove(LAUNCH_LOCK)
            except OSError:
                pass
