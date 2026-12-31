"""屏幕。每个号的游戏放在自己那块屏上。屏幕按左边的 x 从左到右数，从 0 开始。

哪个号用哪块屏可以写在 pilot/local.json，没写就按屏幕数量的默认规则：
{"screens": {"main": {"pilot": "\\\\\\\\.\\\\DISPLAY49", "game": "\\\\\\\\.\\\\DISPLAY1"}}}
"""
import time
from typing import List, Optional, Tuple

from pilot.base.config import load_local
from pilot.base.stop import instance

INSTANCES = ("main", "alt", "alt2", "alt3")


def monitors() -> List[dict]:
    """[{monitor, work, primary, device}]，从左到右。"""
    import win32api

    out = []
    for handle, _dc, _rect in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(handle)
        out.append({"monitor": info["Monitor"], "work": info["Work"],
                    "primary": bool(info["Flags"] & 1), "device": info.get("Device", "")})
    return sorted(out, key=lambda m: m["monitor"][0])


def default_slots(inst: str, n: int) -> Tuple[int, int]:
    """(Pilot 屏, 游戏屏)。8 块屏时大号 2、3，小号 4、5，小小号 6、7。"""
    last_two = (max(0, n - 2), n - 1)
    if inst == "alt":
        return (4, 5) if n >= 6 else last_two
    if inst == "alt2":
        return (4, 6) if n >= 7 else last_two
    if inst == "alt3":
        return (6, 7) if n >= 8 else last_two
    if n >= 4:
        return 2, 3
    if n == 3:
        return 1, 2
    return 0, n - 1


def slots_for(inst: str, displays: List[dict], local: Optional[dict] = None) -> Tuple[int, int]:
    local = load_local() if local is None else local
    want = local.get("screens", {}).get(inst, {})
    index = {d["device"]: i for i, d in enumerate(displays)}
    if want.get("pilot") in index and want.get("game") in index:
        return index[want["pilot"]], index[want["game"]]
    return default_slots(inst, len(displays))


def monitor_of(rect, displays: List[dict]) -> int:
    """窗口中心在第几块屏上，都不在返回 -1。"""
    cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
    for i, d in enumerate(displays):
        left, top, right, bottom = d["monitor"]
        if left <= cx < right and top <= cy < bottom:
            return i
    return -1


def bring_back(hwnd: int) -> None:
    """窗口被最小化时放回来。合上笔记本盖子、屏幕数量变了，系统都会把游戏最小化。"""
    import win32con
    import win32gui

    if not win32gui.IsIconic(hwnd):
        return
    if not maximize_game_on_right(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
    time.sleep(0.5)     # 等它重画


def maximize_game_on_right(hwnd: int) -> bool:
    """把游戏放到本号的游戏屏并最大化。只有一块屏时不动它。"""
    displays = monitors()
    if not hwnd or len(displays) < 2:
        return False
    _maximize_on(hwnd, displays[slots_for(instance(), displays)[1]])
    return True


def _maximize_on(hwnd: int, display: dict) -> None:
    import win32con
    import win32gui

    x1, y1, x2, y2 = display["work"]
    # 先还原再移动，最大化才会落在目标屏上
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    win32gui.SetWindowPos(hwnd, 0, x1 + 50, y1 + 50, max(400, (x2 - x1) // 2), max(300, (y2 - y1) // 2),
                          win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
    win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)


def _in_place(hwnd: int, i: int, displays: List[dict]) -> bool:
    """没最小化、最大化着、撑满第 i 块屏。"""
    import win32con
    import win32gui

    if win32gui.IsIconic(hwnd) or win32gui.GetWindowPlacement(hwnd)[1] != win32con.SW_SHOWMAXIMIZED:
        return False
    left, top, right, bottom = rect = win32gui.GetWindowRect(hwnd)
    x1, y1, x2, y2 = displays[i]["work"]
    return right - left >= 0.9 * (x2 - x1) and bottom - top >= 0.9 * (y2 - y1) and monitor_of(rect, displays) == i


_misses = {}        # {窗口: 连着几次没挪过去}


def enforce_layout(windows) -> List[str]:
    """布局守卫：windows 是 [(名字, 窗口, 第几块屏)]，不在自己那块屏上最大化的放回去。返回做了什么。

    连着两次挪不过去就不再挪，免得一直闪。只有一块屏时不动。
    """
    import win32con
    import win32gui

    displays, done = monitors(), []
    if len(displays) < 2:
        return done
    for name, hwnd, i in windows:
        if not hwnd or not win32gui.IsWindow(hwnd) or _misses.get(hwnd, 0) >= 2:
            continue
        if _in_place(hwnd, i, displays):
            _misses.pop(hwnd, None)
            continue
        _maximize_on(hwnd, displays[i])
        x1, y1, x2, y2 = displays[i]["work"]
        left, _top, right, _bottom = win32gui.GetWindowRect(hwnd)
        if right - left < 0.9 * (x2 - x1):      # Qt 的窗口偶尔最大化了没撑满，直接按整块屏摆
            win32gui.SetWindowPos(hwnd, 0, x1, y1, x2 - x1, y2 - y1, win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
        if monitor_of(win32gui.GetWindowRect(hwnd), displays) == i:
            _misses.pop(hwnd, None)
            done.append(f"{name}放回第 {i + 1} 块屏并最大化")
        else:
            _misses[hwnd] = _misses.get(hwnd, 0) + 1
            if _misses[hwnd] == 2:
                done.append(f"{name}挪不到第 {i + 1} 块屏，不再自动挪")
    return done
