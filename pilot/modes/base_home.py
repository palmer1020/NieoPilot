"""基地里的事：进基地、元神赋形、元神珠吸能、孵化、出蛋、照顾蛋。

命令行：python -m pilot.modes.base_home look              进培育仓看状态，不领取、不孵、不花钱
        python -m pilot.modes.base_home yuanshen          刷新登录后单独做一次元神
        python -m pilot.modes.base_home hatch [--no-breed] 单独做一次孵化；--no-breed 不花赛尔豆出蛋
        python -m pilot.modes.base_home breed             单独出一个蛋（5000 赛尔豆）
到点自动做由 timers 决定。坐标和出蛋开关在 data/base_home.json。
"""
import json
import os
import sys
import time

import numpy as np

from pilot.base.clock import beijing_now
from pilot.base.config import DATA_DIR
from pilot.base.stop import Stopped, check_stop, instance
from pilot.modes import shared as D
from pilot.modes import timers as T
from pilot.see.colors import PAL

with open(os.path.join(DATA_DIR, "base_home.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

BASE_MAP = DATA["基地"]["地图"]
PANEL, YS, PEIYU, BREED = DATA["NoNo面板"], DATA["元神"], DATA["培育仓"], DATA["出蛋"]


def _match_near(a, name: str, x: int, y: int, r: int = 8, thr: float = 15.0) -> bool:
    """模板左上角在 (x, y) 上下左右 r 像素内，有一处对得上。没有模板图时返回 False。"""
    t = D.tpl(name)
    if t is None:
        return False
    h, w = t.shape[:2]
    for yy in range(max(0, y - r), y + r + 1, 2):
        for xx in range(max(0, x - r), x + r + 1, 2):
            c = a[yy:yy + h, xx:xx + w]
            if c.shape == t.shape and np.abs(c.astype(int) - t).mean() < thr:
                return True
    return False


def _color_px(a, box, color: str) -> int:
    """box 里正好是这种毛球颜色的像素数。"""
    x0, y0, x1, y1 = box
    px = a[y0:y1, x0:x1].reshape(-1, 3).astype(int)
    return int((np.abs(px - np.array(PAL[color])).sum(1) <= 12).sum())


def _share(a, box, f) -> float:
    """box 里符合颜色条件 f(r, g, b) 的像素占多少。"""
    x0, y0, x1, y1 = box
    c = a[y0:y1, x0:x1].reshape(-1, 3).astype(int)
    return float(f(c[:, 0], c[:, 1], c[:, 2]).mean())


def _all_near(a, points, rgb, tol: int = 25) -> bool:
    """这几个点周围 5×5 的平均色都接近 rgb。"""
    return all(np.abs(a[y - 2:y + 3, x - 2:x + 3].astype(int).mean((0, 1)) - rgb).max() <= tol for x, y in points)


def _button(a, box) -> bool:
    """面板上这块地方有个银白按钮。有按钮时亮像素约占 0.59，没有时不到 0.1，被小窗盖住时约 0.25。"""
    return _share(a, box, lambda r, g, b: np.minimum(np.minimum(r, g), b) > 120) > 0.4


# ---------- 进基地 ----------

def a_base() -> bool:
    """回基地并清掉尼尔日礼物框。以日志里加载了基地地图为准；已经在基地就只清框。"""
    if D.last_map() == BASE_MAP:
        D.clear_dialogs(quiet=0.3, first_to=0.3)
        return True
    r = D.reader()
    D.ck("新系统.基地")
    if not r.wait_map(BASE_MAP, 15):
        D.save("base_fail")
        D.say("回基地失败")
        return False
    # 礼物只在每个尼尔日第一次进基地时弹，清过了就不用久等
    done = T.load().get("base_gift", 0) >= T.nier_day_start()
    n = D.clear_dialogs(quiet=0.8 if done else 1.2, first_to=0.8 if done else 3.0)
    if n and not done:
        T.stamp("base_gift", base_gift_n=n)
    D.say("进了基地，清框", n)
    return True


# ---------- NoNo ----------

def nono_pos(a):
    """左墙 NoNo 的中心，没看到返回 None。认的是一块连通的黑脸，外面一圈蓝壳；只数黑像素会把别的黑东西当成它。"""
    import cv2

    x0, y0, x1, y1 = DATA["基地"]["NoNo范围"]
    m = 10
    sub = a[y0 - m:y1 + m, x0 - m:x1 + m].astype(int)
    black = (sub.sum(2) <= 60).astype(np.uint8)
    blue = (sub[:, :, 2] > 150) & (sub[:, :, 0] < 90)
    n, _, stats, _ = cv2.connectedComponentsWithStats(black, connectivity=8)
    best = None
    for x, y, w, h, area in stats[1:n]:
        cx, cy = x + w / 2, y + h / 2
        if not (120 <= area <= 450 and 16 <= w <= 32 and 12 <= h <= 26):
            continue
        if not (m <= cx <= x1 - x0 + m and m <= cy <= y1 - y0 + m):
            continue
        shell = int(blue[max(0, y - 8):y + h + 8, max(0, x - 8):x + w + 8].sum())
        if shell >= 80 and (best is None or shell > best[0]):
            best = (shell, int(cx) + x0 - m, int(cy) + y0 - m)
    return best and best[1:]


def nono_visible(a) -> bool:
    return nono_pos(a) is not None


def a_uncover_nono() -> bool:
    """人物会挡住 NoNo：往右边走开，直到 3 帧里有 2 帧看得到它。"""
    first, second = DATA["基地"]["让开NoNo"]
    for _ in range(6):
        check_stop()
        seen = 0
        for _ in range(3):
            seen += nono_visible(D.grab())
            time.sleep(0.15)
        if seen >= 2:
            return True
        D.click(*first)
        if D.wait(nono_visible, 1.5) is None:
            D.click(*second)
            D.wait(nono_visible, 2.5)
    D.save("nono_hidden")
    D.say("NoNo 一直被挡着")
    return False


def dash_open(a) -> bool:
    """NoNo 的圆面板开着：电池键是绿的，关闭键是中性灰。"""
    (bx, by), (cx, cy) = PANEL["电池键"], PANEL["关闭键"]
    r, g, b = a[by - 2:by + 3, bx - 2:bx + 3].mean((0, 1))
    xr, xg, xb = a[cy - 2:cy + 3, cx - 2:cx + 3].mean((0, 1))
    return bool(g > 200 and g - r > 50 and g - b > 40 and 60 < xr < 215 and abs(xr - xg) < 12 and abs(xr - xb) < 12)


def _round_btn(a, x: int, y: int, r: int = 20) -> bool:
    """(x, y) 有没有圆形功能按钮：有按钮时颜色杂，没有时是接近纯色的地板。"""
    return float(a[y - r:y + r, x - r:x + r].astype(int).std()) > 40


def ring_page(a):
    """功能环在第几页：1、2，没开是 None。允许个别位置被地上的精灵或摆设占住。"""
    if not dash_open(a):
        return None
    first = sum(_round_btn(a, x, y) for x, y in PANEL["第一页按钮"])
    if first >= 4:
        return 1
    if first <= 2 and all(_round_btn(a, x, y) for x, y in PANEL["第二页按钮"]):
        return 2
    return None


def ring_open(a) -> bool:
    return ring_page(a) is not None


def wait_panel_still(timeout: float = 3.0, box=(420, 80, 780, 600)) -> bool:
    """等面板连续两帧不变。NoNo 在左边一直跳，不算在内。"""
    x0, y0, x1, y1 = box
    last = D.grab()[y0:y1, x0:x1].astype(int)
    end = time.time() + timeout
    while time.time() < end:
        check_stop()
        time.sleep(0.3)
        now = D.grab()[y0:y1, x0:x1].astype(int)
        if np.abs(now - last).mean() < 0.8:
            return True
        last = now
    return False


def open_nono_ring() -> bool:
    """点 NoNo 开圆面板，再点 F 开功能环。功能环出现并停稳算成功。"""
    if ring_open(D.grab()):
        return True
    if not dash_open(D.grab()):
        for _ in range(5):
            check_stop()
            p = nono_pos(D.grab())      # 它会上下跳，每次点之前都重新量
            if p is None:
                time.sleep(1.0)
                continue
            D.click(*p)
            if D.wait(dash_open, 2.0) is not None:
                break
        else:
            D.save("dash_fail")
            D.say("NoNo 面板没开")
            return False
    for _ in range(2):
        wait_panel_still(2.0)           # 面板淡入时点 F 会点空
        if ring_open(D.grab()):
            return True
        D.click(*PANEL["功能键"])
        if D.wait(ring_open, 3.0) is not None:
            wait_panel_still(2.0)
            return True
    D.save("ring_fail")
    D.say("NoNo 功能环没开")
    return False


def ring_to(page: int) -> bool:
    """功能环翻到第 1 或第 2 页。两页同一个位置是不同的功能，不翻对会点错。"""
    if ring_page(D.grab()) == page:
        return True
    D.click(*PANEL["上一页" if page == 1 else "翻到第二页"])
    if D.wait(lambda a: ring_page(a) == page, 3.0) is None:
        D.save(f"ring_not_p{page}")
        D.say(f"NoNo 功能环翻不到第 {page} 页")
        return False
    wait_panel_still(2.0)
    return True


def _ring_first_page() -> bool:
    return ring_page(D.grab()) != 2 or ring_to(1)


# ---------- 元神赋形 ----------
# 面板三种状态：A 已完成，B 选珠，C 进行中

BEADS = ("pink", "green", "purple")


def _by_record(running: bool) -> bool:
    """按计时记录，元神现在是还在赋形（running=True）还是该完成了（False）。没记过开始就都不算。"""
    d = T.load()
    start = d.get("ys_start")
    return start is not None and d.get("ys_claim", 0) < start and T.ys_due(d) is not running


def ys_C(a) -> bool:
    """进行中：面板开着、不是选珠页，记的时间还没到。"""
    return ys_panel(a) and not ys_B(a) and _by_record(running=True)


def ys_beads(a) -> list:
    """这一页认出的珠子：[(第几格, 颜色)]，格子从 0 数。"""
    out = []
    for i, x in enumerate(YS["珠子格x"]):
        for kind in BEADS:
            if _match_near(a, f"yuanshen_bead_{kind}.png", x - 40, YS["珠子格y"] - 40, r=10, thr=18.0):
                out.append((i, kind))
                break
    return out


def ys_B(a) -> bool:
    """选珠页：一排格子是白底的（真机每格白像素约占 0.33，没有格子时是 0）。认颜色，不管是哪种珠。"""
    y = YS["珠子格y"]
    white = [_share(a, (x - 40, y - 40, x + 40, y + 40), lambda r, g, b: np.minimum(np.minimum(r, g), b) > 235) > 0.2
             for x in YS["珠子格x"]]
    return any(white) and ys_panel(a)


def _ys_x_low(a) -> bool:
    """X 在进行中那种面板的位置。选珠时的 X 偏右上一点，不会对上。"""
    return _match_near(a, "ys_x_btn.png", 862, 125, r=6)


def ys_panel(a) -> bool:
    """元神面板开着：右上角有 X。"""
    return _ys_x_low(a) or _match_near(a, "ys_x_btn.png", 872, 115, r=12)


def ys_A(a) -> bool:
    """已完成：面板开着、不是选珠页，记的时间也到了。"""
    return ys_panel(a) and not ys_B(a) and _by_record(running=False)


def to_nono_ring() -> bool:
    return a_base() and a_uncover_nono() and open_nono_ring()


def _ys_close(xy) -> bool:
    D.click(*xy)
    return D.wait(lambda a: not ys_panel(a) and not ys_C(a) and not dash_open(a), 3) is not None


def _ys_fail(shot: str, why: str) -> bool:
    a = D.grab()
    D.save(shot, a)
    T.note_fail("ys", why, D.say)
    if ys_panel(a):
        _ys_close(YS["选珠关闭"])       # 不关会挡住后面的孵化
    return False


def a_yuanshen(refresh: bool = True) -> bool:
    """元神：完成了就领取，空着就放珠子开始，进行中就关掉。领取和开始都记时间。

    要在刷新登录之后、NoNo 还没跟着人时做；refresh=True 会先自己刷新登录。
    """
    if refresh and not D.reconnect(lead="斯特尔", follow="鱼龙王"):
        D.say("元神：刷新登录失败")
        return False
    absorbed = False
    for _ in range(5):
        check_stop()
        if not to_nono_ring() or not _ring_first_page():
            return False
        D.click(*PANEL["元神赋形"])
        a = D.wait(lambda a: ys_C(a) or ys_B(a) or ys_panel(a), 5)
        if a is None:
            return _ys_fail("ys_unknown", "元神面板没出来")
        a = D.ui_stable((300, 100, 900, 420), settle=0.5, to=3.0)
        if ys_C(a):
            return _ys_running()
        if ys_B(a):
            if not T.ys_can_start():
                D.say("元神：现在开始要拖到下周，等周一 06:00 再开始")
                return _ys_close(YS["选珠关闭"])
            got = _ys_pick(a)
            if got == "retry":
                continue
            if got != "empty":
                return got == "ok"
            if absorbed:
                return _ys_fail("ys_nobead2", "刚给珠子吸满能，选珠页还是一颗都没认出")
            absorbed = True
            D.say("元神：珠子用完了，去给紫珠吸能")
            if not a_ys_absorb(YS["珠子用完时复形几个"]):
                return _ys_fail("ys_absorb_none", "珠子用完，吸能也没做成")
            continue
        if not ys_A(a):
            return _ys_fail("ys_unknown", "认不出元神面板是哪种状态")
        D.save("ys_A", a)
        D.click(*YS["完成确认"])
        if D.wait(lambda a: not ys_panel(a), 4) is None:
            return _ys_fail("ys_claim_fail", "点了领取，面板没关")
        T.stamp("ys_claim")
        D.clear_dialogs(quiet=2.0, first_to=8.0)
        D.say("元神：领取了")
    return _ys_fail("ys_loop", "反复开了几次面板都没开始成")


def _ys_running() -> bool:
    """面板显示进行中：和记录对一下，关掉面板。"""
    closed = _ys_close(YS["进行中关闭"])
    d = T.load()
    start = d.get("ys_start")
    if start is None or d.get("ys_claim", 0) >= start:
        T.note_fail("ys", "进行中，但没记过什么时候开始", D.say)
        return False
    if T.ys_due(d):
        T.note_fail("ys", "记的时间到了，但还在进行", D.say)
        return False
    D.say(f"元神：进行中，{d.get('ys_due_bj')} 到点")
    return closed


def _ys_pick(a) -> str:
    """选一颗珠子开始赋形。

    有吸满能的粉珠就先翻页找粉珠，否则放第一颗认得出的。
    返回 ok / fail；retry = 没找到粉珠，重开面板放普通珠；empty = 一颗珠子都没有。
    """
    D.save("ys_B", a)
    want_pink = T.pink_count() > 0
    if want_pink and D.tpl("yuanshen_bead_pink.png") is None:
        D.say("元神：没有粉珠的模板图，认不出粉珠，先放普通珠，粉珠计数不动")
        want_pink = False
    pick = None
    x0, x1 = YS["珠子格x"][0] - 40, YS["珠子格x"][-1] + 40
    row = (x0, YS["珠子格y"] - 40, x1, YS["珠子格y"] + 40)
    for _ in range(YS["最多翻页"]):
        check_stop()
        beads = [b for b in ys_beads(a) if not want_pink or b[1] == "pink"]
        if beads:
            pick = beads[0]
            break
        before = a
        D.click(*YS["下一页"])
        if D.wait(lambda b: D.diff(b, before, row) > 3, 1.5) is None:
            break                       # 点了没变化 = 最后一页
        a = D.ui_stable(row, settle=0.3, to=1.5)
    if pick is None:
        D.save("ys_nopink" if want_pink else "ys_nobead")
        _ys_close(YS["选珠关闭"])
        if want_pink:
            T.pink_set(0, "翻到底没有粉珠")
            D.say("元神：翻到底没有粉珠，计数归零，改放普通珠")
            return "retry"
        return "empty"
    D.click(YS["珠子格x"][pick[0]], YS["珠子格y"])
    time.sleep(0.4)
    D.click(*YS["选珠确认"])
    # 从选珠页刚点完确认，X 换到进行中的位置就是开始了；这时不可能已经完成
    if D.wait(lambda a: _ys_x_low(a) and not ys_B(a), 6) is None:
        D.save("ys_start_fail")
        T.note_fail("ys", "点了确认，没进入进行中", D.say)
        _ys_close(YS["选珠关闭"])
        return "fail"
    T.ys_started()
    D.save("ys_C", D.ui_stable((300, 100, 900, 420), settle=0.5, to=3.0))
    if pick[1] == "pink":
        T.pink_add(-1, "放进转化仪")
    d = T.load()
    D.say(f"元神：开始赋形（{pick[1]} 珠，本周第 {d['ys_n']} 次，{d['ys_dur'] / 3600:g} 小时，{d['ys_due_bj']} 到点）")
    _ys_close(YS["进行中关闭"])
    return "ok"


# ---------- 元神珠吸能 ----------

def ys_absorb_dlg(a, bead: str = "紫珠") -> bool:
    """「元神珠已经吸收了足够的精华能量」单按钮框。紫珠那张图一直点吸能球，出单按钮框就是它。

    粉珠没满时弹的也是单按钮框，只差文字，所以还要对上小图。
    """
    return D.dialog_kind(a) == "one" and (bead != "粉珠" or D.match(a, "ys_absorb_text.png", 440, 312))


def a_ys_absorb(n: int = 20, to_each: float = 20.0, bead: str = "紫珠") -> int:
    """去吸能的星球一直点吸能球，每弹一次「吸满」框算一次。返回弹了几次；出了别的框就停下，不乱点。

    粉珠每吸一次要离开地图再回来才能再吸，所以粉珠一次只能要 n=1。
    """
    where = DATA["复形"][bead]
    if D.last_map() != where["地图"] and not D.goto_planet(where["星球"], where["地图"]):
        D.say(f"吸能：去不了 {where['星球']}")
        return 0
    x, y = D.map_pt("元神吸能球", where["地图"])
    got = 0
    while got < n:
        check_stop()
        end, a = time.time() + to_each, None
        while a is None and time.time() < end:
            check_stop()
            D.click(x, y)
            a = D.wait(lambda a: D.dialog_kind(a) is not None, 0.8)
        if a is None:
            D.save("ys_absorb_timeout")
            D.say(f"吸能：点了 {to_each:g} 秒没出框")
            break
        if not ys_absorb_dlg(a, bead):
            D.save("ys_absorb_other", a)
            D.say("吸能：出了别的框，停下")
            D.handle_dialogs(two="cancel", quiet=0.8)
            break
        got += 1
        D.clear_dialogs(quiet=0.3, limit=1)
    D.say(f"吸能：{bead} {got}/{n}")
    return got


# ---------- 培育仓、孵蛋器 ----------

def peiyu_open(a) -> bool:
    """面板左右两边各上下两点是底板的深蓝。"""
    return _all_near(a, PEIYU["底板"], (4, 50, 97))


def peiyu_main(a) -> bool:
    """培育仓停在主界面：看得到金色的「开始繁殖」。"""
    return peiyu_open(a) and _share(a, PEIYU["开始繁殖字"], lambda r, g, b: (r > 150) & (g > 70) & (b < 70) & (r - b > 110)) > 0.2


def _pet_card(a) -> bool:
    """右上角有蓝色圆 X。没弹卡时那里是墙和地板，一点蓝都没有。"""
    x, y = PEIYU["精灵信息卡关闭"]
    return not peiyu_open(a) and _share(a, (x - 10, y - 10, x + 11, y + 11), lambda r, g, b: b - r > 60) > 0.6


def hatch_icons_gray(a) -> bool:
    """四个照顾图标全是灰的。"""
    for x, y in PEIYU["照顾"].values():
        c = a[y - 23:y + 17, x - 20:x + 20].reshape(-1, 3).astype(int)
        if (c.max(1) - c.min(1)).mean() >= 12:
            return False
    return True


def hatch_egg_shown(a) -> bool:
    """左边大格里有蛋（橙色蛋壳）。"""
    e = a[230:370, 390:510].reshape(-1, 3)
    return int(((e[:, 0] > 200) & (e[:, 1] > 110) & (e[:, 1] < 190) & (e[:, 2] < 90)).sum()) > 800


def hatch_state(a) -> int:
    """孵蛋器：1 孵好了可以领，2 空着，3 进行中，0 不是孵蛋器或认不出。

    看按钮在哪个位置：开始孵化偏左，领取精灵在中间，快速孵化在中间偏上。孵好了的四个照顾图标全灰，进行中的有颜色。
    """
    if not peiyu_open(a) or peiyu_main(a):
        return 0
    at = PEIYU["按钮位置"]
    if _button(a, at["开始孵化"]):
        return 2
    if _button(a, at["领取精灵"]) and hatch_egg_shown(a) and hatch_icons_gray(a):
        return 1
    if _button(a, at["快速孵化"]) and not hatch_icons_gray(a):
        return 3
    return 0


def has_egg(a) -> bool:
    """孵蛋器下方蛋列表的第 1 格不是空的。没有空格子的小图时当作有蛋：真没有的话，点开始孵化什么都不会发生。"""
    return not D.match(a, "hatch_egg_slot_empty.png", 407, 462, 12)


def open_peiyu() -> bool:
    """点基地中间的机器打开培育仓。走来走去的精灵可能挡住，点到它的信息卡就关掉再点。"""
    for _ in range(3):
        check_stop()
        if peiyu_open(D.grab()):
            return True
        D.click(*PEIYU["机器"])
        a = D.wait(lambda a: peiyu_open(a) or _pet_card(a), 3)
        if a is not None and peiyu_open(a):
            return True
        if a is not None:
            D.click(*PEIYU["精灵信息卡关闭"])
            D.wait(lambda a: not _pet_card(a), 2)
    D.save("peiyu_fail")
    D.say("培育仓没开")
    return False


def open_fudanqi() -> tuple:
    """打开培育仓里的孵蛋器，等面板停稳。返回 (画面, 状态)，状态见 hatch_state。"""
    if not open_peiyu():
        return None, 0
    # 标题先出来，按钮还在动画里时点了没反应
    D.wait(lambda a: hatch_state(a) > 0 or peiyu_main(a), 3)
    for _ in range(2):
        if hatch_state(D.grab()) == 0:
            D.click(*PEIYU["孵蛋器"])
        if D.wait(lambda a: hatch_state(a) > 0, 2.5) is not None:
            a = D.ui_stable((380, 340, 820, 460), settle=0.4, to=2.5)
            return a, hatch_state(a)
    return None, 0


def close_peiyu() -> bool:
    """关掉培育仓。本来就没开也算成功。"""
    if not peiyu_open(D.grab()):
        return True
    D.click(*PEIYU["关闭"])
    return D.wait(lambda a: not peiyu_open(a), 3) is not None


# ---------- 孵化 ----------

def _hatch_fail(shot: str, why: str) -> bool:
    D.save(shot)
    T.note_fail("hatch", why, D.say)
    close_peiyu()
    return False


def _bred_since_hatch(d: dict) -> bool:
    """上次开始孵化之后已经出过蛋：库存里有一个还没用，不用再花钱。"""
    return d.get("breed", 0) > d.get("hatch_start", 0)


def a_hatch(breed=None) -> bool:
    """孵化：先出一个蛋 → 开孵蛋器 → 孵好了就领取 → 开始孵下一个 → 照顾到亲密无间。

    要先切到背包二，做完由调用方切回背包一。breed：True/False 强制开关出蛋，None 看 base_home.json 的「出蛋.开」。
    孵着没到点，或者新的一个孵上了，算成功。
    """
    breed = BREED["开"] if breed is None else breed
    tried = 0
    if breed and not _bred_since_hatch(T.load()):
        tried = 1
        if not a_breed():
            D.say("孵化：出蛋没成，照样看孵蛋器，有库存蛋就孵")
        close_peiyu()
    a, st = open_fudanqi()
    if st == 0:
        return _hatch_fail("hatch_unknown", "认不出孵蛋器的状态")
    D.save(f"hatch_st{st}", a)
    d = T.load()
    if d.pop("hatch_check", None):
        T.save(d)
    if st == 1:
        D.click(*PEIYU["领取精灵"])
        D.clear_dialogs(quiet=1.0, first_to=6.0, at=(600, 445))
        if D.wait(lambda a: hatch_state(a) in (2, 3), 4) is None:
            return _hatch_fail("hatch_claim_fail", "点了领取，孵蛋器没变")
        T.stamp("hatch_claim")
        D.say("孵化：领取了")
        a = D.ui_stable((380, 340, 820, 460), settle=0.4, to=2.5)
        st = hatch_state(a)
    if st == 3:
        return _hatch_running()
    if st != 2:
        return _hatch_fail("hatch_unknown2", "领取后认不出孵蛋器的状态")
    if not has_egg(a):
        close_peiyu()
        if not breed:
            return _hatch_fail("hatch_noegg", "没有蛋，出蛋又关着")
        if tried or not a_breed():
            return _hatch_fail("hatch_noegg", "没有蛋，出蛋没成")
        close_peiyu()
        a, st = open_fudanqi()
        if st != 2 or not has_egg(a):
            return _hatch_fail("hatch_noegg_after_breed", "出了蛋，孵蛋器里还是没有")
    D.click(*PEIYU["开始孵化"])
    D.handle_dialogs(two="confirm", quiet=0.8, first_to=3.0)     # 「一旦开始孵化，将不可停止」
    if D.wait(lambda a: hatch_state(a) == 3, 6) is None:
        return _hatch_fail("hatch_no3", "点了开始，没进入进行中")
    T.stamp("hatch_start")
    D.say(f"孵化：开始了，{T.load()['hatch_due_bj']} 到点")
    _care()                 # 照顾不到位也照样孵得出来，不影响成败
    return close_peiyu()


def _hatch_running() -> bool:
    d = T.load()
    start = d.get("hatch_start")
    if start is None or d.get("hatch_claim", 0) >= start:
        return _hatch_fail("hatch_norecord", "进行中，但没记过什么时候开始")
    if T.hatch_due(d):
        return _hatch_fail("hatch_late", "记的时间到了，但还在孵")
    D.say(f"孵化：进行中，{d.get('hatch_due_bj')} 到点")
    return close_peiyu()


# ---------- 照顾蛋 ----------

def care_toast(a) -> bool:
    """顶上弹出「亲密度提升为…」的深蓝提示条。"""
    c = a[92:124, 440:760].reshape(-1, 3).astype(int)
    r, g, b = c[:, 0], c[:, 1], c[:, 2]
    return float(((r < 70) & (g < 100) & (b > 60) & (b < 190) & (b > r + 30)).mean()) > 0.15


def _care_one(name: str, to: float):
    """连点一个照顾按钮，直到弹提示条。返回用了几秒，没弹返回 None。"""
    D.wait(lambda a: not care_toast(a), 5)      # 上一项的提示条还在时，点了不算
    t = time.time()
    while time.time() - t < to:
        check_stop()
        D.click(*PEIYU["照顾"][name])
        if D.wait(care_toast, 0.25) is not None:
            return round(time.time() - t, 1)
    return None


def _care(rounds: int = 3) -> bool:
    """四个照顾按钮按顺序各点到弹提示条，直到亲密无间。亲密度要重开孵蛋器才会刷新。"""
    t, took, ok = time.time(), [], False
    for _ in range(rounds):
        took.append([_care_one(name, 8) for name in PEIYU["照顾"]])
        close_peiyu()
        a, st = open_fudanqi()
        ok = st == 3 and all(took[-1])       # 四项都弹过提示条就是满了，以前每次都是一轮满
        if ok or st != 3:
            break
    d = T.load()
    d["care_times"] = (d.get("care_times", []) + [
        {"start": T.bj(t), "rounds": took, "total_s": round(time.time() - t, 1), "ok": ok}])[-10:]
    T.save(d)
    if not ok:
        D.save("care_timeout")
    D.say(f"照顾：{'亲密无间' if ok else '没到亲密无间'}，各项秒数 {took}")
    return ok


def care_probe(per: float = 90.0, reopen: bool = True) -> list:
    """量一遍四个照顾按钮各要连点几秒才弹提示条。要正在孵化。返回 [{项目, 秒}]，没弹的秒数是 None。"""
    _, st = open_fudanqi()
    if st != 3:
        D.say("照顾测时：孵蛋器不在进行中")
        return []
    out = []
    for name in PEIYU["照顾"]:
        out.append({"项目": name, "秒": _care_one(name, per)})
        D.save(f"care_{name}")
        if reopen:
            close_peiyu()
            if open_fudanqi()[1] != 3:
                break
    close_peiyu()
    D.say("照顾测时：", out)
    return out


# ---------- 出蛋 ----------

def breed_slots(a) -> tuple:
    """主界面的雄、雌两格是不是已经放好史密斯、吉米丽娅，看毛球颜色。"""
    return tuple(_color_px(a, BREED[k]["放好的格子"], BREED[k]["毛球"]) > 2000 for k in ("雄", "雌"))


def _list_open(a) -> bool:
    """「选择精灵」小窗开着：这几点是它的浅蓝底，盖住了后面深蓝的培育仓。"""
    return _all_near(a, BREED["小窗底色点"], (50, 164, 229))


def _pick_in_list(color: str) -> bool:
    """「选择精灵」小窗里点这种毛球颜色的那只，再点确认。正好一只是这颜色才点。"""
    if D.wait(_list_open, 4) is None:
        D.save("breed_list_noopen")
        D.say("出蛋：选精灵的小窗没弹出来")
        return False

    def find(a):
        hits = [(x, y) for x, y in BREED["小窗格子"] if _color_px(a, (x + 21, y + 17, x + 49, y + 41), color) >= 20]
        return hits[0] if len(hits) == 1 else None

    a = D.wait(lambda a: find(a) is not None, 4)
    if a is None:
        D.save("breed_list_nocolor")
        D.say(f"出蛋：小窗里没有正好一只{color}毛球")
        D.click(*BREED["小窗关闭"])
        return False
    x, y = find(a)
    D.click(x + 75, y + 30)
    time.sleep(0.3)
    D.click(*BREED["小窗确认"])
    return D.wait(lambda a: not _list_open(a), 3) is not None


def breed_bag2_ready() -> bool:
    """背包二是原来那 6 只就行；不是（多半混进了孵出来的精灵）就全放回仓库，再从精英仓库取回原来 6 只。"""
    want = sorted(BREED["背包二颜色"])

    def same(a):
        return sorted(c or "" for c in D.slot_colors(a)) == want

    if instance() != "main":
        D.say("出蛋：只有大号的背包二配好了出蛋的两只")
        return False
    if not D.bag2_open():
        return False
    ok = D.wait(same, 4) is not None
    if not ok:
        D.save("breed_bag2")
        D.say("出蛋：背包二不是原来 6 只，还原")
        ok = D.reset_bag2() and D.wait(same, 4) is not None
    D.ck("精灵背包.关闭精灵背包")
    time.sleep(0.6)
    return bool(ok)


def _to_peiyu_main() -> bool:
    """打开培育仓并停在主界面。上次关在孵蛋器那一页的话，再打开还是那一页，要先点 X。"""
    for _ in range(3):
        if not open_peiyu():
            return False
        if peiyu_main(D.ui_stable((300, 100, 900, 560), settle=0.4)):
            return True
        D.click(*PEIYU["关闭"])
        time.sleep(0.8)
    D.save("breed_not_main")
    D.say("出蛋：回不到培育仓主界面")
    return False


def a_breed(dry: bool = False) -> bool:
    """出一个蛋：选史密斯和吉米丽娅 → 开始繁殖 → 确认花 5000 赛尔豆。弹出繁殖成功的框算成功。

    每天最多 10 次，到了直接返回 True。dry=True：只打开看两格放没放好，不选、不花钱。
    """
    d, today = T.load(), f"{beijing_now():%Y-%m-%d}"
    n = d.get("breed_n", 0) if d.get("breed_day") == today else 0
    if n >= BREED["每天最多"] and not dry:
        D.say(f"出蛋：今天已经出了 {n} 次，到上限了")
        return True
    if dry:
        ok = _to_peiyu_main()
        D.say(f"出蛋（只看）：今天 {n} 次，雄雌两格放好 {breed_slots(D.grab()) if ok else '没看到'}")
        return ok
    if not breed_bag2_ready() or not _to_peiyu_main():
        return False
    for i, (kind, button) in enumerate((("雄", "选雄性"), ("雌", "选雌性"))):
        for _ in range(2):
            if breed_slots(D.grab())[i]:
                break
            D.click(*BREED[button])
            if _pick_in_list(BREED[kind]["毛球"]):
                D.wait(lambda a: breed_slots(a)[i], 3)
    a = D.ui_stable((300, 100, 900, 560), settle=0.4)
    D.save("breed_ready", a)
    if breed_slots(a) != (True, True):
        D.say("出蛋：两格没都放好，不开始")
        return False
    check_stop()
    D.click(*BREED["开始繁殖"])
    done = D.handle_dialogs(two="confirm", quiet=1.0, first_to=4.0) or []
    if not any(kind.startswith("two") for kind, _ in done):
        D.save("breed_no_confirm")
        D.say("出蛋：没看到花 5000 赛尔豆的确认框")
        return False
    T.stamp("breed", breed_day=today, breed_n=n + 1)     # 钱在这里已经花了，先记上，免得重复花
    # 繁殖动画 6–10 秒后才弹成功的框；上面可能已经顺手点掉了
    ok = any(kind == "one" for kind, _ in done) or D.clear_dialogs(quiet=1.0, first_to=15.0) > 0
    D.save("breed_done")
    D.say(f"出蛋：{'成功' if ok else '没看到成功的框'}（今天第 {n + 1} 次）")
    return ok


# ---------- 命令行 ----------

def look() -> bool:
    """进基地看培育仓和孵蛋器，只开面板，不领取、不孵、不花钱。"""
    if not a_base():
        return False
    a_breed(dry=True)
    close_peiyu()
    a, st = open_fudanqi()
    D.say("孵蛋器：" + ("认不出", "可以领取", "空着", "进行中")[st] + (f"，{'有' if has_egg(a) else '没有'}库存蛋" if st else ""))
    return close_peiyu() and st > 0


def _with_bag2(f) -> bool:
    ok = a_base() and D.prep_pets(bag=2) and bool(f())
    close_peiyu()
    return D.prep_pets(bag=1, lead="斯特尔", follow="鱼龙王") and ok


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    breed = False if "--no-breed" in argv else None
    jobs = {"look": look, "yuanshen": a_yuanshen, "hatch": lambda: _with_bag2(lambda: a_hatch(breed=breed)),
            "breed": lambda: _with_bag2(a_breed)}
    words = [a for a in argv if not a.startswith("--")]
    if len(words) != 1 or words[0] not in jobs:
        print("用法：python -m pilot.modes.base_home look | yuanshen | hatch [--no-breed] | breed")
        return 2
    try:
        return 0 if jobs[words[0]]() else 1
    except Stopped as e:
        D.say("有停止文件，停：", e)
        return 1


if __name__ == "__main__":
    D.run_main("base_home")
