"""经验分配器：基地里点 NoNo → 功能环第 2 页，把积累的经验分给背包里的精灵。经验给出去收不回来。

命令行：python -m pilot.modes.fusion_level look    只看：打开分配器，读每格的序号，不给经验
融合喂主精灵、病态升到学会先手，都调这里的 open_alloc 和 feed_slot。
分配器和各种框靠底色、按钮颜色认，不认字；「学会新技能」和「升级」两种框的按钮位置有了，探针还没在真机上核对过。
"""
import json
import os
import sys
import time

import numpy as np

from pilot.base.config import DATA_DIR
from pilot.base.stop import Stopped, check_stop
from pilot.modes import base_home
from pilot.modes import shared as D
from pilot.modes.release import CONFIRM, TWO_KINDS
from pilot.see.colors import avatar_counts

with open(os.path.join(DATA_DIR, "fusion.json"), encoding="utf-8") as _f:
    FUSION = json.load(_f)

AL = FUSION["分配器"]
SLOTS = AL["格子"]


# ---------- 认画面 ----------

def _part(a, box, test) -> float:
    """box 里符合条件的像素占多少。test 收到 R、G、B 三个整数数组。"""
    x0, y0, x1, y1 = box
    p = a[y0:y1, x0:x1].astype(int)
    return float(test(p[..., 0], p[..., 1], p[..., 2]).mean())


def _blue(r, g, b):
    return (b > 150) & (b - r > 70)


def _white(r, g, b):
    return np.minimum(np.minimum(r, g), b) > 225


def _top_edge(a) -> float:
    """分配器顶上那条蓝边露出多少。"""
    return _part(a, (240, 170, 940, 185), lambda r, g, b: (b > 170) & (b - r > 70))


def alloc_open(a=None) -> bool:
    """分配器开着，而且没被框盖住：输入框是白的，右边资料框是深蓝的，顶上有蓝边。"""
    a = D.grab() if a is None else a
    if swap_up(a) or D.dialog_kind(a) is not None:
        return False
    return (_part(a, (565, 448, 645, 464), lambda r, g, b: np.minimum(np.minimum(r, g), b) > 235) > 0.8
            and _part(a, (780, 240, 940, 400), lambda r, g, b: (b - r > 60) & (b < 200) & (r + g + b < 420)) > 0.6
            and _top_edge(a) > 0.5)


def sure_up(a) -> bool:
    """「你确定要这样分配经验吗」：左右框，后面露着分配器的蓝边。"""
    return D.dialog_kind(a) in TWO_KINDS and _top_edge(a) > 0.3


def swap_up(a) -> bool:
    """「技能替换」：左边灰按钮，右边蓝按钮，上面白底。"""
    return (_part(a, (500, 524, 570, 548), lambda r, g, b: (abs(r - b) < 25) & (r + g + b > 150) & (r + g + b < 450)) > 0.4
            and _part(a, (622, 524, 695, 548), _blue) > 0.4 and _part(a, (430, 200, 770, 240), _white) > 0.5)


def _button(a, xy) -> bool:
    """这里有个蓝按钮。"""
    x, y = xy
    return _part(a, (x - 28, y - 8, x + 28, y + 8), _blue) > 0.4


def slot_color(a, slot: int):
    """分配器第 slot 格是什么颜色的毛球。"""
    x, y = SLOTS[slot - 1]
    counts = avatar_counts(a, (x - 18, y - 18, x + 18, y + 18))
    name = max(counts, key=counts.get)
    return name if counts[name] >= 20 else None


def read_value(a=None):
    return D.read_digits(D.grab() if a is None else a, tuple(AL["数字区"]))


def alloc_pid(a=None):
    """现在选中的是几号。"""
    return D.read_digits(D.grab() if a is None else a, tuple(AL["序号区"]))


def pid_is(got, pid: int) -> bool:
    """序号前面的冒号有时会读成多出来的一位，所以开头多一位也算对。"""
    return got is not None and str(got).endswith(str(pid)) and len(str(got)) <= len(str(pid)) + 1


# ---------- 做 ----------

def open_alloc() -> bool:
    if alloc_open():
        return True
    if not (D.close_storage() and D.close_bag() and base_home.to_nono_ring() and base_home.ring_to(2)):
        return False
    D.click(*base_home.PANEL["经验分配器"])
    if D.wait(alloc_open, 4) is None:
        D.save("alloc_fail")
        D.say("经验分配器没打开")
        return False
    return True


def close_alloc() -> bool:
    if not alloc_open():
        return True
    D.click(*AL["关闭"])
    return D.wait(lambda a: not alloc_open(a), 3) is not None


def set_value(value: int) -> bool:
    """输入框里填上 value，要是 10 的倍数。

    框里自带一个 0，光标总在它前面，所以只打前面几位。框里已经有别的数时，关掉重开才能回到 0。
    """
    if value <= 0 or value % 10:
        raise ValueError(f"经验要是 10 的倍数：{value}")
    for _ in range(3):
        now = read_value()
        if now == value:
            return True
        if now != 0:
            if not (close_alloc() and open_alloc()):
                return False
        D.click(*AL["输入框"])
        time.sleep(0.4)
        D.type_digits(str(value // 10))
        time.sleep(0.6)
        if read_value() == value:
            return True
    D.save("alloc_value")
    D.say(f"输入框读到 {read_value()}，要的是 {value}，不确认")
    return False


def exp_dialogs(replace=None, to: float = 20.0):
    """给完经验后的框一个个点掉：获得经验、升级、进化、学会新技能都点确认。返回点过的框；有认不出的返回 None。

    技能替换：replace=None 点取消；0 到 3 是换掉第几个旧技能。
    两个框之间分配器会露出来一下，连着露出 0.8 秒才算完。
    """
    seen, clear, last = [], None, time.time()
    while time.time() - last < to:
        check_stop("经验的框")
        time.sleep(0.12)
        a = D.grab()
        if swap_up(a):
            if replace is not None:
                D.click(*AL["替换"]["旧技能"][replace])
                time.sleep(0.4)
            name, xy = "技能替换", AL["替换"]["取消" if replace is None else "替换"]
        elif alloc_open(a):
            clear = clear or time.time()
            if time.time() - clear >= 0.8:
                return seen
            continue
        elif sure_up(a):
            name, xy = "确定分配", CONFIRM[D.dialog_kind(a)]
        elif D.dialog_kind(a) == "one":
            name, xy = "确认", CONFIRM["one"]
        elif _button(a, AL["学会新技能确认"]):
            name, xy = "学会新技能", AL["学会新技能确认"]
        elif _button(a, AL["升级确认"]):
            name, xy = "升级", AL["升级确认"]
        else:
            clear = None
            continue
        clear = None
        D.click(*xy)
        D.wait_box_change(a, (380, 140, 830, 560), 1.5)
        seen.append(name)
        last = time.time()
    D.save("exp_unknown")
    D.say(f"给完经验后有框认不出，已经点掉 {seen}")
    return None


def feed_selected(replace=None) -> bool:
    """按输入框里的数，给选中的这只一次经验。"""
    for _ in range(3):
        if not alloc_open():
            break
        D.click(*AL["确认"])
        if D.wait(sure_up, 2) is not None:
            break
    if not sure_up(D.grab()):
        D.save("alloc_no_sure")
        D.say("没出「你确定要这样分配经验吗」")
        return False
    seen = exp_dialogs(replace)
    D.say("框：", seen)
    return seen is not None


def feed_slot(slot: int, value: int, pid: int, replace=None) -> bool:
    """给第 slot 格的 pid 喂 value 经验。序号和数字都核对过才确认。"""
    if not set_value(value):
        return False
    D.click(*SLOTS[slot - 1])
    time.sleep(0.5)
    a = D.grab()
    if read_value(a) != value or not pid_is(alloc_pid(a), pid):
        D.save("alloc_mismatch", a)
        D.say(f"第 {slot} 格读到 {alloc_pid(a)} 号、经验 {read_value(a)}，要的是 {pid} 号、{value}，不确认")
        return False
    D.say(f"第 {slot} 格 {pid} 喂 {value}")
    return feed_selected(replace)


def look() -> bool:
    if not open_alloc():
        return False
    for slot, xy in enumerate(SLOTS, 1):
        if slot_color(D.grab(), slot):
            D.click(*xy)
            time.sleep(0.5)
            D.say(f"第 {slot} 格：{alloc_pid()}")
    D.say("截图：", D.save("alloc_look"))
    return close_alloc()


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv != ["look"]:
        print(__doc__)
        return 2
    try:
        return 0 if look() else 1
    except Stopped as e:
        D.say("停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("fusion_level")
