"""认战斗画面。只看颜色和小图标，不认字。a 都是 700×1200 的 RGB 整数数组。"""
import functools
import os
from typing import Dict, List, Optional, Tuple

import numpy as np

from pilot.base.points import point
from pilot.see.colors import nearest
from pilot.see.probes import TEMPLATES_DIR, load_image, mean_rgb, px

BATTLE_FRAME = {(1100, 690): (3, 92, 169), (200, 690): (8, 60, 117), (185, 517): (123, 150, 174)}
PAD_BOX = (1118, 622, 1148, 628)         # 右下操作盘「逃跑」两字上方的空白：蓝 (19,168,214) 能出招，灰 (122,126,132) 在等
ROUND_PROBE = (591, 160, 593, 169)       # 倒计时 15..10 的十位「1」
BACKUP_PROBES = ((611, 159), (607, 158), (613, 158))     # 倒计时 9..1，每个数字至少压住其中一点
SKILL_BOXES = ((535, 555, 655, 612), (690, 555, 810, 612), (535, 632, 655, 688), (690, 632, 810, 688))
SWITCH_WINGS = ((407, 536, 440, 542), (755, 536, 788, 542))      # 切换面板头像栏两头的银色支架
SLOTS = [(x, y) for y in (585, 655) for x in (432, 500, 570, 640, 712)]      # 胶囊和道具面板都是这 10 格
CAPSULE_ROW1, CAPSULE_ROW2 = ("蓝", "紫", "绿", "橙", "黄"), ("无敌", "超能")
OWN_HP, ENEMY_HP = (105, 360), (840, 1095)


# ---------------------------------------------------------------- 操作盘和倒计时

def battle_frame(a) -> bool:
    """只有战斗画面才有的三处边框。登录页右下角也是蓝的，只看操作盘会认错。"""
    return all(np.abs(mean_rgb(a, (x - 3, y - 3, x + 3, y + 3)) - c).max() < 25 for (x, y), c in BATTLE_FRAME.items())


def in_battle_panel(a) -> bool:
    """操作盘是蓝的：轮到我方。"""
    c = mean_rgb(a, PAD_BOX)
    return bool(c[2] > 180 and c[0] < 70) and battle_frame(a)


def dead_panel(a) -> bool:
    """操作盘是灰的：已出招、对方在动，或者我方阵亡要选下一只。"""
    c = mean_rgb(a, PAD_BOX)
    return bool(100 < c.mean() < 190 and c.max() - c.min() < 20) and battle_frame(a)


def _bright_beside(a) -> bool:
    """倒计时左边够亮，说明不是整屏变暗的过渡帧。暗背景的图改看战斗面板在不在。"""
    m = float(a[ROUND_PROBE[1]:ROUND_PROBE[3], 572:580].sum(2).mean())
    return m > 300 or (m > 120 and (in_battle_panel(a) or dead_panel(a)))


def round_probe(a) -> bool:
    """新回合的信号：倒计时十位的黑色「1」。每回合都从 15 开始。"""
    x0, y0, x1, y1 = ROUND_PROBE
    return int(a[y0:y1, x0:x1].sum(2).max()) <= 30 and _bright_beside(a)


def countdown(a) -> bool:
    """倒计时还在：这一回合还没出手。"""
    if round_probe(a):
        return True
    return any(int(a[y:y + 2, x:x + 2].sum(2).max()) <= 30 for x, y in BACKUP_PROBES) and _bright_beside(a)


# ---------------------------------------------------------------- 血条

def hp_ratio(a, bar) -> float:
    r = a[31, bar[0]:bar[1]]
    return float(((r[:, 0] > 200) & (r[:, 1] < 150) & (r[:, 2] < 60)).mean())


def own_hp(a) -> float:
    """我方血量，0 到 1。"""
    return hp_ratio(a, OWN_HP)


def enemy_hp(a) -> float:
    return hp_ratio(a, ENEMY_HP)


def hp_healthy(a, line: float = 4 / 9) -> bool:
    """我方血线在 line 以上。"""
    x = OWN_HP[0] + round((OWN_HP[1] - OWN_HP[0]) * line)
    r, g, b = mean_rgb(a, (x - 1, 30, x + 2, 33))
    return bool(r > 200 and g < 150 and b < 60)


def own_dead(a) -> bool:
    """血条空了。只剩 1 滴血时也是空的，要和操作盘一起看。"""
    return own_hp(a) < 0.02


# ---------------------------------------------------------------- 面板

def switch_panel_open(a) -> bool:
    """切换精灵面板：头像栏两头的银色支架，或者「出战」按钮是蓝的。

    捕捉和道具面板第二排第一格也在按钮那个位置，格子里有东西就像按钮（实测是超能胶囊），所以要先排除。
    """
    r, _g, b = mean_rgb(a, (412, 672, 418, 677))
    if r > 100 and b > 150 and not capsule_panel_open(a) and not item_panel_open(a):
        return True
    return all(((p := a[y0:y1, x0:x1]).min(2) > 170).mean() > 0.35 and (p.max(2) - p.min(2) < 40).mean() > 0.5
               for x0, y0, x1, y1 in SWITCH_WINGS)


def switch_icons(a) -> List[Optional[str]]:
    """切换面板上六只精灵的颜色，从左到右。"""
    out = []
    for n in "一二三四五六":
        x = point(f"对战.切换精灵.切换精灵{n}")[0]
        out.append(nearest(mean_rgb(a, (x - 10, 540, x - 6, 551)), 30))
    return out


def skill_states(a) -> List[Optional[str]]:
    """四个技能格：blue 能点；grey 没 PP，或者四格全灰 = 已出招；None 不是技能格。"""
    out = []
    for x0, y0, x1, y1 in SKILL_BOXES:
        r = a[y0:y1, x0:x1].reshape(-1, 3)
        if ((r[:, 2] > 165) & (r[:, 1] > 115) & (r[:, 0] < 110)).mean() >= 0.15:
            out.append("blue")
        elif ((r.max(1) - r.min(1) < 25) & (r.min(1) > 90) & (r.max(1) < 200)).mean() >= 0.15:
            out.append("grey")
        else:
            out.append(None)
    return out


def skill_panel_open(a) -> bool:
    """技能面板开着，而且至少一格能点。"""
    if switch_panel_open(a):        # 切换面板上也有四个蓝框
        return False
    s = skill_states(a)
    return None not in s and "blue" in s


def skills_all_grey(a) -> bool:
    return not switch_panel_open(a) and skill_states(a) == ["grey"] * 4


def item_panel_open(a) -> bool:
    """道具面板：第一格是红色药瓶。"""
    c = px(a, (430, 585), 6)
    return bool(c[0] > 190 and c[1] < 140)


def capsule_panel_open(a) -> bool:
    """捕捉面板：第一排至少三格有灰白色的胶囊。技能和道具面板的格子都偏色，不会认错。"""
    ok = 0
    for x, y in SLOTS[:5]:
        c = mean_rgb(a, (x - 12, y - 12, x + 12, y + 12))
        ok += bool(c.mean() >= 120 and c.max() - c.min() <= 35)
    return ok >= 3


# ---------------------------------------------------------------- 格子里是什么

@functools.lru_cache(None)
def _icon(name: str) -> np.ndarray:
    return load_image(os.path.join(TEMPLATES_DIR, "battle", f"{name}.png")).astype(np.float64)


def _unlike(a, name: str, x: int, y: int, reach: int = 6) -> Tuple[float, Tuple[int, int]]:
    """格子 (x, y) 和图标差多少（0 = 一样），以及图标在哪。图标左右上下各挪 reach 找最像的。"""
    t = _icon(name)
    h, w = t.shape[:2]
    win = a[y - 18 - reach:y - 18 + h + reach, x - 16 - reach:x - 16 + w + reach].astype(np.float64)
    best = (9.0, (x, y))
    for j in range(win.shape[0] - h + 1):
        for i in range(win.shape[1] - w + 1):
            p = win[j:j + h, i:i + w]
            d = float(((p - t) ** 2).sum() / np.sqrt((p * p).sum() * (t * t).sum()))
            if d < best[0]:
                best = (d, (x - reach + i, y - reach + j))
    return best


def _has_icon(a, x: int, y: int) -> bool:
    return bool((a[y - 12:y + 12, x - 12:x + 12].min(2) > 150).mean() >= 0.10)


def scan_capsule_slots(a) -> Dict[str, Tuple[int, int]]:
    """捕捉面板上有哪些胶囊、各在哪。用完的那种不在里面；下一场后面的会往前补位，所以每次都要扫。"""
    found = {}
    for x, y in SLOTS:
        if not _has_icon(a, x, y):
            continue
        # 分排认：曾经把第二排的无敌认成蓝胶囊扔掉
        names = CAPSULE_ROW1 if y < 620 else CAPSULE_ROW2
        d, xy, name = min((*_unlike(a, n, x, y), n) for n in names)
        if d < 0.12 and name not in found:
            found[name] = xy
    return found


def find_item(a, name: str) -> Optional[Tuple[int, int]]:
    """道具面板里「活力药剂」（补 PP）或「大血药」在哪格。顺序会随背包变，不能记死位置。"""
    near = [_unlike(a, name, x, y, 3) for x, y in SLOTS if _has_icon(a, x, y)]
    d, xy = min(near, default=(9.0, None))
    return xy if d < 0.06 else None
