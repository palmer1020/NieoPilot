"""看画面、点画面、等画面。所有流程都从这里截图和点击。"""
import logging
import os
import time

from pilot.base.config import ROOT
from pilot.base.game import Game
from pilot.base.points import point
from pilot.base.stop import check_stop, instance
from pilot.see import dialogs, maps
from pilot.see.probes import diff

log = logging.getLogger("pilot")
SHOT_DIR = os.path.join(ROOT, "screenshots")

held_s = 0.0        # 停下等人一共花了多少秒，等待函数会把它从超时里扣掉
_game = None


def game() -> Game:
    """本进程控制的那个游戏。"""
    global _game
    if _game is None:
        _game = Game()
        _game.connect()             # 游戏没开时返回 False，之后由 launch_game 再连
    return _game


def use_game(g) -> None:
    global _game
    _game = g


def say(*a) -> None:
    log.info(" ".join(str(x) for x in a))


def raw_grab():
    return game().capture.grab()


def grab():
    """当前画面，700×1200×3，a[y, x]。"""
    from pilot.act import bonus

    a = raw_grab()
    while bonus.bonus_hold(a):
        a = raw_grab()
    return a


def save(name: str, a=None) -> str:
    """存一张截图，返回路径。"""
    from PIL import Image

    folder = os.path.join(SHOT_DIR, instance())
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{time.strftime('%m%d_%H%M%S')}_{name}.png")
    Image.fromarray((raw_grab() if a is None else a).astype("uint8")).save(path)
    return path


def last_map():
    """现在在哪张图；登录页是 None。"""
    return game().log.last_map


def reader():
    """从现在开始读日志。先开它再点击，才不会漏。"""
    return game().log.reader()


def click(x, y, ui: bool = False) -> None:
    """点一下。落在本图禁点里不点；ui=True 表示点的是盖在地图上的面板，不查禁点。"""
    check_stop("点击")
    if not ui and maps.forbidden(last_map(), x, y):
        say(f"({int(x)},{int(y)}) 是 {last_map()} 图的禁点，不点")
        return
    game().mouse.click_background(x, y)


def ck(key: str) -> None:
    """点一个具名点位，例如 ck("新系统.地图")。"""
    click(*point(key), ui=True)


class Timer:
    """计时，停下等人的时间不算。"""

    def __init__(self, seconds: float):
        self._end = time.time() + seconds - held_s

    def left(self) -> float:
        return self._end + held_s - time.time()


def wait(f, to: float, dt: float = 0.1):
    """等到 f(画面) 成立，返回那一帧；超时返回 None。"""
    t = Timer(to)
    while True:
        check_stop("等画面")
        a = grab()
        if dialogs.pet_card(a):
            say("精灵信息卡，关掉")
            click(768, 147, ui=True)
            time.sleep(0.4)
        elif f(a):
            return a
        if t.left() <= 0:
            return None
        time.sleep(dt)


def wait_box_change(before, box, to: float, thr: float = 25.0, settle: float = 0.4):
    """等 box 相对 before 变了，再等它稳定 settle 秒。没变过返回 None。"""
    t, last = Timer(to), None
    since = time.time()
    while t.left() > 0:
        check_stop("等画面")
        a = grab()
        if last is None:
            if diff(a, before, box) > thr:
                last, since = a, time.time()
        else:
            if diff(a, last, box) >= 2.0:
                since = time.time()
            elif time.time() - since >= settle:
                return a
            last = a
        time.sleep(0.05)
    return last


def ui_stable(box, settle: float = 0.5, to: float = 3.0, thr: float = 2.0):
    """等 box 连续 settle 秒不动，返回这一帧；超时返回最后一帧。判面板状态前先用它。"""
    t, last = Timer(to), grab()
    since = time.time()
    while t.left() > 0:
        check_stop("等画面")
        time.sleep(0.08)
        a = grab()
        if diff(a, last, box) >= thr:
            since = time.time()
        elif time.time() - since >= settle:
            return a
        last = a
    return last
