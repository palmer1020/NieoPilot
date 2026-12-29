"""进图机关：要先动一下东西才能切图的地方。每一步看画面或日志，不盲等。

坐标和阈值的来历写在 data/maps/new_map.json 的「互动前置」。
"""
import json
import os
import time

import numpy as np

from pilot.act import screen
from pilot.act.screen import Timer, click, grab, reader, save, say
from pilot.base.config import DATA_DIR
from pilot.base.stop import check_stop
from pilot.see.probes import mean_rgb

PUMP, PILLAR_BOX = (260, 362), (245, 140, 275, 200)         # 云霄星 25：红盖圆顶，和它正上方的柱子
GEM_BOX, HOLE_BOX = (470, 395, 506, 425), (560, 440, 650, 500)
GEM_FROM, GEM_TO, HOLE = (488, 410), (598, 462), (607, 504)
IDLE_S, IDLE_MAX_S = 20.0, 120.0


def in_a_row(f, need: int, to: float, dt: float = 0.15) -> bool:
    """f(画面) 连续 need 次成立。"""
    t, run = Timer(to), 0
    while t.left() > 0:
        run = run + 1 if f(grab()) else 0
        if run >= need:
            return True
        time.sleep(dt)
    return False


# ---------------------------------------------------------------- 真鼠标

def _cursor_in_game() -> bool:
    import win32api
    import win32gui

    window = screen.game().window
    x, y = win32api.GetCursorPos()
    w, h = window.client_size()
    left, top = win32gui.ClientToScreen(window.hwnd, (0, 0))
    return left <= x < left + w and top <= y < top + h


def _put_cursor(gx: float, gy: float) -> None:
    import win32api

    win32api.SetCursorPos(tuple(int(v) for v in screen.game().window.game_to_screen(gx, gy)))
    time.sleep(0.3)


def ensure_cursor_in_game(gx: float, gy: float) -> None:
    """后台拖动时，真鼠标要在游戏窗口里才生效。不在就挪进去，不放回。"""
    if not _cursor_in_game():
        _put_cursor(gx, gy)


def _idle_s() -> float:
    """键盘鼠标多久没人动了。"""
    import win32api

    return ((win32api.GetTickCount() - win32api.GetLastInputInfo()) & 0xFFFFFFFF) / 1000


def wait_idle() -> None:
    """拖动时有人动鼠标会拖歪，所以先等没人用电脑。最多等 IDLE_MAX_S 秒。"""
    t = Timer(IDLE_MAX_S)
    while _idle_s() < IDLE_S and t.left() > 0:
        check_stop("等没人用鼠标")
        time.sleep(1)


# ---------------------------------------------------------------- 各处机关

def yxx_to_gaokong(max_clicks: int = 40) -> bool:
    """云霄星 25 → 高空层通道 26：连点红盖圆顶，柱子升起就停手。停手约 1 秒后切图，一直点就一直不切。"""
    clicks = 0
    for _ in range(3):
        log, up = reader(), 0
        while up < 2:
            if clicks >= max_clicks:
                say(f"25：点了 {max_clicks} 下柱子没升起")
                save("pump_fail")
                return False
            click(*PUMP)
            clicks += 1
            time.sleep(0.25)
            up = up + 1 if mean_rgb(grab(), PILLAR_BOX)[2] < 100 else 0
        if log.wait_map(26, 10.0):
            return True
        say("25：停手 10 秒没切图，再来")
    return False


def wait_gem_stable(to: float = 10.0) -> bool:
    """等黄宝石不再闪，没稳定就拖会拖不动。"""
    last = [None]

    def still(a):
        x0, y0, x1, y1 = GEM_BOX
        p = a[y0:y1, x0:x1].reshape(-1, 3)
        old, last[0] = last[0], p.mean(0)
        yellow = ((p[:, 0] > 200) & (p[:, 1] > 170) & (p[:, 2] < 90)).mean() >= 0.35
        return yellow and old is not None and np.abs(last[0] - old).max() <= 3

    return in_a_row(still, 4, to)


def mystery_passage_to_square() -> bool:
    """神秘通道 33 → 精灵广场 34：等黄宝石稳定 → 拖到石盘中间 → 石盘裂开、塌成洞 → 点洞口。"""
    if not wait_gem_stable():
        say("33：黄宝石一直没稳定")
        save("gem_not_stable")
        return False
    for _ in range(3):
        ensure_cursor_in_game(*GEM_FROM)
        check_stop("拖宝石")
        screen.game().mouse.drag_background(*GEM_FROM, *GEM_TO)
        if in_a_row(lambda a: mean_rgb(a, HOLE_BOX)[1] > 160, 2, 3.0):
            break
        say("33：拖宝石没生效，再拖")
    else:
        save("gem_drag_fail")
        return False
    if not in_a_row(lambda a: mean_rgb(a, HOLE_BOX)[1] < 112, 3, 8.0):
        say("33：石盘没塌成洞")
        save("gem_no_hole")
        return False
    for _ in range(3):
        log = reader()
        click(*HOLE)
        if log.wait_map(34, 5.0):
            return True
    say("33：点洞口 3 次都没进 34")
    save("gem_no_34")
    return False


def wusuo_326_to_327() -> bool:
    """326 → 乌索 327：把三个石像拖回原位。

    石像会落到真鼠标停着的地方，所以每次拖之前先把真鼠标放到终点。
    """
    with open(os.path.join(DATA_DIR, "maps", "new_map.json"), encoding="utf-8") as f:
        spec = json.load(f)["互动前置"]["326→327"]
    for _ in range(2):
        wait_idle()
        log = reader()
        for src, dst in spec["拖动"]:
            grab()
            check_stop("拖石像")
            _put_cursor(*dst)
            screen.game().mouse.drag_background(*src, *dst, steps=50, step_s=0.04)
            if log.wait_map(327, spec["每次拖后等"]):
                return True
        if log.wait_map(327, 5.0):
            return True
        say("326：石像拖完没进 327，再来")
    save("statues_fail")
    return False


STEPS = {(25, 26): yxx_to_gaokong, (33, 34): mystery_passage_to_square, (326, 327): wusuo_326_to_327}


def run_step(src: int, dst: int) -> bool:
    """过 src → dst 的机关，返回到了没有。"""
    if (src, dst) not in STEPS:
        say(f"没有 {src} → {dst} 的机关")
        return False
    return STEPS[src, dst]()
