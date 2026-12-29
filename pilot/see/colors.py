"""毛球颜色码：每只精灵被换成固定颜色的毛球，看颜色就知道是谁、怎么打。"""
import json
import os
import time
from typing import Optional

import numpy as np

from pilot.base.config import DATA_DIR


def _load(name: str) -> dict:
    with open(os.path.join(DATA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


PAL = {name: tuple(rgb) for name, rgb in _load("palette.json").items()}
PET_COLORS = {int(pid): name for pid, name in _load("furball_colors.json").items()}

ENEMY_BOX = (1118, 8, 1198, 92)
OWN_BOX = (2, 8, 82, 92)
AVATAR_MIN_PX = 60      # 主色至少 60 个像素
AVATAR_MARGIN = 5       # 主色至少是第二多颜色的 5 倍


def pet_color(pid: int) -> Optional[str]:
    """精灵编号 → 颜色名；表里没有返回 None。"""
    return PET_COLORS.get(pid)


def nearest(c, maxd: int = 40) -> Optional[str]:
    """离 c 最近的颜色名；差太多返回 None。"""
    n = min(PAL, key=lambda k: sum(abs(x - y) for x, y in zip(PAL[k], c)))
    return n if sum(abs(x - y) for x, y in zip(PAL[n], c)) <= maxd else None


def avatar_counts(a, box) -> dict:
    """框里每种颜色各有多少像素。a 是 700×1200 的 RGB 整数数组。"""
    x0, y0, x1, y1 = box
    px = a[y0:y1, x0:x1].reshape(-1, 3).astype(int)
    return {k: int((np.abs(px - np.array(v)).sum(1) <= 12).sum()) for k, v in PAL.items()}


def _avatar(a, box) -> Optional[str]:
    c = sorted(avatar_counts(a, box).items(), key=lambda x: -x[1])
    if c[0][1] >= AVATAR_MIN_PX and c[0][1] >= AVATAR_MARGIN * max(c[1][1], 1):
        return c[0][0]
    return None


def enemy_color(a) -> Optional[str]:
    """右上角敌方头像的颜色。"""
    return _avatar(a, ENEMY_BOX)


def own_color(a) -> Optional[str]:
    """左上角我方头像的颜色。"""
    return _avatar(a, OWN_BOX)


def enemy_color_stable(grab, timeout: float = 5.0):
    """连续 2 帧读到同一颜色才算数。返回 (颜色或 None, 最后一帧)。"""
    ec, same, t_r, a = None, 0, time.time(), None
    while time.time() - t_r < timeout:
        a = grab()
        c = enemy_color(a)
        same = same + 1 if (c is not None and c == ec) else (1 if c else 0)
        ec = c if c else ec
        if same >= 2:
            return ec, a
    return None, a
