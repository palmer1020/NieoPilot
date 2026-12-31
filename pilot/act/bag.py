"""精灵背包：打开、切背包一二、恢复、设首发、身边跟随。认精灵只看毛球颜色。"""
import json
import os
import time
from typing import List, Optional

import numpy as np

from pilot.act.dialogs import handle_dialogs
from pilot.act.screen import ck, grab, save, say, wait
from pilot.base.config import LOGS_DIR
from pilot.base.stop import instance
from pilot.see.colors import PAL, avatar_counts
from pilot.see.dialogs import dialog_kind
from pilot.see.probes import mean_rgb, near

SLOT_NAMES = "一二三四五六"
SLOT_ICON = {1: (290, 282), 2: (452, 282), 3: (290, 370), 4: (452, 370), 5: (290, 460), 6: (452, 460)}
SELECTED_BOX = {1: (404, 249, 407, 252), 2: (564, 249, 567, 252), 3: (403, 341, 406, 344),
                4: (564, 339, 567, 342), 5: (404, 429, 407, 432), 6: (564, 429, 567, 432)}
HP_BARS = {1: (306, 398, 283), 2: (467, 559, 283), 3: (306, 398, 371),
           4: (467, 559, 371), 5: (306, 398, 460), 6: (467, 559, 460)}
OPEN_PROBES = (((236, 316, 244, 324), (73, 178, 240)), ((557, 169, 563, 175), (0, 51, 102)))
AVATAR_BOX = (640, 220, 760, 330)       # 右边信息栏的大头像
FULL_HP = 0.88                          # 满血实测 90%~97%，血条两端有过渡色

PET_COLOR = {"斯特尔": "橄榄", "艾菲德斯": "红", "该隐": "亮紫", "吉米丽娅": "粉", "鱼龙王": "亮蓝", "闪光波克尔": "黄",
             "丽莎布布": "橄榄", "诺姆": "黄",      # 这两只在背包二
             "亨姆": "粉"}                         # 小号的跟随
BAG1 = ("斯特尔", "吉米丽娅", "该隐", "艾菲德斯", "闪光波克尔", "鱼龙王")       # 大号背包二的六只和它们一一同色


def _orange(r, g, b):
    return (r > 200) & (g > 70) & (g < 170) & (b < 70)


def _red(r, g, b):
    return (r > 170) & (g < 90) & (b < 90)


def _green(r, g, b):
    return (g > 150) & (r < 140) & (b < 110)


def _pink(r, g, b):
    return (r > 200) & (b > 150) & (g < 170)


# 两个背包的六只两两同色，靠信息栏分：(框, 颜色, 有这个颜色就是背包几)。
# 名字后面的属性、性别图标会跟着名字长短左右移，所以看整行；名字是亮黄字，不会算进这几种颜色。
NAME_ROW = (850, 180, 935, 204)
BAG_PROBE_PX = 15       # 2.1.1 实测：有的 29~147 个像素，没有的 0~2 个
BAG_PROBES = {
    "黄": (NAME_ROW, _orange, 2),               # 诺姆的普通系图标
    "红": (NAME_ROW, _orange, 2),               # 魔焰猩猩的火系图标
    "橄榄": (NAME_ROW, _green, 2),              # 丽莎布布的草系图标
    "亮紫": (NAME_ROW, _red, 2),                # 史密斯的战斗系图标
    "亮蓝": (NAME_ROW, _pink, 1),               # 鱼龙王是雌性
    "粉": ((620, 160, 645, 178), _red, 1),      # 背包一的吉米丽娅左上角有红色「2」
}


def bag_is_open(a=None) -> bool:
    a = grab() if a is None else a
    return all(near(mean_rgb(a, box), rgb, 20) for box, rgb in OPEN_PROBES)


def open_bag() -> bool:
    """打开背包，已经开着就不点。"""
    if bag_is_open():
        return True
    for _ in range(4):
        ck("新系统.精灵背包")
        if wait(bag_is_open, 2.0) is not None:
            time.sleep(0.3)
            return True
    say("精灵背包打不开")
    save("bag_not_open")
    return False


bag_open = open_bag


def close_bag() -> bool:
    if not bag_is_open():
        return True
    ck("精灵背包.关闭精灵背包")
    return wait(lambda a: not bag_is_open(a), 2.0) is not None


def slot_colors(a=None) -> List[Optional[str]]:
    """六格各是什么颜色，空格或认不出是 None。"""
    a = grab() if a is None else a
    out = []
    for x, y in SLOT_ICON.values():
        c = a[y - 12:y + 12, x - 14:x + 14].reshape(-1, 3)
        n, name = max((int((np.abs(c - np.array(rgb)).sum(1) <= 12).sum()), k) for k, rgb in PAL.items())
        out.append(name if n >= 20 else None)
    return out


def slot_of(pet: str, to: float = 2.0) -> Optional[int]:
    """精灵名或颜色名在第几格，要唯一。刚恢复完图标会闪，读不到就再读，最多 to 秒。"""
    color = PET_COLOR.get(pet, pet)
    a = wait(lambda b: slot_colors(b).count(color) == 1, to)
    return None if a is None else slot_colors(a).index(color) + 1


def bag_which(a=None) -> Optional[int]:
    """按现在选中的那只判断是背包几，判不出返回 None。"""
    a = grab() if a is None else a
    color, n = max(avatar_counts(a, AVATAR_BOX).items(), key=lambda kv: kv[1])
    if n < 300 or color not in BAG_PROBES:
        return None
    (x0, y0, x1, y1), has, bag = BAG_PROBES[color]
    p = a[y0:y1, x0:x1]
    return bag if has(p[..., 0], p[..., 1], p[..., 2]).sum() >= BAG_PROBE_PX else 3 - bag


def which_bag(a=None) -> Optional[int]:
    """现在开的是背包几。背包一永远是六种不同颜色，不是这样就是背包二；都一样再看信息栏。"""
    a = grab() if a is None else a
    filled = [c for c in slot_colors(a) if c]
    if len(filled) == 6 and len(set(filled)) == 6:
        return bag_which(a)
    if not filled or len(set(filled)) < len(filled) or set(filled) <= {"粉", "绿", "亮蓝", "黄"}:
        return 2
    return 2 if bag_which(a) != 1 else 1


def bag_to(n: int) -> bool:
    """背包已经开着，切到背包 n。"""
    for _ in range(3):
        time.sleep(0.4)
        now = which_bag()
        if now is None:
            select_slot(1)
            time.sleep(0.4)
            now = which_bag()
        if now == n:
            return True
        ck("精灵背包.切换精灵背包")
        time.sleep(1.2)
    say(f"切不到背包 {n}")
    save(f"bag_not_{n}")
    return False


ensure_bag = bag_to


def bag_ok(n: int, tries: int = 4) -> bool:
    """平常的检查：六种颜色齐，而且开着的是背包 n。缩略图没加载完会读不齐，所以多读几次。"""
    for _ in range(tries):
        cols = slot_colors()
        if None not in cols and len(set(cols)) == 6 and which_bag() == n:
            return True
        time.sleep(0.8)
    return False


def _is_selected(slot: int, a) -> bool:
    r, g, b = mean_rgb(a, SELECTED_BOX[slot])
    return bool(r + g + b > 520 or (r >= 200 and g >= 200 and b <= 120))    # 白框，或新版的亮黄框


def select_slot(slot: int) -> bool:
    """选中第 slot 格。已经选中就不点。"""
    if _is_selected(slot, grab()):
        return True
    for _ in range(4):
        ck("精灵背包.精灵" + SLOT_NAMES[slot - 1])
        if wait(lambda a: _is_selected(slot, a), 1.5) is not None:
            return True
    say(f"选不中第 {slot} 格")
    return False


def hp_ratios(a=None) -> List[float]:
    """六格血条里红色占多少，0~1。"""
    a = grab() if a is None else a
    out = []
    for x0, x1, y in HP_BARS.values():
        p = a[y, x0:x1 + 1]
        out.append(float(((p[:, 0] > 180) & (p[:, 1] < 70) & (p[:, 2] < 70)).mean()))
    return out


def recover_slot(slot: int) -> bool:
    """恢复这一格。游戏只恢复选中的那只；满血也会出提示框。

    实测有过一次：同一格连点 3 下都没出框，换到下一格就正常。所以没出框时先选一下别的格再回来。
    """
    for i in range(3):
        if i:
            other = next((n for n, c in enumerate(slot_colors(), 1) if c and n != slot), None)
            if other:
                select_slot(other)
        if not select_slot(slot):
            return False
        color = slot_colors()[slot - 1]
        ck("精灵背包.精灵恢复")
        if wait(lambda a: dialog_kind(a) is not None, 3.0) is not None:
            handle_dialogs(two="confirm")       # 没有超能 NoNo 的号，会先问要不要花 20 赛尔豆
            if color == PET_COLOR["斯特尔"]:
                reset_stel_pp()
            return True
    say(f"第 {slot} 格点恢复没出提示框")
    return False


def recover_colors(pets) -> bool:
    """逐只恢复，pets 里可以写精灵名、颜色名或格子号。一只不成也继续下一只，全成才返回 True。"""
    ok = True
    for pet in pets:
        slot = pet if isinstance(pet, int) else slot_of(pet)
        if slot is None:
            say(f"背包里找不到唯一的 {pet}")
        ok = slot is not None and recover_slot(slot) and ok
    return ok


def recover_if_needed(force: bool = False) -> bool:
    """血量不满的逐只恢复；force=True 全部恢复。"""
    a = grab()
    return recover_colors([i + 1 for i, (color, hp) in enumerate(zip(slot_colors(a), hp_ratios(a)))
                           if color and (force or hp < FULL_HP)])


def pp_file() -> str:
    """斯特尔技能三、四用了几次。各号一份。"""
    return os.path.join(LOGS_DIR, f"pp_{instance()}.json")


def reset_stel_pp() -> None:
    os.makedirs(os.path.dirname(pp_file()), exist_ok=True)
    with open(pp_file(), "w", encoding="utf-8") as f:
        json.dump({"3": 0, "4": 0}, f)


def set_first(pet) -> bool:
    """把这只设为首发，已经在第一格就不点。"""
    slot = pet if isinstance(pet, int) else slot_of(pet)
    if slot is None:
        say(f"背包颜色 {slot_colors()}，找不到唯一的 {pet}")
        return False
    if slot == 1:
        return True
    want = slot_colors()[slot - 1]
    for _ in range(2):
        if not select_slot(slot):
            return False
        ck("精灵背包.设为首发")
        if wait(lambda a: slot_colors(a)[0] == want, 2.0) is not None:
            return True
    say(f"设首发没成功：{slot_colors()}")
    save("set_first_fail")
    return False


def follow_slot(slot: int) -> bool:
    """这一格身边跟随。成功后背包会自己关。

    跟随是开关：原来就在跟随时，第一下是收回，背包不关，所以再点一下；不多点。
    """
    if not select_slot(slot):
        return False
    for to in (0.9, 2.0):
        ck("精灵背包.身边跟随")
        if wait(lambda a: not bag_is_open(a), to) is not None:
            return True
    say("点了身边跟随，背包没关")
    save("follow_fail")
    close_bag()
    return False


def follow(pet: str = "鱼龙王", bag: Optional[int] = 1) -> bool:
    """开背包、切到背包 bag（None 不切）、让 pet 身边跟随。"""
    if not open_bag() or (bag is not None and not bag_to(bag)):
        return False
    slot = slot_of(pet)
    if slot is None:
        say(f"背包颜色 {slot_colors()}，找不到唯一的 {pet}")
        save("follow_no_pet")
        return False
    return follow_slot(slot)


def prep_pets(bag: int = 1, heal=(), lead: Optional[str] = None, follow: Optional[str] = None, close: bool = True) -> bool:
    """一次开背包做完：切到背包 bag、恢复 heal、设首发 lead、跟随 follow、关背包。"""
    if not open_bag() or not bag_to(bag):
        return False
    if not recover_colors(heal):
        save("heal_fail")
        return False
    if lead and not set_first(lead):
        return False
    if follow:
        slot = slot_of(follow)
        if slot is None or not follow_slot(slot):
            say(f"{follow} 跟随没成功")
            return False
        return True                 # 跟随会自己关背包，再点关闭会点到地图上
    return close_bag() if close else True


def _bag_right(n: int) -> bool:
    """开着的背包切到 n，六只都在。缺哪只会说出来。"""
    if bag_to(n) and bag_ok(n) and set(slot_colors()) == {PET_COLOR[p] for p in BAG1}:
        say(f"背包{'一二'[n - 1]} 6 只齐")
        return True
    have = slot_colors()
    lost = [p if n == 1 else PET_COLOR[p] for p in BAG1 if PET_COLOR[p] not in have]
    say(f"背包{'一二'[n - 1]}不对：{have}，缺 {'、'.join(lost) or '无'}")
    save(f"bag{n}_wrong")
    return False


refill_bag1 = None      # 背包一开着时把缺的那只从精英仓库补回来。要用到仓库，由 modes 那层装上


def check_bags(heal=(), lead: Optional[str] = "斯特尔", follow: Optional[str] = "鱼龙王", bag2: bool = False, repair=None) -> bool:
    """登录后的背包流程，只开一次背包：核对背包二（bag2=True 才看）→ 核对背包一 6 只 → 恢复 heal → 首发 → 跟随。

    repair() 把背包二换回原来的 6 只，在背包开着时调用；不给就不修。背包一缺了用 refill_bag1 补，不清空。
    别的号阵容不同，不核对：小号恢复首发、让亨姆跟随，没弄成也接着跑；小小号不开背包。
    """
    if instance() != "main":
        if instance() == "alt" and not (open_bag() and (not heal or recover_slot(1)) and follow_fish("亨姆", None)):
            say("小号没恢复好首发，或没设好亨姆跟随，接着跑")
            close_bag()
        return True
    if not open_bag():
        return False
    if bag2 and not _bag_right(2) and not (repair and repair() and open_bag() and _bag_right(2)):
        close_bag()
        return False
    if not _bag_right(1) and not (refill_bag1 and refill_bag1() and open_bag() and _bag_right(1)):
        close_bag()
        return False
    return prep_pets(bag=1, heal=heal, lead=lead, follow=follow)


def heal_page1(close: bool = True, check_page: bool = True) -> bool:
    """六只全部恢复。check_page=False 不切背包。"""
    if not open_bag() or (check_page and not bag_to(1)):
        return False
    ok = recover_if_needed(force=True)
    return (close_bag() if close else True) and ok


def bag2_open() -> bool:
    return open_bag() and bag_to(2)


def follow_fish(pet: str = "鱼龙王", bag: Optional[int] = 1) -> bool:
    return follow(pet, bag)
