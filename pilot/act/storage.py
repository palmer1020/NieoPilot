"""精灵仓库：认开没开、回第一页、关掉；把背包二放空。"""
import time

from pilot.act.bag import SLOT_ICON, slot_colors
from pilot.act.screen import ck, click, grab, save, say, wait
from pilot.base.stop import check_stop
from pilot.see.dialogs import ONE_OK, dlg
from pilot.see.probes import near, px

# 面板上几处没有字和图案的底色：上沿左右、下沿左右、信息栏的深蓝。切页签、弹提示框都盖不到
PANEL = {(300, 90): (34, 151, 231), (900, 90): (34, 151, 230), (200, 600): (16, 131, 221),
         (1000, 600): (16, 131, 221), (1100, 560): (10, 58, 108), (890, 470): (10, 58, 108)}
CLOSE, PREV = (1080, 107), (528, 510)
PAGE_BOX = (555, 498, 640, 524)             # 页码


def storage_open(a=None) -> bool:
    a = grab() if a is None else a
    return all(near(px(a, xy, 3), color, 30) for xy, color in PANEL.items())


def close_storage() -> bool:
    """关掉并确认关了。没关掉就去点别处，会点到仓库里的按钮。"""
    for _ in range(5):
        if not storage_open():
            return True
        click(*CLOSE, ui=True)
        wait(lambda a: not storage_open(a), 1.5)
    save("storage_wont_close")
    say("仓库关不掉")
    return False


def sto_first_page() -> bool:
    """一直点上一页，直到页码不再变。"""
    x0, y0, x1, y1 = PAGE_BOX
    last = None
    for _ in range(300):
        check_stop("仓库回第一页")
        page = grab()[y0:y1, x0:x1].tobytes()
        if page == last:
            return True
        last = page
        click(*PREV, ui=True)
        time.sleep(0.35)
    return False


def bag2_empty_all() -> bool:
    """背包二开着时，一只只放回仓库，直到连续两次看到全空。"""
    empty = 0
    for _ in range(24):
        check_stop("清空背包二")
        a = grab()
        if dlg(a):
            click(*ONE_OK, ui=True)
            time.sleep(0.12)
            continue
        if not any(slot_colors(a)):
            empty += 1
            if empty >= 2:
                return True
            time.sleep(0.2)
            continue
        empty = 0
        click(*SLOT_ICON[1], ui=True)
        time.sleep(0.08)
        ck("精灵背包.放回仓库")
        time.sleep(0.3)
    save("bag2_not_empty")
    say("背包二没清空")
    return False
